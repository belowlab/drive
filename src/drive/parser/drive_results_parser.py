"""Shared utilities for reading and parsing DRIVE results files."""

from pathlib import Path

from log import CustomLogger

from drive.helper_funcs import open_reader

logger = CustomLogger.get_logger(__name__)

NetworkMembers = dict[str, set[str]]
NetworkMembersMap = dict[str, NetworkMembers]
NetworkLoadResult = tuple[NetworkMembersMap, set[str]]

_MISSING_CELL_VALUES = {"", "N/A", "None"}


def map_header_cols_to_indx(header_line: str) -> dict[str, int]:
    """Map column names from a tab-separated header line to zero-based indices.

    Parameters
    ----------
    header_line : str
        Header line from a tab-separated DRIVE results file.

    Returns
    -------
    dict[str, int]
        Mapping of column name to zero-based column index.
    """
    return {
        col_name: indx for indx, col_name in enumerate(header_line.strip().split("\t"))
    }


def strip_phase_suffix(identifier: str) -> str:
    """Strip a trailing haplotype phase suffix ('.1' or '.2') from an ID.

    Only a trailing '.1' or '.2' is removed so IDs containing other dots
    (e.g., 'subj.100') remain intact.

    Parameters
    ----------
    identifier : str
        Sample or phased haplotype identifier.

    Returns
    -------
    str
        Trimmed identifier without a trailing '.1' or '.2' suffix.
    """
    cleaned = identifier.strip()
    return cleaned[:-2] if cleaned.endswith((".1", ".2")) else cleaned


def read_network_ids(networks_file: Path) -> set[str]:
    """Read network IDs from a text or tab-separated file.

    Parameters
    ----------
    networks_file : Path
        Path to a file containing network IDs (one per row). If tab-separated,
        only the first column is used.

    Returns
    -------
    set[str]
        Set of network IDs read from the file.
    """
    networks: set[str] = set()
    with open_reader(networks_file) as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                networks.add(stripped.split("\t")[0])
    return networks


def _parse_id_list(raw_value: str) -> set[str]:
    """Parse a comma-separated list of IDs, ignoring missing cells and phase suffixes."""
    cleaned = raw_value.strip()
    if cleaned in _MISSING_CELL_VALUES:
        return set()
    return {strip_phase_suffix(token) for token in cleaned.split(",")}


def load_network_members(
    drive_results_path: Path,
    target_network_ids: set[str],
    case_col: str | None = None,
    exclude_col: str | None = None,
) -> NetworkLoadResult:
    """Read a DRIVE results file and extract member IDs, haplotypes, and optional status sets.

    Supports both plain text and gzip-compressed DRIVE results files. When
    ``case_col`` or ``exclude_col`` is provided, the corresponding column is
    resolved by header name and parsed into ``"cases"`` and ``"excluded"`` sets
    with phase suffixes stripped. If ``exclude_col`` is omitted while
    ``case_col`` ends with ``"_cases_in_network"``, the companion
    ``"*_excluded_in_network"`` column is automatically used if present.

    Parameters
    ----------
    drive_results_path : Path
        Path to the DRIVE results file (``*.drive_networks.txt`` or ``*.gz``).
    target_network_ids : set[str]
        Set of network ``clstID`` values to extract.
    case_col : str | None, default None
        Optional header column name containing comma-separated case IDs.
    exclude_col : str | None, default None
        Optional header column name containing comma-separated excluded IDs.

    Returns
    -------
    NetworkLoadResult
        Tuple of:
        1. ``NetworkMembersMap`` mapping ``clstID`` to ``{"samples", "haplotypes"}``
           (plus ``"cases"`` and ``"excluded"`` when ``case_col`` or
           ``exclude_col`` is requested).
        2. ``set[str]`` of target network IDs not found in the file.

    Raises
    ------
    KeyError
        If an explicitly requested ``case_col`` or ``exclude_col`` is not
        present in the file header.
    """
    found_networks: NetworkMembersMap = {}
    include_status = case_col is not None or exclude_col is not None

    with open_reader(drive_results_path) as fh:
        header = fh.readline()
        if not header:
            return found_networks, set(target_network_ids)

        header_map = map_header_cols_to_indx(header)
        case_idx: int | None = None
        exclude_idx: int | None = None

        if case_col is not None:
            if case_col not in header_map:
                raise KeyError(
                    f"Case column '{case_col}' was not found in the header of {drive_results_path}."
                )
            case_idx = header_map[case_col]

        if exclude_col is not None:
            if exclude_col not in header_map:
                raise KeyError(
                    f"Exclude column '{exclude_col}' was not found in the header of {drive_results_path}."
                )
            exclude_idx = header_map[exclude_col]
        elif case_col is not None and case_col.endswith("_cases_in_network"):
            companion_col = (
                case_col.removesuffix("_cases_in_network") + "_excluded_in_network"
            )
            if companion_col in header_map:
                exclude_idx = header_map[companion_col]
                logger.info(
                    f"Auto-detected companion excluded column '{companion_col}' in {drive_results_path}."
                )

        for line in fh:
            split_line = line.strip().split("\t")
            if not split_line or len(split_line) < 8:
                continue

            clst_id = split_line[0]
            if clst_id not in target_network_ids:
                continue

            samples = {s.strip() for s in split_line[6].split(",") if s.strip()}
            haplotypes = {h.strip() for h in split_line[7].split(",") if h.strip()}

            entry: NetworkMembers = {
                "samples": samples,
                "haplotypes": haplotypes,
            }

            if include_status:
                entry["cases"] = (
                    _parse_id_list(split_line[case_idx])
                    if case_idx is not None and case_idx < len(split_line)
                    else set()
                )
                entry["excluded"] = (
                    _parse_id_list(split_line[exclude_idx])
                    if exclude_idx is not None and exclude_idx < len(split_line)
                    else set()
                )

            found_networks[clst_id] = entry

    missing_ids = target_network_ids - set(found_networks.keys())
    return found_networks, missing_ids
