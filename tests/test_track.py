"""Tests for gpx.track and gpx.track_segment modules."""

import datetime as dt
from decimal import Decimal
from typing import Any

import pytest

from gpx import Track, TrackSegment, Waypoint, from_string
from gpx.types import Latitude, Longitude

#: GPX 1.1 namespace
GPX_NAMESPACE = "http://www.topografix.com/GPX/1/1"


class TestTrackSegmentParsing:
    """Tests for parsing track segments from XML."""

    def test_parse_track_segment_points(self, gpx_with_track_string: str) -> None:
        """Test parsing track segment track points."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        seg = trk.trkseg[0]
        assert len(seg.trkpt) == 3

    def test_parse_track_segment_point_coordinates(
        self, gpx_with_track_string: str
    ) -> None:
        """Test parsing track point coordinates."""
        gpx = from_string(gpx_with_track_string)
        seg = gpx.trk[0].trkseg[0]
        assert seg.trkpt[0].lat == Latitude("52.5200")
        assert seg.trkpt[0].lon == Longitude("13.4050")

    def test_parse_track_segment_point_elevation(
        self, gpx_with_track_string: str
    ) -> None:
        """Test parsing track point elevation."""
        gpx = from_string(gpx_with_track_string)
        seg = gpx.trk[0].trkseg[0]
        assert seg.trkpt[0].ele == Decimal("34.5")
        assert seg.trkpt[1].ele == Decimal("35.0")
        assert seg.trkpt[2].ele == Decimal("36.5")


class TestTrackSegmentBuilding:
    """Tests for building track segment XML."""

    def test_build_track_segment(self, sample_track_segment: TrackSegment) -> None:
        """Test building track segment XML."""

        element = sample_track_segment.to_xml()
        assert element.tag.endswith("}trkseg")
        trkpts = element.findall(f"{{{GPX_NAMESPACE}}}trkpt")
        assert len(trkpts) == 4

    def test_build_track_segment_point_tag(
        self, sample_track_segment: TrackSegment
    ) -> None:
        """Test that track points use 'trkpt' tag."""

        element = sample_track_segment.to_xml()
        trkpts = element.findall(f"{{{GPX_NAMESPACE}}}trkpt")
        assert len(trkpts) > 0
        # Tags include namespace, so check that they end with }trkpt
        assert all(pt.tag.endswith("}trkpt") for pt in trkpts)


class TestTrackSegmentStatistics:
    """Tests for track segment statistics."""

    def test_track_segment_bounds(self, sample_track_segment: TrackSegment) -> None:
        """Test track segment bounds calculation."""
        bounds = sample_track_segment.bounds
        min_lat, _min_lon, max_lat, _max_lon = bounds
        assert min_lat == Latitude("52.5200")
        assert max_lat == Latitude("52.5230")

    def test_track_segment_total_distance(
        self, sample_track_segment: TrackSegment
    ) -> None:
        """Test track segment total distance calculation."""
        distance = sample_track_segment.total_distance
        # Should be sum of distances between consecutive points
        assert distance > 0

    def test_track_segment_total_duration(
        self, sample_track_segment: TrackSegment
    ) -> None:
        """Test track segment total duration calculation."""
        duration = sample_track_segment.total_duration
        # 4 points with 1 minute intervals = 3 minutes
        assert duration == dt.timedelta(minutes=3)

    def test_track_segment_avg_speed(self, sample_track_segment: TrackSegment) -> None:
        """Test track segment average speed calculation."""
        speed = sample_track_segment.avg_speed
        # Speed should be positive
        assert speed > 0

    def test_track_segment_elevations(self, sample_track_segment: TrackSegment) -> None:
        """Test track segment elevation statistics."""
        assert sample_track_segment.min_elevation == Decimal("34.5")
        assert sample_track_segment.max_elevation == Decimal("36.5")
        assert sample_track_segment.diff_elevation == Decimal("2.0")

    def test_track_segment_avg_elevation(
        self, sample_track_segment: TrackSegment
    ) -> None:
        """Test track segment average elevation."""
        avg = sample_track_segment.avg_elevation
        # Average of 34.5, 35.0, 36.5, 35.5 = 35.375
        expected = (
            Decimal("34.5") + Decimal("35.0") + Decimal("36.5") + Decimal("35.5")
        ) / 4
        assert avg == expected

    def test_track_segment_total_ascent(
        self, sample_track_segment: TrackSegment
    ) -> None:
        """Test track segment total ascent calculation."""
        ascent = sample_track_segment.total_ascent
        # Points: 34.5 -> 35.0 (+0.5) -> 36.5 (+1.5) -> 35.5 (-1.0)
        # Total ascent = 0.5 + 1.5 = 2.0
        assert ascent == Decimal("2.0")

    def test_track_segment_total_descent(
        self, sample_track_segment: TrackSegment
    ) -> None:
        """Test track segment total descent calculation."""
        descent = sample_track_segment.total_descent
        # Points: 34.5 -> 35.0 -> 36.5 -> 35.5 (-1.0)
        # Total descent = 1.0
        assert descent == Decimal("1.0")


class TestTrackSegmentSequence:
    """Tests for track segment sequence behavior."""

    def test_track_segment_len(self, sample_track_segment: TrackSegment) -> None:
        """Test track segment length."""
        assert len(sample_track_segment) == 4

    def test_track_segment_getitem(self, sample_track_segment: TrackSegment) -> None:
        """Test track segment indexing."""
        point = sample_track_segment[0]
        assert isinstance(point, Waypoint)
        assert point.lat == Latitude("52.5200")

    def test_track_segment_iteration(self, sample_track_segment: TrackSegment) -> None:
        """Test iterating over track segment."""
        points = list(sample_track_segment)
        assert len(points) == 4
        assert all(isinstance(p, Waypoint) for p in points)


class TestTrackParsing:
    """Tests for parsing tracks from XML."""

    def test_parse_track_name(self, gpx_with_track_string: str) -> None:
        """Test parsing track name."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        assert trk.name == "Morning Run"

    def test_parse_track_description(self, gpx_with_track_string: str) -> None:
        """Test parsing track description."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        assert trk.desc == "A morning run through the park"

    def test_parse_track_comment(self, gpx_with_track_string: str) -> None:
        """Test parsing track comment."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        assert trk.cmt == "Good weather"

    def test_parse_track_source(self, gpx_with_track_string: str) -> None:
        """Test parsing track source."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        assert trk.src == "Garmin"

    def test_parse_track_number(self, gpx_with_track_string: str) -> None:
        """Test parsing track number."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        assert trk.number == 1

    def test_parse_track_type(self, gpx_with_track_string: str) -> None:
        """Test parsing track type."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        assert trk.type == "Running"

    def test_parse_track_segments(self, gpx_with_track_string: str) -> None:
        """Test parsing track segments."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        assert len(trk.trkseg) == 2


