"""Tests for gpx.operations module - Edit and merge operations."""

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from gpx import (
    GPX,
    Bounds,
    Metadata,
    Person,
    Route,
    Track,
    TrackSegment,
    Waypoint,
    crop,
    crop_at_distance,
    fill_missing_elevations,
    filter_points,
    merge,
    reduce_precision,
    reverse,
    rotate,
    shift_time,
    simplify,
    smooth,
    split,
    split_at_distances,
    strip_extensions,
    strip_metadata,
    trim,
)
from gpx.types import Latitude, Longitude

from .conftest import CUSTOM_NS, GARMIN_TPX_NS


def make_track_gpx(points: list[Waypoint]) -> GPX:
    """Create a GPX with a single track containing a single segment."""
    return GPX(trk=[Track(trkseg=[TrackSegment(trkpt=points)])])


def make_points(
    coords: list[tuple[str, str]],
    *,
    minutes_apart: int | None = 1,
) -> list[Waypoint]:
    """Create waypoints from (lat, lon) strings, optionally with timestamps."""
    start = dt.datetime(2024, 1, 15, 10, 0, 0, tzinfo=dt.UTC)
    return [
        Waypoint(
            lat=Latitude(lat),
            lon=Longitude(lon),
            time=start + dt.timedelta(minutes=i * minutes_apart)
            if minutes_apart is not None
            else None,
        )
        for i, (lat, lon) in enumerate(coords)
    ]


def make_roundoff_track() -> Track:
    """Create a multi-segment track sensitive to floating-point summation order."""
    coords = [
        (25, -119),
        (-2, 5),
        (53, 166),
        (-51, 153),
        (39, -31),
        (-6, 109),
    ]
    points = make_points(
        [(str(lat), str(lon)) for lat, lon in coords], minutes_apart=None
    )
    return Track(
        trkseg=[
            TrackSegment(trkpt=points[:3]),
            TrackSegment(trkpt=points[3:]),
        ]
    )


class TestFilterPoints:
    """Tests for the filter_points operation."""

    def test_filter_points_keeps_matching(self, sample_gpx: GPX) -> None:
        """Points matching the predicate are kept."""
        filtered = filter_points(sample_gpx, lambda _: True)
        assert len(filtered.wpt) == len(sample_gpx.wpt)
        assert len(filtered.rte) == len(sample_gpx.rte)
        assert len(filtered.trk) == len(sample_gpx.trk)

    def test_filter_points_drops_empty_containers(self, sample_gpx: GPX) -> None:
        """Routes, segments and tracks that end up empty are dropped."""
        filtered = filter_points(sample_gpx, lambda _: False)
        assert filtered.wpt == []
        assert filtered.rte == []
        assert filtered.trk == []

    def test_filter_points_does_not_mutate_input(self, sample_gpx: GPX) -> None:
        """The input GPX is left unchanged."""
        original_wpt_count = len(sample_gpx.wpt)
        filter_points(sample_gpx, lambda _: False)
        assert len(sample_gpx.wpt) == original_wpt_count


class TestCrop:
    """Tests for the crop operation."""

    def test_crop(self, sample_gpx: GPX) -> None:
        """Test cropping GPX data."""
        cropped = crop(
            sample_gpx,
            min_lat=52.515,
            max_lat=52.525,
            min_lon=13.400,
            max_lon=13.410,
        )
        # Should keep some points but filter out those outside bounds
        assert len(cropped.wpt) >= 0
        assert len(cropped.trk) >= 0

    def test_crop_excludes_all(self, sample_gpx: GPX) -> None:
        """Test cropping with bounds that exclude all points."""
        cropped = crop(
            sample_gpx,
            min_lat=0.0,
            max_lat=1.0,
            min_lon=0.0,
            max_lon=1.0,
        )
        assert len(cropped.wpt) == 0
        assert len(cropped.rte) == 0
        assert len(cropped.trk) == 0

    def test_crop_partial_bounds(self, sample_gpx: GPX) -> None:
        """Bounds that are None are not enforced."""
        kept = crop(sample_gpx, min_lat=0.0)
        assert len(kept.wpt) == 1

        dropped = crop(sample_gpx, min_lat=53.0)
        assert len(dropped.wpt) == 0

    def test_crop_preserves_decimal_boundary_precision(self) -> None:
        """Cropping does not round a Decimal coordinate through float."""
        point = Waypoint(lat=Latitude("1.0000000000000000001"), lon=Longitude("1"))
        gpx = GPX(wpt=[point])

        assert crop(gpx, max_lat=1.0).wpt == []


class TestCropAtDistance:
    """Tests for cropping routes and tracks at cumulative distances."""

    def test_crop_route_at_recorded_distance(self) -> None:
        """Points at the limit are kept and the input is not mutated."""
        points = make_points([("0", str(index)) for index in range(4)])
        route = Route(name="Route", rtept=points)
        waypoint = Waypoint(lat=Latitude("1"), lon=Longitude("1"))
        gpx = GPX(wpt=[waypoint], rte=[route])

        cropped = crop_at_distance(gpx, max_distance=route.cumulative_distances[2])

        assert cropped.rte[0].rtept == points[:3]
        assert cropped.wpt == [waypoint]
        assert cropped.wpt is not gpx.wpt
        assert gpx.rte[0].rtept == points

    def test_crop_does_not_interpolate_boundary(self) -> None:
        """A cut between points keeps only points before that cut."""
        points = make_points([("0", str(index)) for index in range(4)])
        route = Route(rtept=points)
        cumulative = route.cumulative_distances

        cropped = crop_at_distance(
            GPX(rte=[route]), max_distance=(cumulative[1] + cumulative[2]) / 2
        )

        assert cropped.rte[0].rtept == points[:2]

    def test_crop_track_across_existing_segments(self) -> None:
        """Track distance accumulates across segments but excludes their gaps."""
        points = make_points([("0", str(index)) for index in range(5)])
        track = Track(
            trkseg=[
                TrackSegment(trkpt=points[:3]),
                TrackSegment(trkpt=points[3:]),
            ]
        )
        max_distance = track.cumulative_distances[3]

        cropped = crop_at_distance(GPX(trk=[track]), max_distance=max_distance)

        assert [segment.trkpt for segment in cropped.trk[0].trkseg] == [
            points[:3],
            points[3:4],
        ]
        assert cropped.trk[0].total_distance == pytest.approx(max_distance)

    def test_crop_at_track_total_keeps_complete_track(self) -> None:
        """Roundoff cannot drop the final leg when cropping at the reported total."""
        track = make_roundoff_track()

        cropped = crop_at_distance(GPX(trk=[track]), max_distance=track.total_distance)

        assert [segment.trkpt for segment in cropped.trk[0].trkseg] == [
            segment.trkpt for segment in track.trkseg
        ]
        assert track.total_distance == track.cumulative_distances[-1]

    @pytest.mark.parametrize(
        "max_distance", [-1.0, float("nan"), float("inf"), float("-inf")]
    )
    def test_crop_rejects_invalid_distance(self, max_distance: float) -> None:
        """Negative and non-finite crop distances are rejected."""
        with pytest.raises(ValueError, match="max_distance"):
            crop_at_distance(GPX(), max_distance=max_distance)


