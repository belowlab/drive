"""Utility for generating phase-aware circos plots of pairwise IBD segments."""

import argparse
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import sys

from log import CustomLogger
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
import polars as pl
from pycirclize import Circos

from drive.filters import filter_segments_by_haplotypes, load_ibd_segments_for_target
from drive.models import IbdFileIndices
from drive.parser import (
    NetworkMembers,
    load_network_members,
    open_phenotype_file,
    strip_phase_suffix,
)

logger = CustomLogger.get_logger(__name__)

STATUS_COLORS: dict[str, str] = {
    "case": "#c51b7d",
    "control": "#d3d3d3",
    "excluded": "#fe9929",
    "unknown": "#d3d3d3",
}

STATUS_ORDER: dict[str, int] = {
    "case": 0,
    "control": 1,
    "excluded": 2,
    "unknown": 3,
}

STATUS_LABELS: dict[str, str] = {
    "case": "Case",
    "control": "Control",
    "excluded": "Excluded",
    "unknown": "Unknown",
}

LENGTH_BINS: list[tuple[str, str, int]] = [
    ("[0, 3) cM", "#808080", 1),
    ("[3, 10) cM", "#d62728", 2),
    ("[10, inf) cM", "#1f77b4", 3),
]


@dataclass(frozen=True)
class CircosChord:
    """Single pairwise IBD segment chord to render on the circos plot."""

    id1: str
    id2: str
    cm_length: float
    label: str
    color: str
    zorder: int
    is_self: bool


@dataclass(frozen=True)
class CircosLayout:
    """Prepared sector ordering, status map, and chords for circos rendering."""

    ordered_samples: list[str]
    status_map: dict[str, str]
    chords: list[CircosChord]
    self_chord_count: int


def classify_segment_color(cm_length: float) -> tuple[str, str, int]:
    """Classify an IBD segment length (cM) into its legend label, color, and z-order.

    Initial thresholds:
    - ``[0, 3)`` cM: grey (``#808080``)
    - ``[3, 10)`` cM: red (``#d62728``)
    - ``[10, inf)`` cM: blue (``#1f77b4``)

    Parameters
    ----------
    cm_length : float
        IBD segment length in centimorgans.

    Returns
    -------
    tuple[str, str, int]
        Tuple of ``(label, hex_color, zorder)``. Higher z-order ensures longer
        segments render on top of shorter overlapping segments.

    Raises
    ------
    ValueError
        If ``cm_length`` is negative.
    """
    if cm_length < 0:
        raise ValueError(f"Segment length must be non-negative, got {cm_length}.")
    if cm_length < 3:
        return LENGTH_BINS[0]
    if cm_length < 10:
        return LENGTH_BINS[1]
    return LENGTH_BINS[2]


def build_status_map_from_members(members: NetworkMembers) -> dict[str, str]:
    """Build an unphased individual ID -> status mapping from parsed DRIVE members.

    Parameters
    ----------
    members : NetworkMembers
        Entry returned by ``load_network_members`` for a single network.

    Returns
    -------
    dict[str, str]
        Mapping of unphased sample ID to one of ``"case"``, ``"control"``,
        ``"excluded"``, or ``"unknown"``.
    """
    normalized_samples = {strip_phase_suffix(s) for s in members["samples"]}

    if "cases" not in members and "excluded" not in members:
        return {sample_id: "unknown" for sample_id in normalized_samples}

    cases = members.get("cases", set())
    excluded = members.get("excluded", set())

    status_map: dict[str, str] = {}
    for sample_id in normalized_samples:
        if sample_id in cases:
            status_map[sample_id] = "case"
        elif sample_id in excluded:
            status_map[sample_id] = "excluded"
        else:
            status_map[sample_id] = "control"
    return status_map