class TestTrackBuilding:
    """Tests for building track XML."""

    def test_build_track(self, sample_track: Track) -> None:
        """Test building track XML."""
        element = sample_track.to_xml()
        assert element.tag.endswith("}trk")

    def test_build_track_name(self, sample_track: Track) -> None:
        """Test building track with name."""

        element = sample_track.to_xml()
        name = element.find(f"{{{GPX_NAMESPACE}}}name")
        assert name is not None
        assert name.text == "Test Track"

    def test_build_track_roundtrip(self, gpx_with_track_string: str) -> None:
        """Test track parsing and building roundtrip."""
        gpx = from_string(gpx_with_track_string)
        output = gpx.to_string()
        gpx2 = from_string(output)

        assert gpx2.trk[0].name == gpx.trk[0].name
        assert len(gpx2.trk[0].trkseg) == len(gpx.trk[0].trkseg)


class TestTrackStatistics:
    """Tests for track statistics aggregation."""

    def test_track_total_distance(self, gpx_with_track_string: str) -> None:
        """Test track total distance aggregation across segments."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        # Distance should be sum of all segment distances
        total = sum(seg.total_distance for seg in trk.trkseg)
        assert trk.total_distance == pytest.approx(total)

    def test_track_total_duration(self, gpx_with_track_string: str) -> None:
        """Test track total duration aggregation."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        # Duration should be sum of all segment durations
        total = sum([seg.total_duration for seg in trk.trkseg], dt.timedelta())
        assert trk.total_duration == total

    def test_track_bounds(self, gpx_with_track_string: str) -> None:
        """Test track bounds span all segments."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        bounds = trk.bounds
        min_lat, _min_lon, max_lat, _max_lon = bounds
        # Should span all points in all segments
        assert min_lat == Latitude("52.5200")
        assert max_lat == Latitude("52.5240")

    def test_track_elevation_stats(self, gpx_with_track_string: str) -> None:
        """Test track elevation statistics."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        # Min/max should span all segments
        assert trk.min_elevation == Decimal("34.0")
        assert trk.max_elevation == Decimal("36.5")