class TestMetadataBounds:
    """Tests that operations keep the metadata bounds in sync with the points."""

    @pytest.fixture
    def bounded_gpx(self) -> GPX:
        """A GPX with waypoints at (1, 1) and (60, 60) and matching bounds."""
        return GPX(
            metadata=Metadata(
                bounds=Bounds(
                    minlat=Latitude("1"),
                    minlon=Longitude("1"),
                    maxlat=Latitude("60"),
                    maxlon=Longitude("60"),
                )
            ),
            wpt=[
                Waypoint(lat=Latitude("1"), lon=Longitude("1")),
                Waypoint(lat=Latitude("60"), lon=Longitude("60")),
            ],
        )

    def test_crop_recomputes_bounds(self, bounded_gpx: GPX) -> None:
        cropped = crop(bounded_gpx, max_lat=10.0)
        assert cropped.metadata is not None
        assert cropped.metadata.bounds == Bounds(
            minlat=Latitude("1"),
            minlon=Longitude("1"),
            maxlat=Latitude("1"),
            maxlon=Longitude("1"),
        )

    def test_crop_at_distance_recomputes_bounds(self) -> None:
        """Distance cropping synchronizes existing metadata bounds."""
        points = [
            Waypoint(lat=Latitude("1"), lon=Longitude("1")),
            Waypoint(lat=Latitude("2"), lon=Longitude("2")),
            Waypoint(lat=Latitude("60"), lon=Longitude("60")),
        ]
        route = Route(rtept=points)
        gpx = GPX(
            metadata=Metadata(
                bounds=Bounds(
                    minlat=Latitude("1"),
                    minlon=Longitude("1"),
                    maxlat=Latitude("60"),
                    maxlon=Longitude("60"),
                )
            ),
            rte=[route],
        )

        cropped = crop_at_distance(gpx, max_distance=route.cumulative_distances[1])

        assert cropped.metadata is not None
        assert cropped.metadata.bounds == Bounds(
            minlat=Latitude("1"),
            minlon=Longitude("1"),
            maxlat=Latitude("2"),
            maxlon=Longitude("2"),
        )

    def test_crop_removes_bounds_without_points(self, bounded_gpx: GPX) -> None:
        cropped = crop(bounded_gpx, max_lat=0.0)
        assert cropped.metadata is not None
        assert cropped.metadata.bounds is None

    def test_reduce_precision_recomputes_bounds(self, bounded_gpx: GPX) -> None:
        bounded_gpx.wpt[1] = Waypoint(lat=Latitude("60.123456"), lon=Longitude("60"))
        reduced = reduce_precision(bounded_gpx, coordinate_precision=2)
        assert reduced.metadata is not None
        assert reduced.metadata.bounds is not None
        assert reduced.metadata.bounds.maxlat == Decimal("60.12")

    def test_bounds_not_added_when_absent(self) -> None:
        gpx = GPX(
            metadata=Metadata(name="No bounds"),
            wpt=[Waypoint(lat=Latitude("1"), lon=Longitude("1"))],
        )
        cropped = crop(gpx, max_lat=10.0)
        assert cropped.metadata is not None
        assert cropped.metadata.bounds is None


class TestTrim:
    """Tests for the trim operation."""

    def test_trim(self, sample_gpx: GPX) -> None:
        """Test trimming GPX data to a time range."""
        start = dt.datetime(2024, 1, 15, 10, 0, 30, tzinfo=dt.UTC)
        end = dt.datetime(2024, 1, 15, 10, 1, 30, tzinfo=dt.UTC)
        trimmed = trim(sample_gpx, start=start, end=end)
        # Should keep only points within time range
        assert len(trimmed.trk) > 0
        for track in trimmed.trk:
            for seg in track.trkseg:
                for pt in seg.trkpt:
                    if pt.time:
                        assert pt.time >= start
                        assert pt.time <= end

    def test_trim_keeps_points_without_timestamps(self, sample_gpx: GPX) -> None:
        """Points without timestamps are kept (route points have no time)."""
        start = dt.datetime(2030, 1, 1, tzinfo=dt.UTC)
        trimmed = trim(sample_gpx, start=start)
        assert len(trimmed.rte) == 1


class TestReverse:
    """Tests for the reverse operation."""

    def test_reverse_routes(self, sample_gpx: GPX) -> None:
        """Test reversing routes."""
        original_first_lat = float(sample_gpx.rte[0].rtept[0].lat)
        original_last_lat = float(sample_gpx.rte[0].rtept[-1].lat)

        reversed_gpx = reverse(sample_gpx, routes=True, tracks=False)

        new_first_lat = float(reversed_gpx.rte[0].rtept[0].lat)
        new_last_lat = float(reversed_gpx.rte[0].rtept[-1].lat)

        assert new_first_lat == pytest.approx(original_last_lat, rel=1e-3)
        assert new_last_lat == pytest.approx(original_first_lat, rel=1e-3)

    def test_reverse_tracks(self, sample_gpx: GPX) -> None:
        """Test reversing tracks."""
        original_first_lat = float(sample_gpx.trk[0].trkseg[0].trkpt[0].lat)
        original_last_lat = float(sample_gpx.trk[0].trkseg[0].trkpt[-1].lat)

        reversed_gpx = reverse(sample_gpx, routes=False, tracks=True)

        new_first_lat = float(reversed_gpx.trk[0].trkseg[0].trkpt[0].lat)
        new_last_lat = float(reversed_gpx.trk[0].trkseg[0].trkpt[-1].lat)

        assert new_first_lat == pytest.approx(original_last_lat, rel=1e-3)
        assert new_last_lat == pytest.approx(original_first_lat, rel=1e-3)

    @pytest.mark.parametrize(("routes", "tracks"), [(False, True), (True, False)])
    def test_reverse_does_not_share_lists_with_input(
        self, sample_gpx: GPX, *, routes: bool, tracks: bool
    ) -> None:
        """Mutating the result's route/track lists leaves the input unchanged."""
        reversed_gpx = reverse(sample_gpx, routes=routes, tracks=tracks)
        assert reversed_gpx.rte is not sample_gpx.rte
        assert reversed_gpx.trk is not sample_gpx.trk

        original_rte_count = len(sample_gpx.rte)
        reversed_gpx.rte.append(Route())
        assert len(sample_gpx.rte) == original_rte_count

    def test_reverse_defaults_to_both(self, sample_gpx: GPX) -> None:
        """By default, both routes and tracks are reversed."""
        reversed_gpx = reverse(sample_gpx)
        assert float(reversed_gpx.rte[0].rtept[0].lat) == pytest.approx(
            float(sample_gpx.rte[0].rtept[-1].lat), rel=1e-3
        )
        assert float(reversed_gpx.trk[0].trkseg[0].trkpt[0].lat) == pytest.approx(
            float(sample_gpx.trk[0].trkseg[0].trkpt[-1].lat), rel=1e-3
        )