def resolve_status_from_phenotype_file(
    phenotype_file: Path,
    sample_ids: set[str] | list[str],
    phenotype_name: str | None = None,
) -> dict[str, str]:
    """Map unphased network sample IDs to case/control status from a phenotype file.

    Parameters
    ----------
    phenotype_file : Path
        Path to a tab-separated phenotype file (ID column followed by binary
        phenotype column(s) encoded as ``1`` case, ``0`` control, ``-1``/``NA``
        excluded).
    sample_ids : set[str] | list[str]
        Network sample IDs (phased or unphased).
    phenotype_name : str | None, default None
        Specific phenotype column to use when the file contains multiple
        phenotypes.

    Returns
    -------
    dict[str, str]
        Mapping of unphased sample ID to one of ``"case"``, ``"control"``,
        ``"excluded"``, or ``"unknown"``.

    Raises
    ------
    ValueError
        If ``phenotype_name`` is omitted and the file contains more than one
        phenotype column, or if ``phenotype_name`` is not found.
    """
    with open_phenotype_file(
        phenotype_file, phenotype_name=phenotype_name, is_continuous=False
    ) as (phenotype_data, _cohort_ids):
        if len(phenotype_data) > 1:
            available = ", ".join(sorted(phenotype_data.keys()))
            raise ValueError(
                f"Phenotype file {phenotype_file} contains multiple phenotypes "
                f"({available}). Please specify one with --phenotype-name."
            )
        selected_name = next(iter(phenotype_data))
        groups = phenotype_data[selected_name]

    cases = {strip_phase_suffix(i) for i in groups["cases"]}
    controls = {strip_phase_suffix(i) for i in groups["controls"]}
    excluded = {strip_phase_suffix(i) for i in groups["excluded"]}

    status_map: dict[str, str] = {}
    for raw_id in sample_ids:
        sample_id = strip_phase_suffix(raw_id)
        if sample_id in cases:
            status_map[sample_id] = "case"
        elif sample_id in controls:
            status_map[sample_id] = "control"
        elif sample_id in excluded:
            status_map[sample_id] = "excluded"
        else:
            status_map[sample_id] = "unknown"
    return status_map


def build_circos_layout(
    samples: set[str] | list[str],
    status_map: dict[str, str],
    segments_df: pl.DataFrame,
    indices: IbdFileIndices,
) -> CircosLayout:
    """Prepare deterministic sector ordering and chord definitions for plotting.

    Within-individual segments (``id1 == id2``, e.g. from inbreeding/ROH between
    both phased haplotypes) and multiple overlapping segments between the same
    pair are preserved as separate chords.

    Parameters
    ----------
    samples : set[str] | list[str]
        Individual IDs belonging to the network (all are included on the outer
        ring even if they have zero qualifying segments).
    status_map : dict[str, str]
        Mapping of unphased individual ID to status string.
    segments_df : pl.DataFrame
        Phase-filtered pairwise IBD segments DataFrame.
    indices : IbdFileIndices
        Column index mapping for the IBD format.

    Returns
    -------
    CircosLayout
        Ordered sample list, normalized status map, z-order-sorted chords, and
        within-individual self-chord count.
    """
    normalized_samples = {strip_phase_suffix(s) for s in samples}
    normalized_status = {
        sample_id: status_map.get(sample_id, "unknown")
        for sample_id in normalized_samples
    }
    ordered_samples = sorted(
        normalized_samples,
        key=lambda sid: (STATUS_ORDER.get(normalized_status[sid], 3), sid),
    )

    chords: list[CircosChord] = []
    self_chord_count = 0

    for id1_raw, id2_raw, cm_raw in segments_df.select(
        [indices.id1_indx, indices.id2_indx, indices.cM_indx]
    ).iter_rows():
        id1 = strip_phase_suffix(str(id1_raw))
        id2 = strip_phase_suffix(str(id2_raw))
        cm_length = float(cm_raw)
        label, color, zorder = classify_segment_color(cm_length)
        is_self = id1 == id2
        if is_self:
            self_chord_count += 1
        chords.append(
            CircosChord(
                id1=id1,
                id2=id2,
                cm_length=cm_length,
                label=label,
                color=color,
                zorder=zorder,
                is_self=is_self,
            )
        )

    # Render longer/rarer segments on top of shorter overlapping segments.
    chords.sort(key=lambda chord: (chord.zorder, chord.cm_length))

    return CircosLayout(
        ordered_samples=ordered_samples,
        status_map=normalized_status,
        chords=chords,
        self_chord_count=self_chord_count,
    )


