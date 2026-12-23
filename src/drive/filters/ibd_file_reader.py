import polars as pl
from datetime import datetime
from pathlib import Path
from log import CustomLogger
import duckdb
import sys
from drive.helper_funcs import split_target_string
from drive.models import IbdFileIndices, create_indices
from .duckdb_template_strings import DuckdbTemplate
from .loci_filters import DuckDBFilter

logger = CustomLogger.get_logger(__name__)


def _add_haplotype_id(data: pl.DataFrame, indices: IbdFileIndices) -> pl.DataFrame:
    """function to add the haplotype id to the dataframe

    Parameters
    ----------
    data : pl.DataFrame
        polars dataframe that was read in with duckdb. It should have two columns
        for individual ids and then two columns representing the haplotype phase

    indices : IbdFileIndices
        namedtuple that holds the correct column name for different information in the file

    Returns
    -------
    pl.DataFrame
        returns the dataframe with two more columns representing ids for each haplotype

    Raises
    ------
    AssertionError
        if for some reason the ibd program name is not one of the four
        acceptable values then the program will throw an AssertionError and
        terminate because something has gone wrong at that point
    """
    match indices.prog_name:
        case "hapibd" | "rapid":
            hap1_expr = pl.format(
                "{}.{}", pl.col(indices.id1_indx), pl.col(indices.hap1_indx)
            )

            hap2_expr = pl.format(
                "{}.{}", pl.col(indices.id2_indx), pl.col(indices.hap2_indx)
            )

        case "germline" | "ilash":
            # Define logic for copying: Just select the columns
            hap1_expr = pl.col(indices.hap1_indx)
            hap2_expr = pl.col(indices.hap2_indx)
        case _:
            assert indices.prog_name in [
                "hapibd",
                "ilash",
                "germline",
                "rapid",
            ], f"The ibd format value provided, {indices.prog_name}, is not one of the allowed values ['hapibd', 'ilash', 'germline', 'rapid']"
            logger.critical(
                "unable to create haplotype ids even though . This behavior is unexpected and should be reported because it likely indicates there is a bug"
            )
            sys.exit(1)

    return data.with_columns(hap1_expr.alias("hapid1"), hap2_expr.alias("hapid2"))


def _get_unique_id_count(df: pl.DataFrame, col1_name: str, col2_name: str) -> int:
    """calculate the number of unique ids across the two columns

    Parameters
    ----------
    df : pl.DataFrame
        dataframe that has the ibd segments

    col1_name : str
        name of the first column to get values from

    col2_name : str
        name of the second column to get values from

    Returns
    -------
    int
        returns the number of unique values across both
        columns
    """
    return pl.concat(
        [
            df.select(pl.col(col1_name).alias("id")),
            df.select(pl.col(col2_name).alias("id")),
        ]
    ).n_unique()


def _check_for_no_segments(data: pl.DataFrame) -> None:
    """check if the dataframe is empty and logger a message and terminate program if it is

    Parameters
    ----------
    data : pl.DataFrame
        polars dataframe containing information about the IBD segments in the
        cohort
    """
    if data.is_empty():
        logger.critical(
            "There were no ibd segments found in the target loci once the file was read in"
        )
        sys.exit(0)