class TestRotate:
    """Tests for rotating route and track point lists."""

    def test_rotate_routes_and_each_track_segment(self) -> None:
        """Routes and segments rotate independently without changing waypoints."""
        route_points = make_points([("0", str(index)) for index in range(4)])
        first_segment = make_points([("1", str(index)) for index in range(3)])
        second_segment = make_points([("2", str(index)) for index in range(2)])
        waypoint = Waypoint(lat=Latitude("3"), lon=Longitude("3"))
        gpx = GPX(
            wpt=[waypoint],
            rte=[Route(rtept=route_points)],
            trk=[
                Track(
                    trkseg=[
                        TrackSegment(trkpt=first_segment),
                        TrackSegment(trkpt=second_segment),
                    ]
                )
            ],
        )

        rotated = rotate(gpx, 1)

        assert rotated.rte[0].rtept == route_points[1:] + route_points[:1]
        assert [segment.trkpt for segment in rotated.trk[0].trkseg] == [
            first_segment[1:] + first_segment[:1],
            second_segment[1:] + second_segment[:1],
        ]
        assert rotated.wpt == [waypoint]
        assert gpx.rte[0].rtept == route_points
        assert gpx.trk[0].trkseg[0].trkpt == first_segment

    @pytest.mark.parametrize(
        ("offset", "expected_start"),
        [(0, 0), (1, 1), (-1, 4), (7, 2), (-7, 3)],
    )
    def test_rotate_wraps_positive_and_negative_offsets(
        self, offset: int, expected_start: int
    ) -> None:
        """Offsets are normalized modulo the number of points."""
        points = make_points([("0", str(index)) for index in range(5)])
        gpx = GPX(rte=[Route(rtept=points)])

        rotated = rotate(gpx, offset)

        assert rotated.rte[0].rtept == points[expected_start:] + points[:expected_start]

    def test_rotate_can_select_routes_or_tracks(self, sample_gpx: GPX) -> None:
        """Unselected containers retain their original point order."""
        routes_only = rotate(sample_gpx, 1, routes=True, tracks=False)
        tracks_only = rotate(sample_gpx, 1, routes=False, tracks=True)

        assert (
            routes_only.rte[0].rtept
            == sample_gpx.rte[0].rtept[1:] + sample_gpx.rte[0].rtept[:1]
        )
        assert routes_only.trk[0].trkseg[0].trkpt == sample_gpx.trk[0].trkseg[0].trkpt
        assert tracks_only.rte[0].rtept == sample_gpx.rte[0].rtept
        assert (
            tracks_only.trk[0].trkseg[0].trkpt
            == sample_gpx.trk[0].trkseg[0].trkpt[1:]
            + sample_gpx.trk[0].trkseg[0].trkpt[:1]
        )
        assert routes_only.rte is not sample_gpx.rte
        assert routes_only.trk is not sample_gpx.trk

    def test_rotate_handles_empty_and_single_point_lists(self) -> None:
        """Empty and single-point lists are valid and remain unchanged."""
        point = Waypoint(lat=Latitude("1"), lon=Longitude("2"))
        gpx = GPX(
            rte=[Route(), Route(rtept=[point])],
            trk=[Track(trkseg=[TrackSegment(), TrackSegment(trkpt=[point])])],
        )

        rotated = rotate(gpx, -100)

        assert rotated.rte[0].rtept == []
        assert rotated.rte[1].rtept == [point]
        assert [segment.trkpt for segment in rotated.trk[0].trkseg] == [[], [point]]


class TestStripMetadata:
    """Tests for the strip_metadata operation."""

    def test_strip_all_metadata(self, sample_gpx: GPX) -> None:
        """With no field flags, the entire metadata element is removed."""
        stripped = strip_metadata(sample_gpx)
        assert stripped.metadata is None

    def test_strip_selected_fields(self, sample_gpx: GPX) -> None:
        """Only the selected fields are removed from the metadata."""
        stripped = strip_metadata(sample_gpx, name=True)
        assert stripped.metadata is not None
        assert stripped.metadata.name is None
        assert stripped.metadata.desc == "Test description"

    def test_strip_author_copyright_time_keywords_links(self) -> None:
        """All field flags strip their corresponding metadata field."""
        gpx = GPX(
            metadata=Metadata(
                name="Name",
                desc="Description",
                author=Person(name="Author"),
                time=dt.datetime(2024, 1, 15, tzinfo=dt.UTC),
                keywords="some, keywords",
            )
        )
        stripped = strip_metadata(
            gpx, author=True, time=True, keywords=True, links=True
        )
        assert stripped.metadata is not None
        assert stripped.metadata.author is None
        assert stripped.metadata.time is None
        assert stripped.metadata.keywords is None
        assert stripped.metadata.link == []
        assert stripped.metadata.name == "Name"
        assert stripped.metadata.desc == "Description"

    def test_strip_fields_without_metadata(self) -> None:
        """Stripping fields from a GPX without metadata is a no-op."""
        gpx = GPX()
        stripped = strip_metadata(gpx, name=True)
        assert stripped.metadata is None
        assert stripped is not gpx

    def test_strip_all_metadata_preserves_nsmap(self, sample_gpx: GPX) -> None:
        """Stripping all metadata preserves the namespace mappings."""
        sample_gpx.nsmap = {
            "": "http://www.topografix.com/GPX/1/1",
            "gpxtpx": GARMIN_TPX_NS,
        }
        stripped = strip_metadata(sample_gpx)
        assert stripped.nsmap == sample_gpx.nsmap


class TestReducePrecision:
    """Tests for the reduce_precision operation."""

    def test_reduce_precision(self, sample_gpx: GPX) -> None:
        """Test reducing coordinate and elevation precision."""
        reduced = reduce_precision(
            sample_gpx, coordinate_precision=2, elevation_precision=0
        )

        # Check waypoint precision
        for wpt in reduced.wpt:
            lat_str = str(wpt.lat)
            if "." in lat_str:
                assert len(lat_str.split(".")[1]) <= 2
            if wpt.ele:
                ele_str = str(wpt.ele)
                if "." in ele_str:
                    assert len(ele_str.split(".")[1]) <= 1

    def test_reduce_precision_no_elevation(self) -> None:
        """Test reducing precision when there is no elevation."""
        gpx = GPX(
            wpt=[Waypoint(lat=Latitude("52.5200123"), lon=Longitude("13.4050456"))]
        )
        reduced = reduce_precision(gpx, coordinate_precision=3)
        lat_str = str(reduced.wpt[0].lat)
        assert lat_str == "52.52"

    def test_reduce_precision_rounds_halfway_values_in_decimal(self) -> None:
        """Values exactly halfway are rounded as decimals, not as binary floats."""
        gpx = GPX(
            wpt=[
                Waypoint(
                    lat=Latitude("2.675"),
                    lon=Longitude("2.675"),
                    ele=Decimal("2.675"),
                )
            ]
        )

        reduced = reduce_precision(gpx, coordinate_precision=2, elevation_precision=2)
        waypoint = reduced.wpt[0]
        # 2.675 is exactly halfway between 2.67 and 2.68. Rounding the binary
        # float closest to it gives 2.67, because that float is actually
        # 2.67499999999999982...; rounding the decimal value gives 2.68.
        assert str(waypoint.lat) == "2.68"
        assert str(waypoint.lon) == "2.68"
        assert waypoint.ele == Decimal("2.68")

    def test_reduce_precision_keeps_more_places_than_the_value_has(self) -> None:
        """Requesting more decimal places than the value has is not an error."""
        gpx = GPX(
            wpt=[Waypoint(lat=Latitude("52.5200123"), lon=Longitude("13.4050456"))]
        )

        reduced = reduce_precision(gpx, coordinate_precision=40)
        assert str(reduced.wpt[0].lat) == "52.5200123"
        assert str(reduced.wpt[0].lon) == "13.4050456"