def _allocate_arc_slots(
    layout: CircosLayout,
) -> list[tuple[tuple[str, float, float], tuple[str, float, float]]]:
    """Partition each sector's [0, 1] arc into contiguous, non-overlapping chord slots.

    Incident chord endpoints on each sector are ordered by the relative circular
    position of the partner sector (with self-chords grouped together) so chords
    fill the entire arc and minimize crossings.

    Parameters
    ----------
    layout : CircosLayout
        Prepared sector ordering and chords.

    Returns
    -------
    list[tuple[tuple[str, float, float], tuple[str, float, float]]]
        List of ``(region1, region2)`` tuples aligned with ``layout.chords``.
    """
    n_samples = len(layout.ordered_samples)
    sample_pos = {sid: idx for idx, sid in enumerate(layout.ordered_samples)}

    # Collect (chord_idx, endpoint_num, other_id) for every endpoint on each sector.
    endpoints_by_sector: dict[str, list[tuple[int, int, str]]] = {
        sid: [] for sid in layout.ordered_samples
    }
    for chord_idx, chord in enumerate(layout.chords):
        endpoints_by_sector[chord.id1].append((chord_idx, 0, chord.id2))
        endpoints_by_sector[chord.id2].append((chord_idx, 1, chord.id1))

    allocated: list[list[tuple[str, float, float] | None]] = [
        [None, None] for _ in layout.chords
    ]

    for sid, endpoints in endpoints_by_sector.items():
        if not endpoints:
            continue
        self_idx = sample_pos[sid]
        # In pycirclize (clockwise), 0.0 is the CCW edge and 1.0 is the CW edge.
        endpoints.sort(
            key=lambda ep: (
                -((sample_pos[ep[2]] - self_idx) % n_samples),
                -layout.chords[ep[0]].cm_length,
                ep[0],
                ep[1],
            )
        )
        width = 1.0 / len(endpoints)
        for slot_idx, (chord_idx, ep_num, _other_id) in enumerate(endpoints):
            start = slot_idx * width
            end = (slot_idx + 1) * width
            allocated[chord_idx][ep_num] = (sid, start, end)

    return [(pair[0], pair[1]) for pair in allocated]  # type: ignore[misc]


