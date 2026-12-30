"""Tests for gpx.cli module - Command-line interface functionality."""

import datetime as dt
import json
from pathlib import Path

import pytest

from gpx import GPX, Track, TrackSegment, Waypoint, read_gpx
from gpx.cli import _calculate_bounds, _gather_gpx_info, _parse_datetime, cli
from gpx.types import Latitude, Longitude

from .conftest import (
    CUSTOM_NS,
    GARMIN_TPX_NS,
    create_custom_extension,
    create_track_point_extension,
)


class TestMain:
    """Tests for the main CLI entry point."""

    def test_main_no_args_shows_help(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Test that calling main with no args shows help."""
        result = cli([])
        assert result == 0
        captured = capsys.readouterr()
        assert "usage:" in captured.out.lower()

    def test_main_version(self) -> None:
        """Test --version flag."""
        with pytest.raises(SystemExit) as exc_info:
            cli(["--version"])
        assert exc_info.value.code == 0

    def test_main_invalid_command(self) -> None:
        """Test that invalid command causes error."""
        # argparse will call sys.exit(2) for invalid commands
        with pytest.raises(SystemExit) as exc_info:
            cli(["invalid_command"])
        assert exc_info.value.code == 2


class TestValidateCommand:
    """Tests for the validate command."""

    def test_validate_valid_file(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test validating a valid GPX file."""
        result = cli(["validate", str(sample_gpx_file)])
        assert result == 0
        captured = capsys.readouterr()
        assert "Valid GPX file" in captured.out

    def test_validate_nonexistent_file(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test validating a non-existent file."""
        result = cli(["validate", "nonexistent.gpx"])
        assert result == 1
        captured = capsys.readouterr()
        assert "File not found" in captured.err

    def test_validate_malformed_file(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Test validating a not-well-formed XML file."""
        temp_file = tmp_path / "invalid.gpx"
        temp_file.write_text("not valid xml")
        result = cli(["validate", str(temp_file)])
        assert result == 1
        captured = capsys.readouterr()
        assert "not well-formed" in captured.out

    def test_validate_schema_error(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Test validating a file with a schema error (unknown element)."""
        temp_file = tmp_path / "bad.gpx"
        temp_file.write_text(
            '<?xml version="1.0"?>\n'
            '<gpx xmlns="http://www.topografix.com/GPX/1/1" '
            'version="1.1" creator="Test">\n'
            '  <wpt lat="52.0" lon="4.0"><nmae>oops</nmae></wpt>\n'
            "</gpx>\n"
        )
        result = cli(["validate", str(temp_file)])
        assert result == 1
        captured = capsys.readouterr()
        assert "unknown element" in captured.out
        assert "ERROR" in captured.out

    def test_validate_warning_not_strict(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Test that warnings alone do not fail validation."""
        temp_file = tmp_path / "warn.gpx"
        temp_file.write_text(
            '<?xml version="1.0"?>\n'
            '<gpx xmlns="http://www.topografix.com/GPX/1/1" '
            'version="1.0" creator="Test"/>\n'
        )
        result = cli(["validate", str(temp_file)])
        assert result == 0
        captured = capsys.readouterr()
        assert "WARNING" in captured.out
        assert "Valid GPX file" in captured.out

    def test_validate_strict_fails_on_warning(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Test that --strict makes warnings fail."""
        temp_file = tmp_path / "warn.gpx"
        temp_file.write_text(
            '<?xml version="1.0"?>\n'
            '<gpx xmlns="http://www.topografix.com/GPX/1/1" '
            'version="1.0" creator="Test"/>\n'
        )
        result = cli(["validate", "--strict", str(temp_file)])
        assert result == 1
        captured = capsys.readouterr()
        assert "WARNING" in captured.out
        # A failing run must not claim the file is valid.
        assert "Valid GPX file" not in captured.out

    def test_validate_strict_json_reports_passed_false(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Test that --strict --json reports valid=True but passed=False."""
        temp_file = tmp_path / "warn.gpx"
        temp_file.write_text(
            '<?xml version="1.0"?>\n'
            '<gpx xmlns="http://www.topografix.com/GPX/1/1" '
            'version="1.0" creator="Test"/>\n'
        )
        result = cli(["validate", "--strict", "--json", str(temp_file)])
        assert result == 1
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["valid"] is True
        assert data["passed"] is False
        assert data["warnings"] == 1

    def test_validate_json_output(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Test JSON validation report output."""
        temp_file = tmp_path / "bad.gpx"
        temp_file.write_text(
            '<?xml version="1.0"?>\n'
            '<gpx xmlns="http://www.topografix.com/GPX/1/1" '
            'version="1.1" creator="Test">\n'
            '  <wpt lat="91.0" lon="4.0"/>\n'
            "</gpx>\n"
        )
        result = cli(["validate", "--json", str(temp_file)])
        assert result == 1
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["valid"] is False
        assert data["errors"] == 1
        assert data["issues"][0]["severity"] == "error"

    def test_validate_json_nonexistent_file(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test JSON output for a non-existent file."""
        result = cli(["validate", "--json", "nonexistent.gpx"])
        assert result == 1
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert "error" in data


class TestInfoCommand:
    """Tests for the info command."""

    def test_info_basic(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test basic info output."""
        result = cli(["info", str(sample_gpx_file)])
        assert result == 0
        captured = capsys.readouterr()
        assert "GPX File:" in captured.out
        assert "Waypoints: 1" in captured.out
        assert "Routes: 1" in captured.out
        assert "Tracks: 1" in captured.out

    def test_info_json_output(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test JSON info output."""
        result = cli(["info", "--json", str(sample_gpx_file)])
        assert result == 0
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["waypoints"] == 1
        assert data["routes"] == 1
        assert data["tracks"] == 1

    def test_info_nonexistent_file(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Test info on non-existent file."""
        result = cli(["info", "nonexistent.gpx"])
        assert result == 1
        captured = capsys.readouterr()
        assert "File not found" in captured.err


class TestLocateCommand:
    """Tests for the locate command."""

    def test_locate_json_output(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test JSON output with one match per route and track."""
        result = cli(["locate", str(sample_gpx_file), "52.5300", "13.4150", "--json"])

        assert result == 0
        data = json.loads(capsys.readouterr().out)
        assert data["file"] == str(sample_gpx_file)
        assert data["query"] == {"latitude": 52.53, "longitude": 13.415}
        assert [match["source"] for match in data["matches"]] == ["route", "track"]

        route, track = data["matches"]
        original = read_gpx(sample_gpx_file)
        assert route["index"] == 0
        assert route["name"] == "City Tour"
        assert route["point"] == {
            "latitude": 52.53,
            "longitude": 13.415,
            "name": None,
        }
        assert route["distance_m"] == 0
        assert route["cumulative_distance_m"] == pytest.approx(
            original.rte[0].total_distance
        )
        assert route["progress"] == 1
        assert track["name"] == "Morning Run"
        assert track["distance_m"] > 0

    def test_locate_text_output(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test human-readable output for matching routes and tracks."""
        result = cli(["locate", str(sample_gpx_file), "52.5200", "13.4050"])

        assert result == 0
        output = capsys.readouterr().out
        assert "Query: 52.520000, 13.405000" in output
        assert "Route 1 (City Tour):" in output
        assert "Track 1 (Morning Run):" in output
        assert "Distance from query: 0.00 m" in output
        assert "Cumulative distance: 0.00 m" in output
        assert "Progress: 0.0%" in output

    def test_locate_max_distance_filters_matches(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test that routes and tracks without an eligible point are omitted."""
        result = cli(
            [
                "locate",
                str(sample_gpx_file),
                "52.5300",
                "13.4150",
                "--max-distance",
                "1",
                "--json",
            ]
        )

        assert result == 0
        data = json.loads(capsys.readouterr().out)
        assert len(data["matches"]) == 1
        assert data["matches"][0]["source"] == "route"

    def test_locate_cumulative_distance_limits(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test passing cumulative-distance limits to the location query."""
        original = read_gpx(sample_gpx_file)
        distance = original.rte[0].total_distance
        result = cli(
            [
                "locate",
                str(sample_gpx_file),
                "52.5200",
                "13.4050",
                "--min-cumulative-distance",
                str(distance),
                "--max-cumulative-distance",
                str(distance),
                "--json",
            ]
        )

        assert result == 0
        data = json.loads(capsys.readouterr().out)
        assert len(data["matches"]) == 1
        match = data["matches"][0]
        assert match["source"] == "route"
        assert match["cumulative_distance_m"] == pytest.approx(distance)
        assert match["progress"] == 1

    def test_locate_no_match(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test that no match is a successful result in both output formats."""
        arguments = [
            "locate",
            str(sample_gpx_file),
            "0",
            "0",
            "--max-distance",
            "1",
        ]

        assert cli([*arguments, "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["matches"] == []

        assert cli(arguments) == 0
        assert "No matching points found." in capsys.readouterr().out

    @pytest.mark.parametrize(
        ("options", "error"),
        [
            (["--max-distance", "-1"], "max_distance"),
            (["--min-cumulative-distance", "-1"], "min_cumulative_distance"),
            (
                [
                    "--min-cumulative-distance",
                    "2",
                    "--max-cumulative-distance",
                    "1",
                ],
                "max_cumulative_distance",
            ),
        ],
    )
    def test_locate_rejects_invalid_distance_options(
        self,
        sample_gpx_file: Path,
        capsys: pytest.CaptureFixture[str],
        options: list[str],
        error: str,
    ) -> None:
        """Test that location-query validation errors are reported."""
        result = cli(["locate", str(sample_gpx_file), "52.5200", "13.4050", *options])

        assert result == 1
        assert error in capsys.readouterr().err

    def test_locate_validates_limits_without_routes_or_tracks(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test limit validation even when there is nothing to search."""
        file_path = tmp_path / "empty.gpx"
        GPX().write_gpx(file_path)

        result = cli(["locate", str(file_path), "0", "0", "--max-distance", "-1"])

        assert result == 1
        assert "max_distance" in capsys.readouterr().err

    def test_locate_rejects_invalid_coordinate(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test that argparse rejects an out-of-range query coordinate."""
        with pytest.raises(SystemExit) as exc_info:
            cli(["locate", str(sample_gpx_file), "91", "13.4050"])

        assert exc_info.value.code == 2
        assert "invalid Latitude value" in capsys.readouterr().err

    def test_locate_nonexistent_file(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Test locating on a non-existent file."""
        result = cli(["locate", "nonexistent.gpx", "52.5200", "13.4050"])

        assert result == 1
        assert "File not found" in capsys.readouterr().err


class TestEditCommand:
    """Tests for the edit command."""

    def test_edit_output_file(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test edit with output file."""
        output_file = tmp_path / "output.gpx"
        result = cli(["edit", str(sample_gpx_file), "-o", str(output_file)])
        assert result == 0
        assert output_file.exists()

    def test_edit_reverse_tracks(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test edit with --reverse-tracks."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            ["edit", str(sample_gpx_file), "-o", str(output_file), "--reverse-tracks"]
        )
        assert result == 0
        gpx = read_gpx(output_file)
        # Check that track was reversed (last point is now first)
        assert float(gpx.trk[0].trkseg[0].trkpt[0].lat) == pytest.approx(
            52.522, rel=1e-3
        )

    def test_edit_rotate(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test edit with a positive point offset."""
        output_file = tmp_path / "output.gpx"

        result = cli(
            ["edit", str(sample_gpx_file), "-o", str(output_file), "--rotate", "1"]
        )

        assert result == 0
        original = read_gpx(sample_gpx_file)
        rotated = read_gpx(output_file)
        assert rotated.rte[0].rtept == (
            original.rte[0].rtept[1:] + original.rte[0].rtept[:1]
        )
        assert rotated.trk[0].trkseg[0].trkpt == (
            original.trk[0].trkseg[0].trkpt[1:] + original.trk[0].trkseg[0].trkpt[:1]
        )

    def test_edit_rotate_tracks_with_negative_offset(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test rotating only tracks with a negative point offset."""
        output_file = tmp_path / "output.gpx"

        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--rotate-tracks",
                "-1",
            ]
        )

        assert result == 0
        original = read_gpx(sample_gpx_file)
        rotated = read_gpx(output_file)
        assert rotated.rte[0].rtept == original.rte[0].rtept
        assert rotated.trk[0].trkseg[0].trkpt == (
            original.trk[0].trkseg[0].trkpt[-1:] + original.trk[0].trkseg[0].trkpt[:-1]
        )

    def test_edit_precision(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test edit with --precision."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            ["edit", str(sample_gpx_file), "-o", str(output_file), "--precision", "2"]
        )
        assert result == 0
        gpx = read_gpx(output_file)
        # Check that coordinates are rounded
        lat_str = str(gpx.wpt[0].lat)
        # Should have at most 2 decimal places
        assert len(lat_str.split(".")[1]) <= 2

    def test_edit_strip_all_metadata(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test edit with --strip-all-metadata."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--strip-all-metadata",
            ]
        )
        assert result == 0
        gpx = read_gpx(output_file)
        assert gpx.metadata is None

    def test_edit_split_time_gap(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test edit with --split-time-gap."""
        output_file = tmp_path / "output.gpx"
        # Sample track points are 1 minute apart; split at 30 seconds
        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--split-time-gap",
                "30",
            ]
        )
        assert result == 0
        gpx = read_gpx(output_file)
        assert len(gpx.trk[0].trkseg) == 3

    def test_edit_split_distance_gap(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test edit with --split-distance-gap."""
        output_file = tmp_path / "output.gpx"
        # Sample track points are ~130 m apart; split at 50 m
        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--split-distance-gap",
                "50",
            ]
        )
        assert result == 0
        gpx = read_gpx(output_file)
        assert len(gpx.trk[0].trkseg) == 3

    def test_edit_crop_at_distance(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test cropping routes and tracks at a cumulative distance."""
        original = read_gpx(sample_gpx_file)
        max_distance = original.trk[0].cumulative_distances[1]
        output_file = tmp_path / "output.gpx"

        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--crop-at-distance",
                str(max_distance),
            ]
        )

        assert result == 0
        cropped = read_gpx(output_file)
        assert len(cropped.wpt) == 1
        assert len(cropped.rte[0].rtept) == 1
        assert len(cropped.trk[0].trkseg[0].trkpt) == 2

    def test_edit_crop_at_zero_distance(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """A zero distance must trigger cropping rather than be treated as unset."""
        output_file = tmp_path / "output.gpx"

        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--crop-at-distance",
                "0",
            ]
        )

        assert result == 0
        cropped = read_gpx(output_file)
        assert len(cropped.wpt) == 1
        assert len(cropped.rte[0].rtept) == 1
        assert len(cropped.trk[0].trkseg[0].trkpt) == 1

    def test_edit_split_at_repeated_distances(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test passing multiple absolute cuts through repeated options."""
        original = read_gpx(sample_gpx_file)
        cumulative = original.trk[0].cumulative_distances
        cuts = [cumulative[1] / 2, cumulative[1]]
        output_file = tmp_path / "output.gpx"

        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--split-at-distance",
                str(cuts[0]),
                "--split-at-distance",
                str(cuts[1]),
            ]
        )

        assert result == 0
        split_gpx = read_gpx(output_file)
        assert [len(route.rtept) for route in split_gpx.rte] == [1, 2]
        assert [len(segment.trkpt) for segment in split_gpx.trk[0].trkseg] == [1, 2, 2]
        assert split_gpx.trk[0].total_distance == pytest.approx(
            original.trk[0].total_distance
        )

    def test_edit_split_at_percentage(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test splitting each route and track by percentage of its distance."""
        original = read_gpx(sample_gpx_file)
        output_file = tmp_path / "output.gpx"

        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--split-at-percentage",
                "50",
            ]
        )

        assert result == 0
        split_gpx = read_gpx(output_file)
        assert [len(route.rtept) for route in split_gpx.rte] == [1, 2]
        assert len(split_gpx.trk[0].trkseg) == 2
        assert sum(len(segment.trkpt) for segment in split_gpx.trk[0].trkseg) == 4
        assert split_gpx.trk[0].total_distance == pytest.approx(
            original.trk[0].total_distance
        )

    def test_edit_split_distance_modes_are_mutually_exclusive(
        self,
        sample_gpx_file: Path,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Absolute and percentage cuts cannot be requested together."""
        output_file = tmp_path / "output.gpx"

        with pytest.raises(SystemExit) as exc_info:
            cli(
                [
                    "edit",
                    str(sample_gpx_file),
                    "-o",
                    str(output_file),
                    "--split-at-distance",
                    "100",
                    "--split-at-percentage",
                    "50",
                ]
            )

        assert exc_info.value.code == 2
        assert "not allowed with" in capsys.readouterr().err
        assert not output_file.exists()

    @pytest.mark.parametrize(
        ("options", "error"),
        [
            (["--crop-at-distance", "-1"], "max_distance"),
            (
                [
                    "--split-at-distance",
                    "2",
                    "--split-at-distance",
                    "1",
                ],
                "strictly increasing",
            ),
            (["--split-at-percentage", "100"], "percentages"),
        ],
    )
    def test_edit_rejects_invalid_distance_options(
        self,
        sample_gpx_file: Path,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        options: list[str],
        error: str,
    ) -> None:
        """Operation validation errors are reported without writing output."""
        output_file = tmp_path / "output.gpx"

        result = cli(["edit", str(sample_gpx_file), "-o", str(output_file), *options])

        assert result == 1
        assert error in capsys.readouterr().err
        assert not output_file.exists()

    def test_edit_simplify(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test edit with --simplify."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--simplify",
                "1000",
            ]
        )
        assert result == 0
        gpx = read_gpx(output_file)
        # With a huge tolerance, only the endpoints of the track remain
        assert len(gpx.trk[0].trkseg[0].trkpt) == 2

    @pytest.mark.parametrize("filename", ["input.gpx", "backward"])
    def test_edit_fill_before_input(
        self,
        sample_gpx: GPX,
        tmp_path: Path,
        filename: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(tmp_path)
        output_file = tmp_path / "output.gpx"
        sample_gpx.trk[0].trkseg[0].trkpt[1].ele = None
        sample_gpx.write_gpx(Path(filename))
        args = ["edit", "--fill-missing-elevations", filename, "-o", str(output_file)]

        assert cli(args) == 0
        points = read_gpx(output_file).trk[0].trkseg[0].trkpt
        assert points[1].ele == points[0].ele

    def test_edit_fill_missing_elevations(
        self, sample_gpx: GPX, tmp_path: Path
    ) -> None:
        input_file = tmp_path / "input.gpx"
        output_file = tmp_path / "output.gpx"
        sample_gpx.trk[0].trkseg[0].trkpt[1].ele = None
        sample_gpx.rte[0].rtept[0].ele = None
        sample_gpx.write_gpx(input_file)
        args = ["edit", str(input_file), "-o", str(output_file)]

        assert cli(args) == 0
        assert read_gpx(output_file).trk[0].trkseg[0].trkpt[1].ele is None

        assert cli([*args, "--fill-missing-elevations"]) == 0
        points = read_gpx(output_file).trk[0].trkseg[0].trkpt
        assert points[0].ele is not None
        assert points[1].ele == points[0].ele
        assert read_gpx(output_file).rte[0].rtept[0].ele is None

        fill = [*args, "--fill-missing-elevations", "--fill-strategy"]
        assert cli([*fill, "backward"]) == 0
        points = read_gpx(output_file).trk[0].trkseg[0].trkpt
        assert points[1].ele == points[2].ele

        assert cli([*fill, "both"]) == 0
        filled = read_gpx(output_file)
        points = filled.trk[0].trkseg[0].trkpt
        assert points[1].ele == points[0].ele
        assert filled.rte[0].rtept[0].ele == sample_gpx.rte[0].rtept[1].ele

        with pytest.raises(SystemExit) as exc_info:
            cli([*fill, "unknown"])
        assert exc_info.value.code == 2

    def test_edit_strategy_requires_fill(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        output = tmp_path / "out.gpx"
        args = [
            "edit",
            str(sample_gpx_file),
            "-o",
            str(output),
            "--fill-strategy",
            "both",
        ]
        assert cli(args) == 1
        assert not output.exists()

    def test_edit_smooth(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test edit with --smooth."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            ["edit", str(sample_gpx_file), "-o", str(output_file), "--smooth", "3"]
        )
        assert result == 0
        gpx = read_gpx(output_file)
        assert len(gpx.trk[0].trkseg[0].trkpt) == 3

    def test_edit_smooth_invalid_window(
        self, sample_gpx_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test edit with an invalid --smooth window."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            ["edit", str(sample_gpx_file), "-o", str(output_file), "--smooth", "2"]
        )
        assert result == 1
        captured = capsys.readouterr()
        assert "window" in captured.err

    def test_edit_shift_time(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test edit with --shift-time."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "--shift-time",
                "3600",
            ]
        )
        assert result == 0
        original = read_gpx(sample_gpx_file)
        shifted = read_gpx(output_file)
        original_time = original.wpt[0].time
        assert original_time is not None
        assert shifted.wpt[0].time == original_time + dt.timedelta(hours=1)

    def test_edit_strip_extensions(self, tmp_path: Path) -> None:
        """Test edit with --strip-extensions."""
        input_file = tmp_path / "input.gpx"
        gpx = GPX(
            wpt=[
                Waypoint(
                    lat=Latitude("52.0"),
                    lon=Longitude("4.0"),
                    extensions=create_custom_extension("rating", "5"),
                )
            ],
            extensions=create_custom_extension("source", "TestApp"),
        )
        gpx.write_gpx(input_file)

        output_file = tmp_path / "output.gpx"
        result = cli(
            ["edit", str(input_file), "-o", str(output_file), "--strip-extensions"]
        )
        assert result == 0
        stripped = read_gpx(output_file)
        assert stripped.extensions is None
        assert stripped.wpt[0].extensions is None

    def test_edit_crop_with_zero_bound(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """A bound of 0 must trigger the crop (regression: any() treated 0 as falsy).

        sample_gpx points are all near (52.5, 13.4); a min-lat of 0 must keep
        them while a min-lat of 53 must drop them.
        """
        out_keep = tmp_path / "keep.gpx"
        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(out_keep),
                "--min-lat",
                "0",
            ]
        )
        assert result == 0
        kept = read_gpx(out_keep)
        assert len(kept.wpt) == 1

        out_drop = tmp_path / "drop.gpx"
        result = cli(
            [
                "edit",
                str(sample_gpx_file),
                "-o",
                str(out_drop),
                "--min-lat",
                "53",
            ]
        )
        assert result == 0
        dropped = read_gpx(out_drop)
        assert len(dropped.wpt) == 0

    def test_edit_strip_all_metadata_preserves_nsmap(self, tmp_path: Path) -> None:
        """`gpx edit --strip-all-metadata` must keep custom namespace prefixes.

        The prefix must survive an actual file round-trip, which means an
        element using that namespace has to be present (ElementTree drops
        unused xmlns declarations).
        """
        src = tmp_path / "with_ext.gpx"
        src.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<gpx xmlns="http://www.topografix.com/GPX/1/1" '
            f'xmlns:gpxtpx="{GARMIN_TPX_NS}" '
            'version="1.1" creator="TestApp">\n'
            "  <metadata><name>x</name></metadata>\n"
            '  <wpt lat="52.5" lon="13.4">\n'
            "    <extensions>\n"
            "      <gpxtpx:TrackPointExtension>\n"
            "        <gpxtpx:hr>120</gpxtpx:hr>\n"
            "      </gpxtpx:TrackPointExtension>\n"
            "    </extensions>\n"
            "  </wpt>\n"
            "</gpx>\n",
            encoding="utf-8",
        )

        out = tmp_path / "stripped.gpx"
        result = cli(
            [
                "edit",
                str(src),
                "-o",
                str(out),
                "--strip-all-metadata",
            ]
        )
        assert result == 0
        # Original prefix must survive the round-trip through `gpx edit`.
        assert f'xmlns:gpxtpx="{GARMIN_TPX_NS}"' in out.read_text(encoding="utf-8")


class TestMergeCommand:
    """Tests for the merge command."""

    def test_merge_two_files(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test merging two GPX files."""
        file1 = tmp_path / "file1.gpx"
        file2 = tmp_path / "file2.gpx"
        output_file = tmp_path / "output.gpx"

        sample_gpx.write_gpx(file1)
        sample_gpx.write_gpx(file2)

        result = cli(["merge", str(file1), str(file2), "-o", str(output_file)])
        assert result == 0

        merged = read_gpx(output_file)
        assert len(merged.wpt) == 2  # 1 from each file
        assert len(merged.rte) == 2
        assert len(merged.trk) == 2

    def test_merge_nonexistent_file(
        self, sample_gpx_file: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Test merge with non-existent file."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            ["merge", str(sample_gpx_file), "nonexistent.gpx", "-o", str(output_file)]
        )
        assert result == 1
        captured = capsys.readouterr()
        assert "File not found" in captured.err


class TestConvertCommand:
    """Tests for the convert command."""

    def test_convert_gpx_to_geojson(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test converting GPX to GeoJSON."""
        output_file = tmp_path / "output.geojson"
        result = cli(["convert", str(sample_gpx_file), "-o", str(output_file)])
        assert result == 0
        content = output_file.read_text()
        data = json.loads(content)
        assert data["type"] == "FeatureCollection"

    def test_convert_gpx_to_kml(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test converting GPX to KML."""
        output_file = tmp_path / "output.kml"
        result = cli(["convert", str(sample_gpx_file), "-o", str(output_file)])
        assert result == 0
        content = output_file.read_text()
        assert "<kml" in content

    def test_convert_geojson_to_gpx(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test converting GeoJSON to GPX."""
        input_file = tmp_path / "input.geojson"
        output_file = tmp_path / "output.gpx"

        sample_gpx.write_geojson(input_file)

        result = cli(["convert", str(input_file), "-o", str(output_file)])
        assert result == 0

        gpx = read_gpx(output_file)
        assert len(gpx.wpt) >= 1

    def test_convert_with_explicit_formats(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test converting with explicit format flags."""
        output_file = tmp_path / "output.json"
        result = cli(
            [
                "convert",
                str(sample_gpx_file),
                "-o",
                str(output_file),
                "-f",
                "gpx",
                "-t",
                "geojson",
            ]
        )
        assert result == 0

    def test_convert_nonexistent_file(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Test convert with non-existent file."""
        output_file = tmp_path / "output.geojson"
        result = cli(["convert", "nonexistent.gpx", "-o", str(output_file)])
        assert result == 1
        captured = capsys.readouterr()
        assert "File not found" in captured.err


class TestHelperFunctions:
    """Tests for CLI helper functions."""

    def test_parse_datetime_iso_full(self) -> None:
        """Test parsing full ISO datetime."""
        dt = _parse_datetime("2024-01-15T10:30:00")
        assert dt.year == 2024
        assert dt.month == 1
        assert dt.day == 15
        assert dt.hour == 10
        assert dt.minute == 30

    def test_parse_datetime_date_only(self) -> None:
        """Test parsing date only."""
        dt = _parse_datetime("2024-01-15")
        assert dt.year == 2024
        assert dt.month == 1
        assert dt.day == 15

    @pytest.mark.parametrize(
        ("dt_str", "expected"),
        [
            (
                "2024-01-15T10:30:00.5Z",
                dt.datetime(2024, 1, 15, 10, 30, 0, 500000, tzinfo=dt.UTC),
            ),
            (
                "2024-01-15T12:30:00+02:00",
                dt.datetime(2024, 1, 15, 10, 30, tzinfo=dt.UTC),
            ),
            (
                "2024-01-15T10:30",
                dt.datetime(2024, 1, 15, 10, 30, tzinfo=dt.UTC),
            ),
        ],
    )
    def test_parse_datetime_iso_variants(
        self, dt_str: str, expected: dt.datetime
    ) -> None:
        """Test parsing fractional seconds, UTC offsets and naive (UTC) datetimes."""
        assert _parse_datetime(dt_str) == expected

    def test_parse_datetime_invalid(self) -> None:
        """Test parsing invalid datetime."""
        with pytest.raises(ValueError, match="Invalid datetime format"):
            _parse_datetime("not a date")

    def test_calculate_bounds(self, sample_gpx: GPX) -> None:
        """Test bounds calculation."""
        bounds = _calculate_bounds(sample_gpx)
        assert "min_lat" in bounds
        assert "max_lat" in bounds
        assert "min_lon" in bounds
        assert "max_lon" in bounds
        assert bounds["min_lat"] <= bounds["max_lat"]
        assert bounds["min_lon"] <= bounds["max_lon"]

    def test_gather_gpx_info(self, sample_gpx: GPX) -> None:
        """Test gathering GPX info."""
        info = _gather_gpx_info(sample_gpx)
        assert info["creator"] == "TestApp"
        assert info["waypoints"] == 1
        assert info["routes"] == 1
        assert info["tracks"] == 1
        assert "metadata" in info
        assert info["metadata"]["name"] == "Test GPX"


class TestExtensionsInCLI:
    """Tests for extensions handling in CLI commands."""

    def test_validate_file_with_extensions(
        self, gpx_with_extensions_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test validating a GPX file with extensions."""
        result = cli(["validate", str(gpx_with_extensions_file)])
        assert result == 0
        captured = capsys.readouterr()
        assert "Valid GPX file" in captured.out

    def test_info_file_with_extensions(
        self, gpx_with_extensions_file: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Test info command on file with extensions."""
        result = cli(["info", str(gpx_with_extensions_file)])
        assert result == 0
        captured = capsys.readouterr()
        assert "GPX File:" in captured.out
        assert "Tracks: 1" in captured.out

    def test_edit_preserves_gpx_extensions(
        self, gpx_with_extensions_file: Path, tmp_path: Path
    ) -> None:
        """Test that edit command preserves GPX-level extensions."""
        output_file = tmp_path / "output.gpx"
        result = cli(["edit", str(gpx_with_extensions_file), "-o", str(output_file)])
        assert result == 0

        gpx = read_gpx(output_file)
        assert gpx.extensions is not None
        assert gpx.extensions.get_text("source", namespace=CUSTOM_NS) == "TestApp"

    def test_edit_preserves_metadata_extensions(
        self, gpx_with_extensions_file: Path, tmp_path: Path
    ) -> None:
        """Test that edit command preserves metadata extensions."""
        output_file = tmp_path / "output.gpx"
        result = cli(["edit", str(gpx_with_extensions_file), "-o", str(output_file)])
        assert result == 0

        gpx = read_gpx(output_file)
        assert gpx.metadata is not None
        assert gpx.metadata.extensions is not None
        assert gpx.metadata.extensions.get_text("version", namespace=CUSTOM_NS) == "1.0"

    def test_edit_preserves_track_point_extensions(
        self, gpx_with_extensions_file: Path, tmp_path: Path
    ) -> None:
        """Test that edit command preserves track point extensions."""
        output_file = tmp_path / "output.gpx"
        result = cli(["edit", str(gpx_with_extensions_file), "-o", str(output_file)])
        assert result == 0

        gpx = read_gpx(output_file)
        point = gpx.trk[0].trkseg[0].trkpt[0]
        assert point.extensions is not None
        assert point.extensions.get_text("hr", namespace=GARMIN_TPX_NS) == "140"

    def test_edit_reverse_preserves_extensions(
        self, gpx_with_extensions_file: Path, tmp_path: Path
    ) -> None:
        """Test that reverse operation preserves all extensions."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            [
                "edit",
                str(gpx_with_extensions_file),
                "-o",
                str(output_file),
                "--reverse-tracks",
            ]
        )
        assert result == 0

        gpx = read_gpx(output_file)

        # Track extensions preserved
        assert gpx.trk[0].extensions is not None
        assert (
            gpx.trk[0].extensions.get_text("activity", namespace=CUSTOM_NS) == "running"
        )

        # Segment extensions preserved
        assert gpx.trk[0].trkseg[0].extensions is not None
        assert (
            gpx.trk[0].trkseg[0].extensions.get_text("lap", namespace=CUSTOM_NS) == "1"
        )

        # Point extensions preserved (reversed order, so last point is now first)
        first_point = gpx.trk[0].trkseg[0].trkpt[0]
        assert first_point.extensions is not None
        # After reverse, first point should have hr=150 (was last)
        assert first_point.extensions.get_text("hr", namespace=GARMIN_TPX_NS) == "150"

    def test_edit_precision_preserves_extensions(
        self, gpx_with_extensions_file: Path, tmp_path: Path
    ) -> None:
        """Test that precision reduction preserves extensions."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            [
                "edit",
                str(gpx_with_extensions_file),
                "-o",
                str(output_file),
                "--precision",
                "4",
            ]
        )
        assert result == 0

        gpx = read_gpx(output_file)
        point = gpx.trk[0].trkseg[0].trkpt[0]
        assert point.extensions is not None
        assert point.extensions.get_text("hr", namespace=GARMIN_TPX_NS) == "140"

    def test_edit_crop_preserves_extensions(
        self, gpx_with_extensions: GPX, tmp_path: Path
    ) -> None:
        """Test that crop operation preserves extensions on remaining points."""
        gpx_file = tmp_path / "input.gpx"
        output_file = tmp_path / "output.gpx"
        gpx_with_extensions.write_gpx(gpx_file)

        result = cli(
            [
                "edit",
                str(gpx_file),
                "-o",
                str(output_file),
                "--min-lat",
                "52.0",
                "--max-lat",
                "53.0",
                "--min-lon",
                "13.0",
                "--max-lon",
                "14.0",
            ]
        )
        assert result == 0

        gpx = read_gpx(output_file)

        # GPX extensions preserved
        assert gpx.extensions is not None

        # Track points that remain should have extensions
        if gpx.trk and gpx.trk[0].trkseg and gpx.trk[0].trkseg[0].trkpt:
            point = gpx.trk[0].trkseg[0].trkpt[0]
            assert point.extensions is not None

    def test_edit_trim_preserves_extensions(
        self, gpx_with_extensions: GPX, tmp_path: Path
    ) -> None:
        """Test that time trim preserves extensions on remaining points."""
        gpx_file = tmp_path / "input.gpx"
        output_file = tmp_path / "output.gpx"
        gpx_with_extensions.write_gpx(gpx_file)

        result = cli(
            [
                "edit",
                str(gpx_file),
                "-o",
                str(output_file),
                "--start",
                "2024-01-15T10:00:30",
                "--end",
                "2024-01-15T10:01:30",
            ]
        )
        assert result == 0

        gpx = read_gpx(output_file)

        # GPX extensions preserved
        assert gpx.extensions is not None

        # Track points that remain should have extensions
        if gpx.trk and gpx.trk[0].trkseg and gpx.trk[0].trkseg[0].trkpt:
            point = gpx.trk[0].trkseg[0].trkpt[0]
            assert point.extensions is not None

    def test_edit_strip_metadata_preserves_gpx_extensions(
        self, gpx_with_extensions_file: Path, tmp_path: Path
    ) -> None:
        """Test that stripping metadata preserves GPX-level extensions."""
        output_file = tmp_path / "output.gpx"
        result = cli(
            [
                "edit",
                str(gpx_with_extensions_file),
                "-o",
                str(output_file),
                "--strip-all-metadata",
            ]
        )
        assert result == 0

        gpx = read_gpx(output_file)

        # Metadata is stripped
        assert gpx.metadata is None

        # But GPX-level extensions are preserved
        assert gpx.extensions is not None
        assert gpx.extensions.get_text("source", namespace=CUSTOM_NS) == "TestApp"

    def test_merge_preserves_extensions(
        self, gpx_with_extensions: GPX, tmp_path: Path
    ) -> None:
        """Test that merge command preserves extensions from all files."""
        file1 = tmp_path / "file1.gpx"
        file2 = tmp_path / "file2.gpx"
        output_file = tmp_path / "output.gpx"

        # Create two files with extensions
        gpx_with_extensions.write_gpx(file1)

        # Create second file with different extension values
        gpx2 = GPX(
            creator="TestApp2",
            trk=[
                Track(
                    name="Afternoon Run",
                    extensions=create_custom_extension("activity", "cycling"),
                    trkseg=[
                        TrackSegment(
                            trkpt=[
                                Waypoint(
                                    lat=Latitude("52.6000"),
                                    lon=Longitude("13.5000"),
                                    extensions=create_track_point_extension(
                                        "160", "95"
                                    ),
                                ),
                            ]
                        )
                    ],
                )
            ],
        )
        gpx2.write_gpx(file2)

        result = cli(["merge", str(file1), str(file2), "-o", str(output_file)])
        assert result == 0

        merged = read_gpx(output_file)

        # Should have 2 tracks
        assert len(merged.trk) == 2

        # First track should have original extensions
        assert merged.trk[0].extensions is not None
        assert (
            merged.trk[0].extensions.get_text("activity", namespace=CUSTOM_NS)
            == "running"
        )

        # Second track should have its extensions
        assert merged.trk[1].extensions is not None
        assert (
            merged.trk[1].extensions.get_text("activity", namespace=CUSTOM_NS)
            == "cycling"
        )

        # Track points should have extensions
        assert merged.trk[0].trkseg[0].trkpt[0].extensions is not None
        assert merged.trk[1].trkseg[0].trkpt[0].extensions is not None

    def test_convert_gpx_to_gpx_preserves_extensions(
        self, gpx_with_extensions_file: Path, tmp_path: Path
    ) -> None:
        """Test that GPX to GPX conversion preserves extensions."""
        output_file = tmp_path / "output.gpx"
        result = cli(["convert", str(gpx_with_extensions_file), "-o", str(output_file)])
        assert result == 0

        gpx = read_gpx(output_file)

        # GPX extensions preserved
        assert gpx.extensions is not None
        assert gpx.extensions.get_text("source", namespace=CUSTOM_NS) == "TestApp"

        # Track point extensions preserved
        assert gpx.trk[0].trkseg[0].trkpt[0].extensions is not None


#: A GPX document with a schema error (an unknown element ``<nmae>``).
_SCHEMA_ERROR_GPX = (
    '<?xml version="1.0"?>\n'
    '<gpx xmlns="http://www.topografix.com/GPX/1/1" '
    'version="1.1" creator="Test">\n'
    '  <wpt lat="52.0" lon="4.0"><nmae>oops</nmae></wpt>\n'
    "</gpx>\n"
)

#: A GPX document that is schema-valid but yields a warning (version != 1.1).
_SCHEMA_WARNING_GPX = (
    '<?xml version="1.0"?>\n'
    '<gpx xmlns="http://www.topografix.com/GPX/1/1" '
    'version="1.0" creator="Test">\n'
    '  <wpt lat="52.0" lon="4.0"/>\n'
    "</gpx>\n"
)


class TestStrictMode:
    """Tests for the shared ``--strict`` option on file-reading commands."""

    def test_info_strict_fails_on_error(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """``info --strict`` aborts on a schema error."""
        input_file = tmp_path / "bad.gpx"
        input_file.write_text(_SCHEMA_ERROR_GPX)

        result = cli(["info", "--strict", str(input_file)])
        assert result == 1
        captured = capsys.readouterr()
        assert "unknown element" in captured.err

    def test_info_lenient_ignores_error(self, tmp_path: Path) -> None:
        """Without ``--strict``, schema errors are ignored (lenient default)."""
        input_file = tmp_path / "bad.gpx"
        input_file.write_text(_SCHEMA_ERROR_GPX)

        result = cli(["info", str(input_file)])
        assert result == 0

    def test_info_strict_warns_but_succeeds(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """``info --strict`` prints warnings to stderr but does not abort."""
        input_file = tmp_path / "warn.gpx"
        input_file.write_text(_SCHEMA_WARNING_GPX)

        result = cli(["info", "--strict", str(input_file)])
        assert result == 0
        captured = capsys.readouterr()
        assert "WARNING" in captured.err
        assert "GPX File:" in captured.out

    def test_edit_strict_fails_on_error(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """``edit --strict`` aborts on a schema error and writes no output."""
        input_file = tmp_path / "bad.gpx"
        input_file.write_text(_SCHEMA_ERROR_GPX)
        output_file = tmp_path / "out.gpx"

        result = cli(["edit", "--strict", str(input_file), "-o", str(output_file)])
        assert result == 1
        assert not output_file.exists()
        captured = capsys.readouterr()
        assert "unknown element" in captured.err

    def test_edit_strict_warns_but_writes(self, tmp_path: Path) -> None:
        """``edit --strict`` still writes output when there are only warnings."""
        input_file = tmp_path / "warn.gpx"
        input_file.write_text(_SCHEMA_WARNING_GPX)
        output_file = tmp_path / "out.gpx"

        result = cli(["edit", "--strict", str(input_file), "-o", str(output_file)])
        assert result == 0
        assert output_file.exists()

    def test_merge_strict_fails_on_error(
        self, sample_gpx: GPX, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """``merge --strict`` aborts when any input has a schema error."""
        good_file = tmp_path / "good.gpx"
        sample_gpx.write_gpx(good_file)
        bad_file = tmp_path / "bad.gpx"
        bad_file.write_text(_SCHEMA_ERROR_GPX)
        output_file = tmp_path / "out.gpx"

        result = cli(
            ["merge", "--strict", str(good_file), str(bad_file), "-o", str(output_file)]
        )
        assert result == 1
        assert not output_file.exists()
        captured = capsys.readouterr()
        assert "unknown element" in captured.err

    def test_merge_strict_valid_inputs(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """``merge --strict`` succeeds when all inputs are valid."""
        file1 = tmp_path / "file1.gpx"
        file2 = tmp_path / "file2.gpx"
        sample_gpx.write_gpx(file1)
        sample_gpx.write_gpx(file2)
        output_file = tmp_path / "out.gpx"

        result = cli(
            ["merge", "--strict", str(file1), str(file2), "-o", str(output_file)]
        )
        assert result == 0
        assert output_file.exists()

    def test_convert_strict_fails_on_error(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """``convert --strict`` aborts on a schema error in GPX input."""
        input_file = tmp_path / "bad.gpx"
        input_file.write_text(_SCHEMA_ERROR_GPX)
        output_file = tmp_path / "out.geojson"

        result = cli(["convert", "--strict", str(input_file), "-o", str(output_file)])
        assert result == 1
        assert not output_file.exists()
        captured = capsys.readouterr()
        assert "unknown element" in captured.err

    def test_convert_strict_skips_non_gpx_input(
        self, sample_gpx: GPX, tmp_path: Path
    ) -> None:
        """``convert --strict`` ignores validation for non-GPX input."""
        input_file = tmp_path / "input.geojson"
        output_file = tmp_path / "out.gpx"
        sample_gpx.write_geojson(input_file)

        result = cli(["convert", "--strict", str(input_file), "-o", str(output_file)])
        assert result == 0
        assert output_file.exists()