class TestNsmapPreservation:
    """Tests that the edit operations preserve namespace mappings."""

    def test_operations_preserve_nsmap(self, sample_gpx: GPX) -> None:
        """All edit operations must propagate gpx.nsmap so prefixes survive a round-trip.

        Regression test: previously crop / trim / reverse / reduce_precision /
        strip_metadata silently dropped nsmap, which meant `gpx edit` on a
        file with custom prefixes (e.g. gpxtpx) emitted auto-generated
        ns0/ns1 prefixes instead.
        """
        sample_gpx.nsmap = {
            "": "http://www.topografix.com/GPX/1/1",
            "gpxtpx": GARMIN_TPX_NS,
        }

        cropped = crop(sample_gpx, min_lat=0.0, max_lat=90.0, min_lon=0.0, max_lon=90.0)
        assert cropped.nsmap == sample_gpx.nsmap

        trimmed = trim(sample_gpx)
        assert trimmed.nsmap == sample_gpx.nsmap

        reversed_gpx = reverse(sample_gpx)
        assert reversed_gpx.nsmap == sample_gpx.nsmap

        reduced = reduce_precision(
            sample_gpx, coordinate_precision=3, elevation_precision=1
        )
        assert reduced.nsmap == sample_gpx.nsmap

        split_gpx = split(sample_gpx, time_gap=dt.timedelta(minutes=10))
        assert split_gpx.nsmap == sample_gpx.nsmap

        simplified = simplify(sample_gpx, tolerance=10.0)
        assert simplified.nsmap == sample_gpx.nsmap

        smoothed = smooth(sample_gpx, window=3)
        assert smoothed.nsmap == sample_gpx.nsmap

        shifted = shift_time(sample_gpx, dt.timedelta(hours=1))
        assert shifted.nsmap == sample_gpx.nsmap

        stripped = strip_extensions(sample_gpx)
        assert stripped.nsmap == sample_gpx.nsmap


class TestOperationsWithExtensions:
    """Test that the edit operations preserve extensions."""

    def test_crop_preserves_waypoint_extensions(self, gpx_with_extensions: GPX) -> None:
        """Test that crop preserves extensions on remaining waypoints."""
        cropped = crop(
            gpx_with_extensions,
            min_lat=52.0,
            max_lat=53.0,
            min_lon=13.0,
            max_lon=14.0,
        )

        # Waypoint should be preserved with extensions
        assert len(cropped.wpt) == 1
        assert cropped.wpt[0].extensions is not None
        assert cropped.wpt[0].extensions.get_text("rating", namespace=CUSTOM_NS) == "5"

    def test_crop_preserves_track_extensions(self, gpx_with_extensions: GPX) -> None:
        """Test that crop preserves track and track point extensions."""
        cropped = crop(
            gpx_with_extensions,
            min_lat=52.0,
            max_lat=53.0,
            min_lon=13.0,
            max_lon=14.0,
        )

        # Track extensions preserved
        assert cropped.trk[0].extensions is not None
        assert (
            cropped.trk[0].extensions.get_text("activity", namespace=CUSTOM_NS)
            == "running"
        )

        # Track point extensions preserved
        assert cropped.trk[0].trkseg[0].trkpt[0].extensions is not None
        assert (
            cropped.trk[0]
            .trkseg[0]
            .trkpt[0]
            .extensions.get_text("hr", namespace=GARMIN_TPX_NS)
            == "140"
        )

    def test_crop_preserves_route_extensions(self, gpx_with_extensions: GPX) -> None:
        """Test that crop preserves route and route point extensions."""
        cropped = crop(
            gpx_with_extensions,
            min_lat=52.0,
            max_lat=53.0,
            min_lon=13.0,
            max_lon=14.0,
        )

        # Route extensions preserved
        assert cropped.rte[0].extensions is not None
        assert (
            cropped.rte[0].extensions.get_text("type", namespace=CUSTOM_NS) == "scenic"
        )

        # Route point extensions preserved
        assert cropped.rte[0].rtept[0].extensions is not None

    def test_trim_preserves_extensions(self, gpx_with_extensions: GPX) -> None:
        """Test that trim preserves extensions on remaining elements."""
        start = dt.datetime(2024, 1, 15, 10, 0, 30, tzinfo=dt.UTC)
        end = dt.datetime(2024, 1, 15, 10, 1, 30, tzinfo=dt.UTC)
        trimmed = trim(gpx_with_extensions, start=start, end=end)

        # Track extensions preserved
        if trimmed.trk:
            assert trimmed.trk[0].extensions is not None
            assert (
                trimmed.trk[0].extensions.get_text("activity", namespace=CUSTOM_NS)
                == "running"
            )

    def test_reverse_preserves_all_extensions(self, gpx_with_extensions: GPX) -> None:
        """Test that reverse preserves all extensions."""
        reversed_gpx = reverse(gpx_with_extensions)

        # Route extensions preserved
        assert reversed_gpx.rte[0].extensions is not None
        assert (
            reversed_gpx.rte[0].extensions.get_text("type", namespace=CUSTOM_NS)
            == "scenic"
        )

        # Track extensions preserved
        assert reversed_gpx.trk[0].extensions is not None
        assert (
            reversed_gpx.trk[0].extensions.get_text("activity", namespace=CUSTOM_NS)
            == "running"
        )

        # Track segment extensions preserved
        assert reversed_gpx.trk[0].trkseg[0].extensions is not None

        # Track point extensions preserved (order reversed)
        # First point after reverse was the last point (hr=150)
        first_point_ext = reversed_gpx.trk[0].trkseg[0].trkpt[0].extensions
        assert first_point_ext is not None
        assert first_point_ext.get_text("hr", namespace=GARMIN_TPX_NS) == "150"

    def test_reduce_precision_preserves_all_extensions(
        self, gpx_with_extensions: GPX
    ) -> None:
        """Test that precision reduction preserves all extensions."""
        reduced = reduce_precision(
            gpx_with_extensions, coordinate_precision=4, elevation_precision=1
        )

        # Waypoint extensions preserved
        assert reduced.wpt[0].extensions is not None
        assert reduced.wpt[0].extensions.get_text("rating", namespace=CUSTOM_NS) == "5"

        # Route extensions preserved
        assert reduced.rte[0].extensions is not None
        assert reduced.rte[0].rtept[0].extensions is not None

        # Track extensions preserved
        assert reduced.trk[0].extensions is not None
        assert reduced.trk[0].trkseg[0].extensions is not None
        assert reduced.trk[0].trkseg[0].trkpt[0].extensions is not None


class TestMerge:
    """Tests for the merge operation."""

    def test_merge(self, sample_gpx: GPX) -> None:
        """Merging concatenates waypoints, routes and tracks."""
        merged = merge([sample_gpx, sample_gpx])
        assert len(merged.wpt) == 2
        assert len(merged.rte) == 2
        assert len(merged.trk) == 2

    def test_merge_empty(self) -> None:
        """Merging no GPX instances yields an empty GPX."""
        merged = merge([])
        assert merged.wpt == []
        assert merged.rte == []
        assert merged.trk == []

    def test_merge_with_creator(self, sample_gpx: GPX) -> None:
        """The creator can be set on the merged GPX."""
        merged = merge([sample_gpx], creator="MergeApp")
        assert merged.creator == "MergeApp"

    def test_merge_accepts_iterables(self, sample_gpx: GPX) -> None:
        """Any iterable of GPX instances can be merged."""
        merged = merge(gpx for gpx in (sample_gpx, sample_gpx, sample_gpx))
        assert len(merged.trk) == 3


