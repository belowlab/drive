"""Unit and integration tests for the drive utilities circos-plot subcommand."""

from argparse import Namespace
import gzip
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import polars as pl
import pytest

from drive import drive as drive_main
from drive.filters import filter_segments_by_haplotypes
from drive.helper_funcs import open_reader
from drive.models import create_indices
from drive.parser import (
    generate_cmd_parser,
    load_network_members,
    strip_phase_suffix,
)
from drive.utilities.circos_plot import (
    STATUS_COLORS,
    build_circos_layout,
    build_status_map_from_members,
    classify_segment_color,
    render_circos_plot,
    resolve_status_from_phenotype_file,
    run_circos_plot,
)


@pytest.fixture
def mock_drive_pheno_file(tmp_path: Path) -> Path:
    """Create a mock DRIVE results file containing case and excluded columns."""
    file_path = tmp_path / "mock_results.drive_networks.txt"
    rows = [
        "clstID\tn.total\tn.haplotype\ttrue.positive.n\ttrue.positive\tfalst.postive\tIDs\tID.haplotype\ttraitA_cases_in_network\ttraitA_excluded_in_network\ttraitB_cases_in_network\n",
        "0\t4\t4\t4\t0.6667\t0\t30,130,861,842\t130.1,842.1,30.2,861.2\t130.1,842\t30\tN/A\n",
        "1\t2\t2\t1\t1.0000\t0\t223,443\t223.1,443.1\tN/A\tNone\t223\n",
    ]
    file_path.write_text("".join(rows), encoding="utf-8")
    return file_path


@pytest.mark.unit
def test_strip_phase_suffix() -> None:
    """Only a single trailing .1 or .2 suffix is stripped."""
    assert strip_phase_suffix("12345.1") == "12345"
    assert strip_phase_suffix("12345.2") == "12345"
    assert strip_phase_suffix(" 6789.1 ") == "6789"
    assert strip_phase_suffix("12345") == "12345"
    assert strip_phase_suffix("subj.100") == "subj.100"
    assert strip_phase_suffix("subj.2.1") == "subj.2"


@pytest.mark.unit
def test_open_reader_plaintext_and_gz(tmp_path: Path) -> None:
    """open_reader handles both plaintext and gzip-compressed UTF-8 files."""
    txt_path = tmp_path / "sample.txt"
    txt_path.write_text("hello\nworld\n", encoding="utf-8")

    gz_path = tmp_path / "sample.txt.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as fh:
        fh.write("hello\ngzip\n")

    with open_reader(txt_path) as fh:
        assert fh.read() == "hello\nworld\n"
    with open_reader(gz_path) as fh:
        assert fh.read() == "hello\ngzip\n"


@pytest.mark.unit
def test_load_network_members_case_col_and_excluded(
    mock_drive_pheno_file: Path, tmp_path: Path
) -> None:
    """Verify explicit exclude_col, companion auto-detection, missing sentinels, and .gz."""
    # Auto-detect companion traitA_excluded_in_network
    found, missing = load_network_members(
        mock_drive_pheno_file, {"0", "999"}, case_col="traitA_cases_in_network"
    )
    assert missing == {"999"}
    assert found["0"]["cases"] == {"130", "842"}
    assert found["0"]["excluded"] == {"30"}

    # Explicit exclude_col + N/A and None sentinels
    found_explicit, _ = load_network_members(
        mock_drive_pheno_file,
        {"1"},
        case_col="traitA_cases_in_network",
        exclude_col="traitA_excluded_in_network",
    )
    assert found_explicit["1"]["cases"] == set()
    assert found_explicit["1"]["excluded"] == set()

    # Gzipped input
    gz_path = tmp_path / "mock_results.drive_networks.txt.gz"
    with open(mock_drive_pheno_file, "rb") as f_in, gzip.open(gz_path, "wb") as f_out:
        f_out.writelines(f_in)
    found_gz, missing_gz = load_network_members(
        gz_path, {"0"}, case_col="traitB_cases_in_network"
    )
    assert missing_gz == set()
    assert found_gz["0"]["cases"] == set()
    assert found_gz["0"]["excluded"] == set()

    # Missing columns raise KeyError
    with pytest.raises(KeyError, match="Case column"):
        load_network_members(mock_drive_pheno_file, {"0"}, case_col="does_not_exist")
    with pytest.raises(KeyError, match="Exclude column"):
        load_network_members(
            mock_drive_pheno_file, {"0"}, exclude_col="does_not_exist"
        )