class TestTrackPoints:
    """Tests for flattened access to track points."""

    def test_points_flattens_segments_in_order(
        self, gpx_with_track_string: str
    ) -> None:
        """Points retain segment order and their original identities."""
        track = from_string(gpx_with_track_string).trk[0]
        expected = [point for segment in track.trkseg for point in segment.trkpt]

        points = track.points

        assert points == expected
        assert all(
            actual is original
            for actual, original in zip(points, expected, strict=True)
        )
        assert points[0] is track.trkseg[0].trkpt[0]

    def test_points_returns_an_independent_list(
        self, gpx_with_track_string: str
    ) -> None:
        """Mutating the returned list does not alter the track."""
        track = from_string(gpx_with_track_string).trk[0]
        expected_count = sum(len(segment.trkpt) for segment in track.trkseg)

        points = track.points
        points.clear()

        assert len(track.points) == expected_count
        assert track.points is not points
        assert Track().points == []


class TestTrackSequence:
    """Tests for track sequence behavior."""

    def test_track_len(self, gpx_with_track_string: str) -> None:
        """Test track length (number of segments)."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        assert len(trk) == 2

    def test_track_getitem(self, gpx_with_track_string: str) -> None:
        """Test track indexing."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        seg = trk[0]
        assert isinstance(seg, TrackSegment)

    def test_track_iteration(self, gpx_with_track_string: str) -> None:
        """Test iterating over track."""
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        segments = list(trk)
        assert len(segments) == 2
        assert all(isinstance(s, TrackSegment) for s in segments)


class TestTrackCreation:
    """Tests for creating tracks programmatically."""

    def test_create_empty_track(self) -> None:
        """Test creating an empty track."""
        trk = Track()
        assert trk.name is None
        assert trk.desc is None
        assert trk.trkseg == []
        assert trk.link == []

    def test_create_track_with_segments(
        self,
        sample_waypoints_for_track: list[Waypoint],
    ) -> None:
        """Test creating a track with segments."""
        seg = TrackSegment(trkpt=sample_waypoints_for_track)

        trk = Track(name="Custom Track", trkseg=[seg])

        assert trk.name == "Custom Track"
        assert len(trk.trkseg) == 1
        assert len(trk.trkseg[0].trkpt) == 4


class TestTrackGeoInterface:
    """Tests for the `__geo_interface__` property."""

    def test_track_geo_interface(
        self, gpx_with_track_string: str, track_geo_interface: dict[str, Any]
    ) -> None:
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]

        assert trk.__geo_interface__ == track_geo_interface

    def test_track_segment_geo_interface(
        self, gpx_with_track_string: str, track_segment_geo_interface: dict[str, Any]
    ) -> None:
        gpx = from_string(gpx_with_track_string)
        trk = gpx.trk[0]
        trkseg = trk.trkseg[0]

        assert trkseg.__geo_interface__ == track_segment_geo_interface