class TestSplit:
    """Tests for the split operation."""

    def test_split_requires_threshold(self, sample_gpx: GPX) -> None:
        """At least one of time_gap or distance_gap must be given."""
        with pytest.raises(ValueError, match="time_gap or distance_gap"):
            split(sample_gpx)

    def test_split_time_gap(self) -> None:
        """Segments are split where the time gap exceeds the threshold."""
        start = dt.datetime(2024, 1, 15, 10, 0, 0, tzinfo=dt.UTC)
        # 30-minute gap between the second and third point
        offsets_minutes = (0, 1, 31, 32)
        points = [
            Waypoint(
                lat=Latitude("52.000"),
                lon=Longitude("4.000"),
                time=start + dt.timedelta(minutes=offset),
            )
            for offset in offsets_minutes
        ]
        gpx = make_track_gpx(points)

        split_gpx = split(gpx, time_gap=dt.timedelta(minutes=10))
        assert [len(seg.trkpt) for seg in split_gpx.trk[0].trkseg] == [2, 2]

    def test_split_distance_gap(self) -> None:
        """Segments are split where the distance gap exceeds the threshold."""
        # ~111 m between consecutive points, then a ~1.1 km jump
        coords = [("52.000", "4.000"), ("52.001", "4.000"), ("52.011", "4.000")]
        gpx = make_track_gpx(make_points(coords))

        split_gpx = split(gpx, distance_gap=500.0)
        assert [len(seg.trkpt) for seg in split_gpx.trk[0].trkseg] == [2, 1]

    def test_split_no_gap_unchanged(self, sample_gpx: GPX) -> None:
        """Without gaps exceeding the thresholds, segments are unchanged."""
        split_gpx = split(sample_gpx, time_gap=dt.timedelta(minutes=10))
        assert len(split_gpx.trk[0].trkseg) == 1
        assert len(split_gpx.trk[0].trkseg[0].trkpt) == 3

    def test_split_points_without_time_never_split(self) -> None:
        """Points without timestamps never trigger a time-based split."""
        gpx = make_track_gpx(make_points([("52.000", "4.000")] * 3, minutes_apart=None))
        split_gpx = split(gpx, time_gap=dt.timedelta(seconds=1))
        assert len(split_gpx.trk[0].trkseg) == 1

    def test_split_preserves_segment_extensions(self, gpx_with_extensions: GPX) -> None:
        """Each resulting segment keeps the original segment's extensions."""
        # Points are 1 minute apart; split at 30 seconds → 3 segments
        split_gpx = split(gpx_with_extensions, time_gap=dt.timedelta(seconds=30))
        segments = split_gpx.trk[0].trkseg
        assert len(segments) == 3
        for segment in segments:
            assert segment.extensions is not None
            assert segment.extensions.get_text("lap", namespace=CUSTOM_NS) == "1"

    def test_split_routes_and_waypoints_unchanged(self, sample_gpx: GPX) -> None:
        """Waypoints and routes are not split."""
        split_gpx = split(sample_gpx, distance_gap=0.001)
        assert len(split_gpx.wpt) == len(sample_gpx.wpt)
        assert len(split_gpx.rte) == len(sample_gpx.rte)
        assert len(split_gpx.rte[0].rtept) == len(sample_gpx.rte[0].rtept)

    def test_split_does_not_mutate_input(self, sample_gpx: GPX) -> None:
        """The input GPX is left unchanged."""
        split(sample_gpx, distance_gap=0.001)
        assert len(sample_gpx.trk[0].trkseg) == 1