@pytest.mark.unit
def test_filter_segments_by_haplotypes() -> None:
    """Keep phase-matched and ind.1-ind.2 inbreeding pairs; drop wrong-phase pairs."""
    df = pl.DataFrame(
        {
            "hapid1": ["10.1", "10.2", "10.1"],
            "hapid2": ["20.2", "20.1", "10.2"],
            "cm": [5.0, 4.0, 12.0],
        }
    )
    result = filter_segments_by_haplotypes(df, {"10.1", "10.2", "20.2"})
    assert result.shape[0] == 2
    pairs = list(zip(result["hapid1"].to_list(), result["hapid2"].to_list()))
    assert pairs == [("10.1", "20.2"), ("10.1", "10.2")]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("cm_length", "expected_label", "expected_color", "expected_zorder"),
    [
        (0.0, "[0, 3) cM", "#808080", 1),
        (2.999, "[0, 3) cM", "#808080", 1),
        (3.0, "[3, 10) cM", "#d62728", 2),
        (9.999, "[3, 10) cM", "#d62728", 2),
        (10.0, "[10, inf) cM", "#1f77b4", 3),
        (25.5, "[10, inf) cM", "#1f77b4", 3),
    ],
)
def test_classify_segment_color(
    cm_length: float,
    expected_label: str,
    expected_color: str,
    expected_zorder: int,
) -> None:
    """Check length threshold boundaries and z-order."""
    assert classify_segment_color(cm_length) == (
        expected_label,
        expected_color,
        expected_zorder,
    )


@pytest.mark.unit
def test_classify_segment_color_negative_raises() -> None:
    """Negative segment lengths raise ValueError."""
    with pytest.raises(ValueError, match="non-negative"):
        classify_segment_color(-0.1)


@pytest.mark.unit
def test_build_status_map_from_members() -> None:
    """Defaults to unknown without status sets; otherwise assigns case/excluded/control."""
    no_status = {"samples": {"10.1", "20"}, "haplotypes": {"10.1", "20.2"}}
    assert build_status_map_from_members(no_status) == {
        "10": "unknown",
        "20": "unknown",
    }

    with_status = {
        "samples": {"10", "20", "30"},
        "haplotypes": {"10.1", "20.1", "30.2"},
        "cases": {"10"},
        "excluded": {"20"},
    }
    assert build_status_map_from_members(with_status) == {
        "10": "case",
        "20": "excluded",
        "30": "control",
    }