def filter_ibd_file(
    sql_query: str,
    thread_count: int,
    keep_df: pl.DataFrame,
    indices: IbdFileIndices,
    max_memory: str | None = None,
    temp_dir: Path | str | None = None,
) -> pl.DataFrame:
    """This function will produce the following basic filtering: 1) min_cM threshold, 2) keep samples 3) overlaps or contains locus of interest

    Parameters
    ----------
    sql_query : str
        query string that will be used in the duckdb filtering

    thread_count : int
        number of threads that will eb used by duckdb to filter the
        pairwise IBD data

    keep_df : pl.DataFrame
        dataframe that has one column named IDs. This dataframe
        represents all of the ids to keep in the analysis

    indices : IbdFileIndices
        namedtuple that has the column indices representing the data
        within the IBD segment file from the IBD detection programs.

    max_memory : str | None
        optional maximum memory limit for DuckDB (e.g. '10GB', '500MB')

    temp_dir : Path | str | None
        optional directory where DuckDB can spill to disk if memory limit is exceeded

    Returns
    -------
    pl.DataFrame
        returns a polars dataframe after all of the filtering
    """

    start_time = datetime.now()

    conn = duckdb.connect()

    if keep_df.shape[0]:
        conn.register("ids_df", keep_df)

        logger.info(
            f"filtering the ibd segments to only include {keep_df.shape[0]} participants"
        )
    try:
        logger.verbose(
            f"using {thread_count} threads to read in the IBD data with DuckDB."
        )

        conn.execute(f"SET threads TO {thread_count};")
        if max_memory:
            logger.verbose(f"setting DuckDB max_memory to {max_memory}")
            conn.execute(f"SET max_memory TO '{max_memory}';")
        if temp_dir:
            logger.verbose(f"setting DuckDB temp_directory to {temp_dir}")
            conn.execute(f"SET temp_directory TO '{temp_dir}';")

        filtered_df = conn.sql(sql_query).pl()
    except duckdb.InvalidInputException as e:
        logger.critical(
            f"Encountered the following exception while trying to run the following query:\nQUERY:\n{sql_query}\n.EXCEPTION:{e}\n"
        )
        sys.exit(1)
    filtered_df = filtered_df.sort(by=indices.end_indx)

    samples_with_segments = _get_unique_id_count(
        filtered_df, indices.id1_indx, indices.id2_indx
    )

    if keep_df.shape[0]:
        logger.info(
            f"Identified IBD segments for {samples_with_segments}/{keep_df.shape[0]} sample in the cohort"
        )
    else:
        logger.info(
            f"Identified IBD segments for {samples_with_segments} samples in the cohort"
        )

    # we need to generate the haplotype ids and drop duplicated
    # rows or rows where the ids are the same (This shouldn't
    # happen). Then we can only keep the new hapid* columns
    logger.verbose("Creating ids for each each haplotype")

    filtered_df = _add_haplotype_id(data=filtered_df, indices=indices)
    # Drop identical-haplotype rows (e.g. ind.1-ind.1) and exact duplicates,
    # keeping distinct ind.1-ind.2 pairs and raw hap columns for downstream callers.
    filtered_df = filtered_df.filter(pl.col("hapid1") != pl.col("hapid2")).unique()

    logger.verbose(
        f"identified {_get_unique_id_count(filtered_df, 'hapid1', 'hapid2')} haplotypes in the cohort"
    )

    logger.info(f"read in {filtered_df.shape[0]} ibd segments for the cohort")

    _check_for_no_segments(filtered_df)

    end_time = datetime.now()

    logger.verbose(
        f"Finished reading in the IBD file. Time spent reading file: {end_time - start_time}"
    )

    return filtered_df


def filter_segments_by_haplotypes(
    segments_df: pl.DataFrame, haplotypes: set[str] | list[str]
) -> pl.DataFrame:
    """Filter pairwise IBD segments to those where both haplotypes belong to a set.

    Parameters
    ----------
    segments_df : pl.DataFrame
        DataFrame containing ``hapid1`` and ``hapid2`` columns produced by
        ``filter_ibd_file``.
    haplotypes : set[str] | list[str]
        Phased haplotype IDs belonging to the network of interest.

    Returns
    -------
    pl.DataFrame
        Subset of ``segments_df`` where both ``hapid1`` and ``hapid2`` are in
        ``haplotypes``.
    """
    return segments_df.filter(
        pl.col("hapid1").is_in(haplotypes) & pl.col("hapid2").is_in(haplotypes)
    )


def load_ibd_segments_for_target(
    ibd_file: Path,
    target: str,
    format_name: str,
    min_cm: float,
    segment_overlap: str,
    threads: int,
    keep_ids: set[str] | list[str] | None = None,
    max_memory: str | None = None,
    temp_dir: Path | str | None = None,
) -> tuple[pl.DataFrame, IbdFileIndices]:
    """Load and filter pairwise IBD segments overlapping or containing a target locus.

    Parameters
    ----------
    ibd_file : Path
        Path to the raw pairwise IBD segment file.
    target : str
        Target region or position (``chr:start-end`` or ``chr:pos``).
    format_name : str
        IBD program format (``hapibd``, ``ilash``, ``germline``, or ``rapid``).
    min_cm : float
        Minimum segment length threshold in centimorgans.
    segment_overlap : str
        Overlap mode (``contains`` or ``overlaps``).
    threads : int
        Number of threads for DuckDB to use.
    keep_ids : set[str] | list[str] | None, default None
        Optional collection of individual IDs to restrict segments to.
    max_memory : str | None, default None
        Optional DuckDB memory limit (e.g. ``'10GB'``).
    temp_dir : Path | str | None, default None
        Optional directory for DuckDB disk spilling.

    Returns
    -------
    tuple[pl.DataFrame, IbdFileIndices]
        Tuple of the filtered IBD segments DataFrame (including ``hapid1`` and
        ``hapid2`` columns) and the column index mapping for ``format_name``.
    """
    indices = create_indices(format_name.lower())
    target_gene = split_target_string(target)
    segment_filter = DuckDBFilter(indices, target_gene, segment_overlap)

    has_sample_filter = bool(keep_ids)
    keep_df = pl.DataFrame({"IDs": sorted(keep_ids)}) if keep_ids else pl.DataFrame()

    sql_query = DuckdbTemplate(
        ibd_segment_file=ibd_file,
        filterObj=segment_filter,
        indices=indices,
        min_cm=min_cm,
    ).get_network_filter(add_sample_filter=has_sample_filter)

    filtered_ibd_df = filter_ibd_file(
        sql_query=sql_query,
        thread_count=threads,
        keep_df=keep_df,
        indices=indices,
        max_memory=max_memory,
        temp_dir=temp_dir,
    )

    return filtered_ibd_df, indices