class TestSplitAtDistances:
    """Tests for plan-based splitting at cumulative distances."""

    def test_split_route_preserves_legs_and_metadata(self) -> None:
        """The boundary point preserves distance and duration with full timestamps."""
        points = make_points([("0", str(index)) for index in range(4)])
        route = Route(name="Route", rtept=points)
        gpx = GPX(rte=[route])

        split_gpx = split_at_distances(gpx, distances=[route.cumulative_distances[1]])

        assert [part.rtept for part in split_gpx.rte] == [
            points[:2],
            points[1:],
        ]
        assert [part.name for part in split_gpx.rte] == ["Route", "Route"]
        assert sum(part.total_distance for part in split_gpx.rte) == pytest.approx(
            route.total_distance
        )
        assert (
            sum((part.total_duration for part in split_gpx.rte), dt.timedelta())
            == route.total_duration
        )
        assert gpx.rte[0].rtept == points

    def test_split_track_preserves_existing_segments_and_legs(self) -> None:
        """Existing segment gaps remain and newly split legs are retained."""
        points = make_points([("0", str(index)) for index in range(5)])
        track = Track(
            trkseg=[
                TrackSegment(trkpt=points[:3]),
                TrackSegment(trkpt=points[3:]),
            ]
        )

        split_gpx = split_at_distances(
            GPX(trk=[track]), distances=[track.cumulative_distances[1]]
        )

        assert [segment.trkpt for segment in split_gpx.trk[0].trkseg] == [
            points[:2],
            points[1:3],
            points[3:],
        ]
        assert split_gpx.trk[0].total_distance == pytest.approx(track.total_distance)
        assert split_gpx.trk[0].total_duration == track.total_duration

    def test_split_at_track_total_adds_no_segment(self) -> None:
        """Roundoff cannot create a trailing segment at the reported total."""
        track = make_roundoff_track()

        split_gpx = split_at_distances(
            GPX(trk=[track]), distances=[track.total_distance]
        )

        assert [segment.trkpt for segment in split_gpx.trk[0].trkseg] == [
            segment.trkpt for segment in track.trkseg
        ]

    @pytest.mark.parametrize(
        ("missing_index", "original_duration", "split_duration"),
        [
            (1, dt.timedelta(minutes=2), dt.timedelta()),
            (0, dt.timedelta(), dt.timedelta(minutes=1)),
        ],
        ids=["untimed-cut", "untimed-outer-endpoint"],
    )
    def test_split_route_duration_with_missing_timestamps(
        self,
        missing_index: int,
        original_duration: dt.timedelta,
        split_duration: dt.timedelta,
    ) -> None:
        """Aggregate route duration follows endpoint semantics without timestamps."""
        points = make_points([("0", "0"), ("0", "1"), ("0", "2")])
        points[missing_index].time = None
        route = Route(rtept=points)

        split_gpx = split_at_distances(
            GPX(rte=[route]), distances=[route.cumulative_distances[1]]
        )

        assert route.total_duration == original_duration
        assert (
            sum((part.total_duration for part in split_gpx.rte), dt.timedelta())
            == split_duration
        )

    @pytest.mark.parametrize(
        ("missing_index", "original_duration", "split_duration"),
        [
            (1, dt.timedelta(minutes=2), dt.timedelta()),
            (0, dt.timedelta(), dt.timedelta(minutes=1)),
        ],
        ids=["untimed-cut", "untimed-outer-endpoint"],
    )
    def test_split_track_duration_with_missing_timestamps(
        self,
        missing_index: int,
        original_duration: dt.timedelta,
        split_duration: dt.timedelta,
    ) -> None:
        """Aggregate track duration follows endpoint semantics without timestamps."""
        points = make_points([("0", "0"), ("0", "1"), ("0", "2")])
        points[missing_index].time = None
        track = Track(trkseg=[TrackSegment(trkpt=points)])

        split_gpx = split_at_distances(
            GPX(trk=[track]), distances=[track.cumulative_distances[1]]
        )

        assert track.total_duration == original_duration
        assert split_gpx.trk[0].total_duration == split_duration

    def test_split_by_percentages(self) -> None:
        """Percentages are converted independently using each route's total."""
        points = make_points([("0", str(index)) for index in range(4)])
        route = Route(rtept=points)

        split_gpx = split_at_distances(GPX(rte=[route]), percentages=[50])

        assert [len(part.rtept) for part in split_gpx.rte] == [2, 3]
        assert sum(part.total_distance for part in split_gpx.rte) == pytest.approx(
            route.total_distance
        )

    def test_split_percentages_are_independent_per_track(self) -> None:
        """One track's computed cuts do not affect subsequent tracks."""
        first_points = make_points([("0", str(index)) for index in range(4)])
        second_points = make_points([("0", str(index)) for index in range(2)])
        gpx = GPX(
            trk=[
                Track(trkseg=[TrackSegment(trkpt=first_points)]),
                Track(trkseg=[TrackSegment(trkpt=second_points)]),
            ]
        )

        split_gpx = split_at_distances(gpx, percentages=[50])

        assert [
            [len(segment.trkpt) for segment in track.trkseg] for track in split_gpx.trk
        ] == [[2, 3], [1, 2]]

    def test_cut_at_existing_segment_boundary_adds_no_segment(self) -> None:
        """An existing discontinuity already provides the requested boundary."""
        points = make_points([("0", str(index)) for index in range(5)])
        track = Track(
            trkseg=[
                TrackSegment(trkpt=points[:3]),
                TrackSegment(trkpt=points[3:]),
            ]
        )

        split_gpx = split_at_distances(
            GPX(trk=[track]), distances=[track.cumulative_distances[2]]
        )

        assert [len(segment.trkpt) for segment in split_gpx.trk[0].trkseg] == [3, 2]
        assert split_gpx.trk[0].total_distance == pytest.approx(track.total_distance)

    def test_cuts_at_or_beyond_total_are_ignored(self) -> None:
        """A cut that would create an empty trailing part is ignored."""
        points = make_points([("0", str(index)) for index in range(3)])
        route = Route(rtept=points)

        split_gpx = split_at_distances(
            GPX(rte=[route]),
            distances=[route.total_distance, route.total_distance + 1],
        )

        assert len(split_gpx.rte) == 1
        assert split_gpx.rte[0].rtept == points

    def test_cuts_between_same_points_collapse_to_one_boundary(self) -> None:
        """Multiple cuts in one recorded interval do not create empty parts."""
        points = make_points([("0", str(index)) for index in range(3)])
        route = Route(rtept=points)
        leg_distance = route.cumulative_distances[1]

        split_gpx = split_at_distances(
            GPX(rte=[route]),
            distances=[leg_distance * fraction for fraction in (0.25, 0.5, 0.75)],
        )

        assert [len(part.rtept) for part in split_gpx.rte] == [1, 3]
        assert sum(part.total_distance for part in split_gpx.rte) == pytest.approx(
            route.total_distance
        )

    def test_empty_routes_and_segments_are_preserved(self) -> None:
        """Splitting does not drop existing empty containers."""
        gpx = GPX(rte=[Route()], trk=[Track(trkseg=[TrackSegment()])])

        split_gpx = split_at_distances(gpx, distances=[1])

        assert len(split_gpx.rte) == 1
        assert split_gpx.rte[0].rtept == []
        assert len(split_gpx.trk[0].trkseg) == 1
        assert split_gpx.trk[0].trkseg[0].trkpt == []

    def test_split_requires_exactly_one_cut_sequence(self, sample_gpx: GPX) -> None:
        """Distances and percentages are mutually exclusive and required."""
        with pytest.raises(ValueError, match="Exactly one"):
            split_at_distances(sample_gpx)
        with pytest.raises(ValueError, match="Exactly one"):
            split_at_distances(sample_gpx, distances=[1], percentages=[50])

    @pytest.mark.parametrize(
        "distances",
        [
            [],
            [0.0],
            [-1.0],
            [float("nan")],
            [float("inf")],
            [2.0, 1.0],
            [1.0, 1.0],
        ],
    )
    def test_split_rejects_invalid_distances(
        self, sample_gpx: GPX, distances: list[float]
    ) -> None:
        """Distance cuts must be finite, positive and strictly increasing."""
        with pytest.raises(ValueError, match="distances"):
            split_at_distances(sample_gpx, distances=distances)

    @pytest.mark.parametrize(
        "percentages",
        [
            [],
            [0.0],
            [100.0],
            [-1.0],
            [float("nan")],
            [float("inf")],
            [60.0, 50.0],
            [50.0, 50.0],
        ],
    )
    def test_split_rejects_invalid_percentages(
        self, sample_gpx: GPX, percentages: list[float]
    ) -> None:
        """Percentage cuts must be finite, ordered and between 0 and 100."""
        with pytest.raises(ValueError, match="percentages"):
            split_at_distances(sample_gpx, percentages=percentages)

    def test_split_preserves_extensions(self, gpx_with_extensions: GPX) -> None:
        """New routes and segments retain their source extensions."""
        track = gpx_with_extensions.trk[0]

        split_gpx = split_at_distances(
            gpx_with_extensions, distances=[track.cumulative_distances[1]]
        )

        assert len(split_gpx.rte) == 2
        assert all(route.extensions is not None for route in split_gpx.rte)
        assert len(split_gpx.trk[0].trkseg) == 2
        for segment in split_gpx.trk[0].trkseg:
            assert segment.extensions is not None
            assert segment.extensions.get_text("lap", namespace=CUSTOM_NS) == "1"


class TestSimplify:
    """Tests for the simplify operation."""

    @pytest.mark.parametrize(
        "tolerance", [0, -1.0, float("nan"), float("inf"), float("-inf")]
    )
    def test_simplify_invalid_tolerance(
        self, sample_gpx: GPX, tolerance: float
    ) -> None:
        """Non-positive and non-finite tolerances raise a ValueError."""
        with pytest.raises(ValueError, match="tolerance"):
            simplify(sample_gpx, tolerance)

    def test_simplify_drops_collinear_points(self) -> None:
        """Points on a straight line are reduced to the endpoints."""
        coords = [("52.000", "4.000"), ("52.001", "4.000"), ("52.002", "4.000")]
        gpx = make_track_gpx(make_points(coords))

        simplified = simplify(gpx, tolerance=5.0)
        points = simplified.trk[0].trkseg[0].trkpt
        assert len(points) == 2
        assert str(points[0].lat) == "52.000"
        assert str(points[-1].lat) == "52.002"

    @pytest.mark.parametrize(
        "longitudes",
        [
            ("179.9", "180", "-179.9"),
            ("179.9", "-180", "-179.9"),
            ("-179.9", "180", "179.9"),
            ("-179.9", "-180", "179.9"),
        ],
    )
    def test_simplify_drops_collinear_points_across_antimeridian(
        self, longitudes: tuple[str, str, str]
    ) -> None:
        """A straight dateline crossing is simplified in both directions."""
        points = make_points([("0", lon) for lon in longitudes])
        gpx = make_track_gpx(points)
        simplified = simplify(gpx, tolerance=5.0)
        assert simplified.trk[0].trkseg[0].trkpt == [points[0], points[-1]]
        assert gpx.trk[0].trkseg[0].trkpt == points

    @pytest.mark.parametrize("middle_longitude", ["180", "-180"])
    def test_simplify_preserves_deviation_across_antimeridian(
        self, middle_longitude: str
    ) -> None:
        """A dateline crossing still retains a bend above the tolerance."""
        points = make_points(
            [("0", "179.9"), ("0.001", middle_longitude), ("0", "-179.9")]
        )
        gpx = GPX(rte=[Route(rtept=points)])
        simplified = simplify(gpx, tolerance=10.0)
        assert simplified.rte[0].rtept == points

    def test_simplify_keeps_significant_points(self) -> None:
        """Points deviating more than the tolerance are kept."""
        # Middle point deviates ~68 m east of the line
        coords = [("52.000", "4.000"), ("52.001", "4.001"), ("52.002", "4.000")]
        gpx = make_track_gpx(make_points(coords))

        simplified = simplify(gpx, tolerance=10.0)
        assert len(simplified.trk[0].trkseg[0].trkpt) == 3

    def test_simplify_routes(self) -> None:
        """Route points are simplified as well."""
        gpx = GPX(
            rte=[
                Route(
                    rtept=make_points(
                        [("52.000", "4.000"), ("52.001", "4.000"), ("52.002", "4.000")],
                        minutes_apart=None,
                    )
                )
            ]
        )
        simplified = simplify(gpx, tolerance=5.0)
        assert len(simplified.rte[0].rtept) == 2

    def test_simplify_waypoints_unchanged(self, sample_gpx: GPX) -> None:
        """Waypoints are left unchanged."""
        simplified = simplify(sample_gpx, tolerance=1000.0)
        assert len(simplified.wpt) == len(sample_gpx.wpt)

    def test_simplify_short_lists_unchanged(self) -> None:
        """Lists of fewer than three points are left unchanged."""
        coords = [("52.000", "4.000"), ("52.001", "4.000")]
        gpx = make_track_gpx(make_points(coords))
        simplified = simplify(gpx, tolerance=1000.0)
        assert len(simplified.trk[0].trkseg[0].trkpt) == 2

    def test_simplify_preserves_extensions_of_kept_points(
        self, gpx_with_extensions: GPX
    ) -> None:
        """Extensions of the points that are kept are preserved."""
        simplified = simplify(gpx_with_extensions, tolerance=1000.0)
        first_point = simplified.trk[0].trkseg[0].trkpt[0]
        assert first_point.extensions is not None
        assert first_point.extensions.get_text("hr", namespace=GARMIN_TPX_NS) == "140"