@pytest.mark.unit
def test_resolve_status_from_phenotype_file(tmp_path: Path) -> None:
    """Matches phased sample IDs against unphased phenotype IDs and handles multi-column files."""
    single_pheno = tmp_path / "single.tsv"
    single_pheno.write_text(
        "GRID\tstatus\n10\t1\n20\t0\n30\t-1\n40\tNA\n",
        encoding="utf-8",
    )
    status = resolve_status_from_phenotype_file(
        single_pheno, ["10.1", "20.2", "30.1", "40", "99.1"]
    )
    assert status == {
        "10": "case",
        "20": "control",
        "30": "excluded",
        "40": "excluded",
        "99": "unknown",
    }

    multi_pheno = tmp_path / "multi.tsv"
    multi_pheno.write_text(
        "GRID\tphenoA\tphenoB\n10\t1\t0\n20\t0\t1\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="multiple phenotypes"):
        resolve_status_from_phenotype_file(multi_pheno, ["10", "20"])

    multi_status = resolve_status_from_phenotype_file(
        multi_pheno, ["10.2", "20.1"], phenotype_name="phenoB"
    )
    assert multi_status == {"10": "control", "20": "case"}


@pytest.mark.unit
def test_build_circos_layout_self_and_multi_chords() -> None:
    """Retains zero-segment samples, self-chords (inbreeding), and overlapping multi-chords."""
    indices = create_indices("hapibd")
    segments_df = pl.DataFrame(
        {
            indices.id1_indx: ["10", "10", "10"],
            indices.id2_indx: ["20", "20", "10"],
            indices.cM_indx: [12.0, 2.5, 5.0],
        }
    )
    status_map = {"10": "case", "20": "control", "30": "excluded", "40": "unknown"}
    layout = build_circos_layout({"40", "20", "10", "30"}, status_map, segments_df, indices)

    assert layout.ordered_samples == ["10", "20", "30", "40"]
    assert len(layout.chords) == 3
    assert layout.self_chord_count == 1
    # Sorted by ascending z-order so longer blue segments render on top
    assert [c.color for c in layout.chords] == ["#808080", "#d62728", "#1f77b4"]
    assert any(c.is_self and c.id1 == "10" and c.id2 == "10" for c in layout.chords)


@pytest.mark.unit
def test_render_circos_plot_outputs_file(tmp_path: Path) -> None:
    """Renders PNG and SVG plots including self-chord, multi-chord, and light grey unknown."""
    indices = create_indices("hapibd")
    segments_df = pl.DataFrame(
        {
            indices.id1_indx: ["10", "10", "10"],
            indices.id2_indx: ["20", "20", "10"],
            indices.cM_indx: [2.0, 6.0, 12.0],
        }
    )
    status_map = {"10": "case", "20": "control", "30": "unknown"}
    layout = build_circos_layout({"10", "20", "30"}, status_map, segments_df, indices)

    assert STATUS_COLORS["unknown"] == "#d3d3d3"

    png_path = tmp_path / "nested" / "plot.png"
    svg_path = tmp_path / "plot.svg"

    render_circos_plot(layout, png_path, title="Test Plot", dpi=100)
    render_circos_plot(layout, svg_path, title="Test Plot SVG")

    assert png_path.exists() and png_path.stat().st_size > 0
    assert svg_path.exists() and svg_path.stat().st_size > 0
    svg_text = svg_path.read_text(encoding="utf-8")
    assert "#d3d3d3" in svg_text.lower()


@pytest.mark.unit
def test_cli_parser_circos_plot(tmp_path: Path) -> None:
    """CLI parser accepts --case-col + --exclude-col, --phenotype-file, and rejects conflicts."""
    drive_file = tmp_path / "results.drive_networks.txt"
    ibd_file = tmp_path / "segments.ibd.gz"
    pheno_file = tmp_path / "pheno.tsv"
    for path in (drive_file, ibd_file, pheno_file):
        path.write_text("x\n", encoding="utf-8")

    parser = generate_cmd_parser()

    args_cols = parser.parse_args(
        [
            "utilities",
            "circos-plot",
            "-n",
            "0",
            "-i",
            str(drive_file),
            "--ibd",
            str(ibd_file),
            "-t",
            "20:4666882-4682236",
            "--case-col",
            "trait_cases_in_network",
            "--exclude-col",
            "trait_excluded_in_network",
            "-o",
            str(tmp_path / "out.png"),
        ]
    )
    assert args_cols.case_col == "trait_cases_in_network"
    assert args_cols.exclude_col == "trait_excluded_in_network"
    assert args_cols.min_cm == 3.0

    # Combining --phenotype-file with --case-col fails cleanly in run_circos_plot
    conflict_args = Namespace(
        phenotype_file=pheno_file,
        case_col="trait_cases_in_network",
        exclude_col=None,
    )
    with pytest.raises(SystemExit) as exc_info:
        run_circos_plot(conflict_args)
    assert exc_info.value.code == 1


@pytest.mark.unit
def test_drive_main_creates_missing_output_parent(tmp_path: Path) -> None:
    """drive.main creates args.output.parent before configuring the logger."""
    out_file = tmp_path / "new_subdir" / "deep" / "plot.png"
    assert not out_file.parent.exists()

    mock_args = Namespace(
        output=out_file,
        log_filename="drive.log",
        verbose=0,
        log_to_console=True,
        func=MagicMock(),
    )
    mock_parser = MagicMock()
    mock_parser.parse_args.return_value = mock_args

    with (
        patch.object(drive_main, "generate_cmd_parser", return_value=mock_parser),
        patch.object(drive_main.CustomLogger, "create_logger", return_value=MagicMock()),
        patch.object(sys, "argv", ["drive", "utilities", "circos-plot"]),
    ):
        drive_main.main()

    assert out_file.parent.exists()
    mock_args.func.assert_called_once_with(mock_args)


@pytest.mark.integtest
def test_circos_plot_end_to_end_with_case_col(tmp_path: Path) -> None:
    """Generate a circos plot using --case-col and auto-detected excluded column."""
    drive_file = Path("tests/test_outputs/test_drive_phenomewide_output.drive_networks.txt")
    ibd_file = Path("tests/test_inputs/simulated_ibd_test_data_v2_chr20.ibd.gz")
    out_file = tmp_path / "network_7_case_col.png"

    args = Namespace(
        network_id="7",
        drive_file=drive_file,
        ibd_file=ibd_file,
        target="20:4666882-4682236",
        format="hapibd",
        min_cm=3.0,
        segment_overlap="contains",
        threads=2,
        max_memory=None,
        temp_dir=None,
        case_col="phenoC_cases_in_network",
        exclude_col=None,
        phenotype_file=None,
        phenotype_name=None,
        title=None,
        dpi=100,
        output=out_file,
    )

    run_circos_plot(args)
    assert out_file.exists() and out_file.stat().st_size > 0


@pytest.mark.integtest
def test_circos_plot_end_to_end_with_phenotype_file(tmp_path: Path) -> None:
    """Generate a circos plot using an external phenotype file with unphased IDs."""
    drive_file = Path(
        "tests/test_inputs/integration_dendrogram_test_results_no_pheno.drive_networks.txt"
    )
    ibd_file = Path("tests/test_inputs/simulated_ibd_test_data_v2_chr20.ibd.gz")
    pheno_file = tmp_path / "network_0_pheno.tsv"
    pheno_file.write_text(
        "GRID\tstatus\n30\t1\n130\t0\n861\t-1\n842\t0\n",
        encoding="utf-8",
    )
    out_file = tmp_path / "network_0_pheno.svg"

    args = Namespace(
        network_id="0",
        drive_file=drive_file,
        ibd_file=ibd_file,
        target="20:4666882-4682236",
        format="hapibd",
        min_cm=0.0,
        segment_overlap="contains",
        threads=2,
        max_memory=None,
        temp_dir=None,
        case_col=None,
        exclude_col=None,
        phenotype_file=pheno_file,
        phenotype_name=None,
        title="Network 0 Test",
        dpi=100,
        output=out_file,
    )

    run_circos_plot(args)
    assert out_file.exists() and out_file.stat().st_size > 0