def render_circos_plot(
    layout: CircosLayout,
    output_path: Path,
    title: str | None = None,
    figsize: tuple[float, float] = (10.0, 10.0),
    dpi: int = 300,
    show_legend: bool = True,
) -> Figure:
    """Render and save a network IBD circos plot using pyCirclize.

    Parameters
    ----------
    layout : CircosLayout
        Prepared outer sector ordering, statuses, and chords.
    output_path : Path
        Destination file path for the saved plot (format inferred from suffix).
    title : str | None, default None
        Optional plot title displayed above the figure.
    figsize : tuple[float, float], default (10.0, 10.0)
        Figure width and height in inches.
    dpi : int, default 300
        Output resolution in dots per inch for raster formats.
    show_legend : bool, default True
        Whether to display legends for individual status and segment length.

    Returns
    -------
    Figure
        The rendered matplotlib ``Figure`` object (closed after saving).

    Raises
    ------
    ValueError
        If ``layout.ordered_samples`` is empty.
    """
    if not layout.ordered_samples:
        raise ValueError("Cannot render circos plot with no samples in the network.")

    sectors = {sample_id: 1.0 for sample_id in layout.ordered_samples}
    space = 4 if len(sectors) > 1 else 0
    circos = Circos(sectors, space=space)

    for sector in circos.sectors:
        status = layout.status_map.get(sector.name, "unknown")
        block_color = STATUS_COLORS.get(status, STATUS_COLORS["unknown"])
        track = sector.add_track((90, 100))
        track.axis(fc=block_color, ec="black", lw=0.6)
        sector.text(sector.name, r=105, size=9, orientation="vertical")

    chord_regions = _allocate_arc_slots(layout)
    for chord, (region1, region2) in zip(layout.chords, chord_regions):
        alpha = 0.7 if chord.is_self else 0.65
        circos.link(
            region1,
            region2,
            color=chord.color,
            alpha=alpha,
            allow_twist=False,
            zorder=chord.zorder,
        )

    fig = circos.plotfig(dpi=dpi, figsize=figsize)

    if title:
        fig.suptitle(title, fontsize=14, y=0.98)

    if show_legend:
        present_statuses = [s for s in STATUS_ORDER if s in layout.status_map.values()]
        status_handles = [
            mpatches.Patch(color=STATUS_COLORS[s], label=STATUS_LABELS[s])
            for s in present_statuses
        ]
        length_handles = [
            mpatches.Patch(color=color, label=label)
            for label, color, _zorder in LENGTH_BINS
        ]
        status_legend = fig.legend(
            handles=status_handles,
            title="Individual Status",
            loc="upper left",
            bbox_to_anchor=(0.01, 0.95),
            frameon=False,
        )
        fig.add_artist(status_legend)
        fig.legend(
            handles=length_handles,
            title="IBD Segment Length",
            loc="upper right",
            bbox_to_anchor=(0.99, 0.95),
            frameon=False,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return fig


def run_circos_plot(args: argparse.Namespace) -> None:
    """Execute the ``drive utilities circos-plot`` subcommand.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed command-line arguments for ``circos-plot``.
    """
    if args.phenotype_file is not None and (
        args.case_col is not None or args.exclude_col is not None
    ):
        logger.critical(
            "Cannot combine --phenotype-file with --case-col or --exclude-col."
        )
        sys.exit(1)

    try:
        found_networks, _missing = load_network_members(
            args.drive_file,
            {args.network_id},
            case_col=args.case_col,
            exclude_col=args.exclude_col,
        )
    except KeyError as exc:
        logger.critical(str(exc))
        sys.exit(1)

    if args.network_id not in found_networks:
        logger.critical(
            f"Network ID '{args.network_id}' was not found in {args.drive_file}."
        )
        sys.exit(1)

    members = found_networks[args.network_id]

    if args.phenotype_file is not None:
        try:
            status_map = resolve_status_from_phenotype_file(
                args.phenotype_file,
                members["samples"],
                phenotype_name=args.phenotype_name,
            )
        except (FileNotFoundError, ValueError) as exc:
            logger.critical(str(exc))
            sys.exit(1)
    else:
        status_map = build_status_map_from_members(members)

    filtered_ibd_df, indices = load_ibd_segments_for_target(
        ibd_file=args.ibd_file,
        target=args.target,
        format_name=args.format,
        min_cm=args.min_cm,
        segment_overlap=args.segment_overlap,
        threads=args.threads,
        keep_ids=members["samples"],
        max_memory=args.max_memory,
        temp_dir=args.temp_dir,
    )

    network_segments = filter_segments_by_haplotypes(
        filtered_ibd_df, members["haplotypes"]
    )

    if network_segments.is_empty():
        logger.critical(
            f"No phase-matched IBD segments found for network '{args.network_id}' "
            f"in target {args.target} (min_cm={args.min_cm})."
        )
        sys.exit(1)

    layout = build_circos_layout(
        members["samples"], status_map, network_segments, indices
    )

    status_counts = Counter(layout.status_map.values())
    bin_counts = Counter(chord.label for chord in layout.chords)
    logger.info(
        f"Network {args.network_id}: {len(layout.ordered_samples)} sample(s) "
        f"({dict(status_counts)}), {len(layout.chords)} segment chord(s) "
        f"({dict(bin_counts)}), {layout.self_chord_count} within-individual chord(s)."
    )

    title = (
        args.title
        if args.title is not None
        else f"Network {args.network_id} IBD Segments"
    )
    render_circos_plot(
        layout=layout,
        output_path=args.output,
        title=title,
        dpi=args.dpi,
    )
    logger.info(f"Saved circos plot to {args.output}.")