class TestFillMissingElevations:
    """Tests for filling elevations within a continuous path."""

    def test_fill_direction_and_precedence(self) -> None:
        points = make_points([("52", "4")] * 5)
        low, high = Decimal(0), Decimal("2.5")
        points[1].ele, points[3].ele = low, high
        gpx = GPX(rte=[Route(rtept=points)])

        backward = fill_missing_elevations(gpx, strategy="backward")
        both = fill_missing_elevations(gpx, strategy="both")

        assert [p.ele for p in backward.rte[0]] == [low, low, high, high, None]
        assert [p.ele for p in both.rte[0]] == [low, low, low, high, high]
        assert [p.ele for p in points] == [None, low, None, high, None]

    def test_invalid_strategy(self) -> None:
        with pytest.raises(ValueError, match="strategy"):
            fill_missing_elevations(GPX(), strategy="unknown")  # type: ignore[arg-type, ty:invalid-argument-type]

    def test_fill_gaps_without_changing_measurements(self) -> None:
        points = make_points([("52", "4")] * 6)
        points[1].ele = Decimal(0)
        points[4].ele = Decimal("-3.125")
        gpx = GPX(rte=[Route(rtept=points)])

        filled = fill_missing_elevations(gpx)

        assert [p.ele for p in filled.rte[0]] == [
            None,
            Decimal(0),
            Decimal(0),
            Decimal(0),
            Decimal("-3.125"),
            Decimal("-3.125"),
        ]
        assert gpx.rte[0].rtept[2].ele is None

    def test_reset_between_paths_and_skip_waypoints(self) -> None:
        known, missing = make_points([("52", "4"), ("53", "5")])
        known.ele = Decimal(12)
        gpx = GPX(
            wpt=[known, missing],
            rte=[Route(rtept=[known]), Route(rtept=[missing, known])],
            trk=[
                Track(
                    trkseg=[
                        TrackSegment(trkpt=[missing, known, missing]),
                        TrackSegment(trkpt=[missing, known]),
                    ]
                ),
                Track(trkseg=[TrackSegment(trkpt=[missing])]),
            ],
        )

        filled = fill_missing_elevations(gpx)

        assert filled.wpt[1].ele is None
        assert filled.rte[1].rtept[0].ele is None
        first, second = filled.trk[0].trkseg
        assert [p.ele for p in first] == [None, Decimal(12), Decimal(12)]
        assert second.trkpt[0].ele is None
        assert filled.trk[1].trkseg[0].trkpt[0].ele is None

        backward = fill_missing_elevations(gpx, strategy="backward")
        assert backward.trk[0].trkseg[0].trkpt[-1].ele is None

        both = fill_missing_elevations(gpx, strategy="both")
        assert both.wpt[1].ele is None
        assert both.trk[0].trkseg[1].trkpt[0].ele == known.ele
        assert both.trk[1].trkseg[0].trkpt[0].ele is None

    def test_preserve_other_point_data(self, gpx_with_extensions: GPX) -> None:
        points = gpx_with_extensions.trk[0].trkseg[0].trkpt
        points[1].ele = None

        filled = fill_missing_elevations(gpx_with_extensions)

        assert filled.trk[0].trkseg[0].trkpt[1] == replace(points[1], ele=points[0].ele)
        assert points[1].ele is None


class TestSmooth:
    """Tests for the smooth operation."""

    def test_smooth_invalid_window(self, sample_gpx: GPX) -> None:
        """An even or too small window raises a ValueError."""
        for window in (0, 1, 2, 4):
            with pytest.raises(ValueError, match="window"):
                smooth(sample_gpx, window=window)

    def test_smooth_moves_noisy_point(self) -> None:
        """A noisy point is moved towards its neighbors."""
        coords = [("52.000", "4.000"), ("52.002", "4.000"), ("52.000", "4.000")]
        gpx = make_track_gpx(make_points(coords))

        smoothed = smooth(gpx, window=3)
        middle = smoothed.trk[0].trkseg[0].trkpt[1]
        # Mean of 52.000, 52.002, 52.000
        assert float(middle.lat) == pytest.approx(52.000667, abs=1e-6)

    def test_smooth_endpoints_unchanged(self) -> None:
        """The first and last point are always left unchanged."""
        coords = [("52.000", "4.000"), ("52.002", "4.001"), ("52.000", "4.002")]
        gpx = make_track_gpx(make_points(coords))

        smoothed = smooth(gpx, window=3)
        points = smoothed.trk[0].trkseg[0].trkpt
        assert str(points[0].lat) == "52.000"
        assert str(points[0].lon) == "4.000"
        assert str(points[-1].lat) == "52.000"
        assert str(points[-1].lon) == "4.002"

    def test_smooth_elevations(self) -> None:
        """Elevations are smoothed with the same moving average."""
        points = make_points([("52.000", "4.000")] * 3)
        points = [
            Waypoint(lat=p.lat, lon=p.lon, time=p.time, ele=Decimal(ele))
            for p, ele in zip(points, ("10.0", "40.0", "10.0"), strict=True)
        ]
        gpx = make_track_gpx(points)

        smoothed = smooth(gpx, window=3)
        middle = smoothed.trk[0].trkseg[0].trkpt[1]
        assert middle.ele is not None
        assert float(middle.ele) == pytest.approx(20.0)

    def test_smooth_coordinates_flag(self) -> None:
        """With coordinates=False, the coordinates are left unchanged."""
        coords = [("52.000", "4.000"), ("52.002", "4.000"), ("52.000", "4.000")]
        gpx = make_track_gpx(make_points(coords))

        smoothed = smooth(gpx, window=3, coordinates=False)
        assert str(smoothed.trk[0].trkseg[0].trkpt[1].lat) == "52.002"

    def test_smooth_points_without_elevation(self) -> None:
        """Points without elevation are left without elevation."""
        coords = [("52.000", "4.000"), ("52.002", "4.000"), ("52.000", "4.000")]
        gpx = make_track_gpx(make_points(coords))

        smoothed = smooth(gpx, window=3)
        assert all(p.ele is None for p in smoothed.trk[0].trkseg[0].trkpt)

    def test_smooth_short_lists_unchanged(self) -> None:
        """Lists of fewer than three points are left unchanged."""
        coords = [("52.000", "4.000"), ("52.002", "4.000")]
        gpx = make_track_gpx(make_points(coords))

        smoothed = smooth(gpx, window=3)
        assert str(smoothed.trk[0].trkseg[0].trkpt[1].lat) == "52.002"

    def test_smooth_preserves_other_fields(self, gpx_with_extensions: GPX) -> None:
        """Timestamps and extensions are preserved on smoothed points."""
        smoothed = smooth(gpx_with_extensions, window=3)
        middle = smoothed.trk[0].trkseg[0].trkpt[1]
        assert middle.time == gpx_with_extensions.trk[0].trkseg[0].trkpt[1].time
        assert middle.extensions is not None
        assert middle.extensions.get_text("hr", namespace=GARMIN_TPX_NS) == "145"

    def test_smooth_averages_coordinates_in_decimal(self) -> None:
        """Smoothed coordinates are the exact decimal mean of their neighbours."""
        coords = [("52.1234568", "4.0"), ("52.1235568", "4.1"), ("52.1236568", "4.2")]
        gpx = make_track_gpx(make_points(coords))

        smoothed = smooth(gpx, window=3)
        middle = smoothed.trk[0].trkseg[0].trkpt[1]
        # The mean of 4.0, 4.1 and 4.2 is exactly 4.1. Averaging them as
        # binary floats gives 4.1000000000000005 instead, and the mean of the
        # latitudes becomes 52.123556799999996 instead of 52.1235568.
        assert str(middle.lon) == "4.1"
        assert str(middle.lat) == "52.1235568"

    def test_smooth_averages_elevations_in_decimal(self) -> None:
        """Smoothed elevations are the exact decimal mean of their neighbours."""
        points = make_points([("52.000", "4.000")] * 3)
        points = [
            Waypoint(lat=p.lat, lon=p.lon, time=p.time, ele=Decimal(ele))
            for p, ele in zip(points, ("0.1", "0.2", "0.3"), strict=True)
        ]
        gpx = make_track_gpx(points)

        smoothed = smooth(gpx, window=3)
        middle = smoothed.trk[0].trkseg[0].trkpt[1]
        # The mean of 0.1, 0.2 and 0.3 is exactly 0.2; averaging them as binary
        # floats gives 0.19999999999999998 instead.
        assert middle.ele == Decimal("0.2")

    @pytest.mark.parametrize(
        ("longitudes", "expected"),
        [
            (("179", "-179", "-178"), -179.333333333333),
            (("-179", "179", "178"), 179.333333333333),
            (("179", "-179", "179"), 179.666666666667),
            (("-179", "179", "-179"), -179.666666666667),
        ],
    )
    def test_smooth_averages_across_antimeridian(
        self, longitudes: tuple[str, str, str], expected: float
    ) -> None:
        """Longitude averaging follows the short path across the dateline."""
        points = make_points([("0", lon) for lon in longitudes])
        gpx = make_track_gpx(points)

        smoothed = smooth(gpx, window=3)
        smoothed_points = smoothed.trk[0].trkseg[0].trkpt

        assert float(smoothed_points[1].lon) == pytest.approx(expected)
        assert smoothed_points[0] == points[0]
        assert smoothed_points[-1] == points[-1]


class TestShiftTime:
    """Tests for the shift_time operation."""

    def test_shift_time_forward(self, sample_gpx: GPX) -> None:
        """All point timestamps are shifted by the delta."""
        delta = dt.timedelta(hours=2)
        shifted = shift_time(sample_gpx, delta)

        original_time = sample_gpx.wpt[0].time
        assert original_time is not None
        assert shifted.wpt[0].time == original_time + delta
        for original, new in zip(
            sample_gpx.trk[0].trkseg[0].trkpt,
            shifted.trk[0].trkseg[0].trkpt,
            strict=True,
        ):
            assert original.time is not None
            assert new.time == original.time + delta

    def test_shift_time_negative(self, sample_gpx: GPX) -> None:
        """Negative deltas shift the timestamps backwards."""
        delta = dt.timedelta(minutes=-30)
        shifted = shift_time(sample_gpx, delta)
        original_time = sample_gpx.wpt[0].time
        assert original_time is not None
        assert shifted.wpt[0].time == original_time + delta

    def test_shift_time_points_without_time(self, sample_gpx: GPX) -> None:
        """Points without a timestamp are left unchanged."""
        shifted = shift_time(sample_gpx, dt.timedelta(hours=1))
        assert all(p.time is None for p in shifted.rte[0].rtept)

    def test_shift_time_metadata_unchanged(self) -> None:
        """The metadata timestamp is not shifted."""
        time = dt.datetime(2024, 1, 15, tzinfo=dt.UTC)
        gpx = GPX(metadata=Metadata(time=time))
        shifted = shift_time(gpx, dt.timedelta(hours=1))
        assert shifted.metadata is not None
        assert shifted.metadata.time == time

    def test_shift_time_does_not_mutate_input(self, sample_gpx: GPX) -> None:
        """The input GPX is left unchanged."""
        original_time = sample_gpx.wpt[0].time
        shift_time(sample_gpx, dt.timedelta(hours=1))
        assert sample_gpx.wpt[0].time == original_time


class TestStripExtensions:
    """Tests for the strip_extensions operation."""

    def test_strip_extensions_all_levels(self, gpx_with_extensions: GPX) -> None:
        """Extensions are removed from all levels of the GPX."""
        stripped = strip_extensions(gpx_with_extensions)

        assert stripped.extensions is None
        assert stripped.metadata is not None
        assert stripped.metadata.extensions is None
        assert all(w.extensions is None for w in stripped.wpt)
        for route in stripped.rte:
            assert route.extensions is None
            assert all(p.extensions is None for p in route.rtept)
        for track in stripped.trk:
            assert track.extensions is None
            for segment in track.trkseg:
                assert segment.extensions is None
                assert all(p.extensions is None for p in segment.trkpt)

    def test_strip_extensions_without_extensions(self, sample_gpx: GPX) -> None:
        """Stripping a GPX without extensions is a no-op."""
        stripped = strip_extensions(sample_gpx)
        assert stripped.extensions is None
        assert len(stripped.wpt) == len(sample_gpx.wpt)
        assert len(stripped.trk) == len(sample_gpx.trk)

    def test_strip_extensions_does_not_mutate_input(
        self, gpx_with_extensions: GPX
    ) -> None:
        """The input GPX is left unchanged."""
        strip_extensions(gpx_with_extensions)
        assert gpx_with_extensions.extensions is not None
        assert gpx_with_extensions.trk[0].trkseg[0].trkpt[0].extensions is not None
