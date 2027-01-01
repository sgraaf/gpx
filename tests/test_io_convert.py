"""Tests for gpx.io and gpx.convert modules - I/O and conversion operations."""

import json
import struct
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from gpx import (
    GPX,
    Metadata,
    Route,
    Track,
    TrackSegment,
    Waypoint,
    convert_file,
    detect_format,
    from_geo_interface,
    from_wkb,
    from_wkt,
    read_geojson,
    read_gpx,
    read_kml,
)
from gpx.types import Latitude, Longitude


@pytest.fixture
def sample_gpx() -> GPX:
    """Create a sample GPX with waypoints, routes, and tracks."""
    waypoint = Waypoint(
        lat=Latitude("52.5200"),
        lon=Longitude("13.4050"),
        ele=Decimal("34.5"),
        name="Berlin",
    )

    route_points = [
        Waypoint(
            lat=Latitude("52.5200"), lon=Longitude("13.4050"), ele=Decimal("34.5")
        ),
        Waypoint(
            lat=Latitude("52.5300"), lon=Longitude("13.4150"), ele=Decimal("40.0")
        ),
    ]
    route = Route(name="City Tour", desc="A tour of the city", rtept=route_points)

    track_points = [
        Waypoint(
            lat=Latitude("52.5200"), lon=Longitude("13.4050"), ele=Decimal("34.5")
        ),
        Waypoint(
            lat=Latitude("52.5210"), lon=Longitude("13.4060"), ele=Decimal("35.0")
        ),
        Waypoint(
            lat=Latitude("52.5220"), lon=Longitude("13.4070"), ele=Decimal("36.5")
        ),
    ]
    segment = TrackSegment(trkpt=track_points)
    track = Track(name="Morning Run", desc="A morning run", trkseg=[segment])

    return GPX(
        creator="TestApp",
        metadata=Metadata(name="Test GPX", desc="Test description"),
        wpt=[waypoint],
        rte=[route],
        trk=[track],
    )


@pytest.fixture
def sample_geojson_feature_collection() -> dict[str, Any]:
    """Create a sample GeoJSON FeatureCollection."""
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [13.405, 52.52, 34.5]},
                "properties": {"name": "Berlin"},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [13.405, 52.52, 34.5],
                        [13.415, 52.53, 40.0],
                    ],
                },
                "properties": {"name": "City Tour"},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "MultiLineString",
                    "coordinates": [
                        [
                            [13.405, 52.52, 34.5],
                            [13.406, 52.521, 35.0],
                            [13.407, 52.522, 36.5],
                        ]
                    ],
                },
                "properties": {"name": "Morning Run"},
            },
        ],
    }


@pytest.fixture
def sample_kml() -> str:
    """Create a sample KML string."""
    return """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>Test KML</name>
    <description>Test description</description>
    <Placemark>
      <name>Berlin</name>
      <description>Capital of Germany</description>
      <Point>
        <coordinates>13.405,52.52,34.5</coordinates>
      </Point>
    </Placemark>
    <Placemark>
      <name>City Tour</name>
      <LineString>
        <coordinates>13.405,52.52,34.5 13.415,52.53,40.0</coordinates>
      </LineString>
    </Placemark>
  </Document>
</kml>"""


class TestGeoJSONConversion:
    """Tests for GeoJSON conversion functionality."""

    def test_gpx_geo_interface(self, sample_gpx: GPX) -> None:
        """Test GPX __geo_interface__ property."""
        data = sample_gpx.__geo_interface__
        assert data["type"] == "FeatureCollection"
        assert len(data["features"]) == 3  # 1 waypoint + 1 route + 1 track
        # RFC 7946: every Feature has a "properties" member
        assert all("properties" in feature for feature in data["features"])

    def test_gpx_write_geojson(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test writing GPX to GeoJSON file."""
        temp_file = tmp_path / "output.geojson"
        sample_gpx.write_geojson(temp_file)
        content = temp_file.read_text()
        data = json.loads(content)
        assert data["type"] == "FeatureCollection"

    def test_from_geo_interface_feature_collection(
        self, sample_geojson_feature_collection: dict[str, Any]
    ) -> None:
        """Test converting GeoJSON FeatureCollection to GPX."""
        gpx = from_geo_interface(sample_geojson_feature_collection)
        assert len(gpx.wpt) == 1
        assert gpx.wpt[0].name == "Berlin"
        assert len(gpx.rte) == 1
        assert gpx.rte[0].name == "City Tour"
        assert len(gpx.trk) == 1
        assert gpx.trk[0].name == "Morning Run"

    def test_from_geo_interface_with_creator(
        self, sample_geojson_feature_collection: dict[str, Any]
    ) -> None:
        """Test converting GeoJSON with custom creator."""
        gpx = from_geo_interface(sample_geojson_feature_collection, creator="MyApp")
        assert gpx.creator == "MyApp"

    def test_from_geo_interface_point(self) -> None:
        """Test converting single GeoJSON Point to GPX."""
        geojson = {"type": "Point", "coordinates": [13.405, 52.52, 34.5]}
        gpx = from_geo_interface(geojson)
        assert len(gpx.wpt) == 1
        assert float(gpx.wpt[0].lon) == pytest.approx(13.405, rel=1e-3)
        assert float(gpx.wpt[0].lat) == pytest.approx(52.52, rel=1e-3)

    def test_from_geo_interface_linestring(self) -> None:
        """Test converting GeoJSON LineString to GPX route."""
        geojson = {
            "type": "LineString",
            "coordinates": [[13.405, 52.52], [13.415, 52.53]],
        }
        gpx = from_geo_interface(geojson)
        assert len(gpx.rte) == 1
        assert len(gpx.rte[0].rtept) == 2

    def test_from_geo_interface_multilinestring(self) -> None:
        """Test converting GeoJSON MultiLineString to GPX track."""
        geojson = {
            "type": "MultiLineString",
            "coordinates": [
                [[13.405, 52.52], [13.406, 52.521]],
                [[13.407, 52.522], [13.408, 52.523]],
            ],
        }
        gpx = from_geo_interface(geojson)
        assert len(gpx.trk) == 1
        assert len(gpx.trk[0].trkseg) == 2

    def test_from_geo_interface_multipoint(self) -> None:
        """Test converting GeoJSON MultiPoint to GPX waypoints."""
        geojson = {
            "type": "MultiPoint",
            "coordinates": [[13.405, 52.52], [13.415, 52.53]],
        }
        gpx = from_geo_interface(geojson)
        assert len(gpx.wpt) == 2

    def test_read_geojson_file(
        self, sample_geojson_feature_collection: dict[str, Any], tmp_path: Path
    ) -> None:
        """Test reading GeoJSON from file."""
        temp_file = tmp_path / "input.geojson"
        temp_file.write_text(json.dumps(sample_geojson_feature_collection))
        gpx = read_geojson(temp_file)
        assert len(gpx.wpt) == 1

    def test_geojson_roundtrip(self, sample_gpx: GPX) -> None:
        """Test GeoJSON roundtrip conversion."""
        geojson = sample_gpx.__geo_interface__
        gpx2 = from_geo_interface(geojson)
        assert len(gpx2.wpt) == len(sample_gpx.wpt)
        assert len(gpx2.rte) == len(sample_gpx.rte)
        assert len(gpx2.trk) == len(sample_gpx.trk)

    def test_geo_interface_empty_route_and_track(self) -> None:
        """Test that routes and tracks without points have no bbox."""
        gpx = GPX(
            rte=[Route()],
            trk=[Track(), Track(trkseg=[TrackSegment()])],
        )
        features = gpx.__geo_interface__["features"]
        assert all(feature["properties"] is None for feature in features)
        assert [feature["geometry"] for feature in features] == [
            {"type": "LineString", "coordinates": []},
            {"type": "MultiLineString", "coordinates": []},
            {"type": "MultiLineString", "coordinates": [[]]},
        ]

    def test_convert_empty_route_fixture_to_geojson(self, tmp_path: Path) -> None:
        """Test converting a valid GPX file with an empty route to GeoJSON."""
        fixture = Path(__file__).parent / "fixtures" / "valid" / "empty_route.gpx"
        output_file = tmp_path / "output.geojson"
        convert_file(fixture, output_file)
        data = json.loads(output_file.read_text())
        assert data["features"][0]["geometry"]["coordinates"] == []


class TestKMLConversion:
    """Tests for KML conversion functionality."""

    def test_gpx_write_kml(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test writing GPX to KML file."""
        temp_file = tmp_path / "output.kml"
        sample_gpx.write_kml(temp_file)
        content = temp_file.read_text()
        assert "<?xml" in content
        assert "<kml" in content
        assert "<Document>" in content
        assert "<Placemark>" in content

    def test_gpx_write_kml_with_metadata(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test that KML includes metadata name and description."""
        temp_file = tmp_path / "output.kml"
        sample_gpx.write_kml(temp_file)
        content = temp_file.read_text()
        assert "<name>Test GPX</name>" in content
        assert "<description>Test description</description>" in content

    def test_gpx_write_kml_with_waypoints(
        self, sample_gpx: GPX, tmp_path: Path
    ) -> None:
        """Test that KML includes waypoints as Point placemarks."""
        temp_file = tmp_path / "output.kml"
        sample_gpx.write_kml(temp_file)
        content = temp_file.read_text()
        assert "<Point>" in content
        assert "<coordinates>13.4050,52.5200,34.5</coordinates>" in content

    def test_gpx_write_kml_with_routes(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test that KML includes routes as LineString placemarks."""
        temp_file = tmp_path / "output.kml"
        sample_gpx.write_kml(temp_file)
        content = temp_file.read_text()
        assert "<LineString>" in content
        assert "<name>City Tour</name>" in content

    def test_gpx_write_kml_with_tracks(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test that KML includes tracks as LineString/MultiGeometry."""
        temp_file = tmp_path / "output.kml"
        sample_gpx.write_kml(temp_file)
        content = temp_file.read_text()
        assert "<name>Morning Run</name>" in content

    def test_read_kml_file(self, sample_kml: str, tmp_path: Path) -> None:
        """Test reading KML from file."""
        temp_file = tmp_path / "input.kml"
        temp_file.write_text(sample_kml)
        gpx = read_kml(temp_file)
        assert gpx.metadata is not None
        assert gpx.metadata.name == "Test KML"
        assert gpx.metadata.desc == "Test description"
        assert len(gpx.wpt) == 1
        assert gpx.wpt[0].name == "Berlin"
        assert len(gpx.rte) == 1
        assert gpx.rte[0].name == "City Tour"

    def test_read_kml_multigeometry_points(self, tmp_path: Path) -> None:
        """Keep each point in a point-only placemark without creating a track."""
        path = tmp_path / "stops.kml"
        path.write_text("""<kml xmlns="http://www.opengis.net/kml/2.2">
          <Placemark>
            <name>Stops</name><description>Water</description>
            <MultiGeometry>
              <Point><coordinates>4,52,12</coordinates></Point>
              <Point><coordinates>5,53</coordinates></Point>
            </MultiGeometry>
          </Placemark>
        </kml>""")

        gpx = read_kml(path)

        assert [(p.lon, p.lat, p.ele) for p in gpx.wpt] == [(4, 52, 12), (5, 53, None)]
        assert [(p.name, p.desc) for p in gpx.wpt] == [("Stops", "Water")] * 2
        assert not gpx.trk

    def test_read_kml_mixed_multigeometry(self, tmp_path: Path) -> None:
        """Preserve nested points alongside the existing track segments."""
        path = tmp_path / "mixed.kml"
        path.write_text("""<kml>
          <Placemark>
            <MultiGeometry>
              <LineString><coordinates>4,52 5,53</coordinates></LineString>
              <MultiGeometry>
                <Point><coordinates>6,54</coordinates></Point>
                <LineString><coordinates>6,54 7,55</coordinates></LineString>
              </MultiGeometry>
            </MultiGeometry>
          </Placemark>
        </kml>""")

        gpx = read_kml(path)

        assert [(p.lon, p.lat) for p in gpx.wpt] == [(6, 54)]
        assert len(gpx.trk) == 1
        assert [[p.lon for p in seg.trkpt] for seg in gpx.trk[0].trkseg] == [
            [4, 5],
            [6, 7],
        ]

    def test_read_kml_with_creator(self, sample_kml: str, tmp_path: Path) -> None:
        """Test reading KML with custom creator."""
        temp_file = tmp_path / "input.kml"
        temp_file.write_text(sample_kml)
        gpx = read_kml(temp_file, creator="MyApp")
        assert gpx.creator == "MyApp"

    @pytest.mark.parametrize(
        "namespace",
        [
            "http://www.opengis.net/kml/2.2",
            "http://earth.google.com/kml/2.2",
            "http://earth.google.com/kml/2.1",
            "http://earth.google.com/kml/2.0",
            None,
        ],
    )
    def test_read_kml_namespaces(
        self, sample_kml: str, namespace: str | None, tmp_path: Path
    ) -> None:
        """Test reading KML in the OGC, legacy Google Earth, or no namespace."""
        xmlns = f' xmlns="{namespace}"' if namespace else ""
        temp_file = tmp_path / "input.kml"
        temp_file.write_text(
            sample_kml.replace(' xmlns="http://www.opengis.net/kml/2.2"', xmlns)
        )
        gpx = read_kml(temp_file)
        assert gpx.metadata is not None
        assert gpx.metadata.name == "Test KML"
        assert [waypoint.name for waypoint in gpx.wpt] == ["Berlin"]
        assert [route.name for route in gpx.rte] == ["City Tour"]

    def test_read_kml_unsupported_root_raises(self, tmp_path: Path) -> None:
        """Test that a document that is not KML raises instead of reading as empty."""
        temp_file = tmp_path / "input.kml"
        temp_file.write_text('<kml xmlns="http://example.com/not-kml"/>')
        with pytest.raises(ValueError, match="Unsupported KML document"):
            read_kml(temp_file)

    def test_kml_roundtrip(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test KML roundtrip conversion."""
        temp_file = tmp_path / "roundtrip.kml"
        sample_gpx.write_kml(temp_file)
        gpx2 = read_kml(temp_file)
        assert len(gpx2.wpt) == len(sample_gpx.wpt)
        # Note: Track with single segment becomes a LineString in KML,
        # which converts back to a route. Total LineStrings = routes + tracks
        total_linestrings = len(sample_gpx.rte) + len(sample_gpx.trk)
        assert len(gpx2.rte) == total_linestrings
        # Only MultiGeometry tracks remain as tracks
        assert len(gpx2.trk) == 0

    def test_kml_multigeometry_for_multi_segment_track(self, tmp_path: Path) -> None:
        """Test that multi-segment tracks use MultiGeometry in KML."""
        track_points1 = [
            Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405")),
            Waypoint(lat=Latitude("52.521"), lon=Longitude("13.406")),
        ]
        track_points2 = [
            Waypoint(lat=Latitude("52.522"), lon=Longitude("13.407")),
            Waypoint(lat=Latitude("52.523"), lon=Longitude("13.408")),
        ]
        segment1 = TrackSegment(trkpt=track_points1)
        segment2 = TrackSegment(trkpt=track_points2)
        track = Track(name="Multi-segment", trkseg=[segment1, segment2])
        gpx = GPX(trk=[track])

        temp_file = tmp_path / "multi_segment.kml"
        gpx.write_kml(temp_file)
        content = temp_file.read_text()
        assert "<MultiGeometry>" in content


class TestWKTConversion:
    """Tests for WKT conversion functionality."""

    def test_gpx_to_wkt_single_waypoint(self) -> None:
        """Test converting GPX with single waypoint to WKT."""
        waypoint = Waypoint(
            lat=Latitude("52.52"), lon=Longitude("13.405"), ele=Decimal("34.5")
        )
        gpx = GPX(wpt=[waypoint])
        wkt = gpx.to_wkt()
        assert wkt.startswith("POINT Z (")
        assert "13.405" in wkt
        assert "52.52" in wkt
        assert "34.5" in wkt

    def test_gpx_to_wkt_waypoint_no_elevation(self) -> None:
        """Test converting waypoint without elevation to WKT."""
        waypoint = Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405"))
        gpx = GPX(wpt=[waypoint])
        wkt = gpx.to_wkt()
        assert wkt.startswith("POINT (")
        assert " Z " not in wkt

    def test_gpx_to_wkt_route(self) -> None:
        """Test converting GPX with route to WKT."""
        route_points = [
            Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405")),
            Waypoint(lat=Latitude("52.53"), lon=Longitude("13.415")),
        ]
        route = Route(rtept=route_points)
        gpx = GPX(rte=[route])
        wkt = gpx.to_wkt()
        assert "LINESTRING" in wkt

    def test_gpx_to_wkt_track(self) -> None:
        """Test converting GPX with track to WKT."""
        track_points = [
            Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405")),
            Waypoint(lat=Latitude("52.521"), lon=Longitude("13.406")),
        ]
        segment = TrackSegment(trkpt=track_points)
        track = Track(trkseg=[segment])
        gpx = GPX(trk=[track])
        wkt = gpx.to_wkt()
        assert "MULTILINESTRING" in wkt

    def test_gpx_to_wkt_geometry_collection(self, sample_gpx: GPX) -> None:
        """Test converting GPX with multiple elements to WKT GEOMETRYCOLLECTION."""
        wkt = sample_gpx.to_wkt()
        assert wkt.startswith("GEOMETRYCOLLECTION (")
        assert "POINT" in wkt
        assert "LINESTRING" in wkt
        assert "MULTILINESTRING" in wkt

    def test_from_wkt_point(self) -> None:
        """Test converting WKT POINT to GPX."""
        wkt = "POINT (13.405 52.52)"
        gpx = from_wkt(wkt)
        assert len(gpx.wpt) == 1
        assert float(gpx.wpt[0].lon) == pytest.approx(13.405, rel=1e-3)
        assert float(gpx.wpt[0].lat) == pytest.approx(52.52, rel=1e-3)

    def test_from_wkt_point_z(self) -> None:
        """Test converting WKT POINT Z to GPX."""
        wkt = "POINT Z (13.405 52.52 34.5)"
        gpx = from_wkt(wkt)
        assert len(gpx.wpt) == 1
        assert gpx.wpt[0].ele == Decimal("34.5")

    def test_from_wkt_linestring(self) -> None:
        """Test converting WKT LINESTRING to GPX."""
        wkt = "LINESTRING (13.405 52.52, 13.415 52.53)"
        gpx = from_wkt(wkt)
        assert len(gpx.rte) == 1
        assert len(gpx.rte[0].rtept) == 2

    def test_from_wkt_multilinestring(self) -> None:
        """Test converting WKT MULTILINESTRING to GPX."""
        wkt = "MULTILINESTRING ((13.405 52.52, 13.406 52.521), (13.407 52.522, 13.408 52.523))"
        gpx = from_wkt(wkt)
        assert len(gpx.trk) == 1
        assert len(gpx.trk[0].trkseg) == 2

    def test_from_wkt_multipoint(self) -> None:
        """Test converting WKT MULTIPOINT to GPX."""
        wkt = "MULTIPOINT (13.405 52.52, 13.415 52.53)"
        gpx = from_wkt(wkt)
        assert len(gpx.wpt) == 2

    def test_from_wkt_geometry_collection(self) -> None:
        """Test converting WKT GEOMETRYCOLLECTION to GPX."""
        wkt = "GEOMETRYCOLLECTION (POINT (13.405 52.52), LINESTRING (13.405 52.52, 13.415 52.53))"
        gpx = from_wkt(wkt)
        assert len(gpx.wpt) == 1
        assert len(gpx.rte) == 1

    @pytest.mark.parametrize(
        ("wkt", "expected"),
        [
            (
                "GEOMETRYCOLLECTION Z (POINT (4 52 20), LINESTRING (4 52 20, 5 53 35))",
                [Decimal(20), Decimal(20), Decimal(35)],
            ),
            (
                "GEOMETRYCOLLECTION ZM (POINT (4 52 20 90), GEOMETRYCOLLECTION ZM (LINESTRING (4 52 20 100, 5 53 35 200)))",
                [Decimal(20), Decimal(20), Decimal(35)],
            ),
            (
                "GEOMETRYCOLLECTION M (POINT M (4 52 90), LINESTRING M (4 52 100, 5 53 200))",
                [None, None, None],
            ),
        ],
    )
    def test_from_wkt_geometry_collection_inherits_dimensions(
        self, wkt: str, expected: list[Decimal | None]
    ) -> None:
        gpx = from_wkt(wkt)
        assert [point.ele for point in [*gpx.wpt, *gpx.rte[0].rtept]] == expected

    @pytest.mark.parametrize(
        ("wkt", "expected"),
        [
            ("POINT (4 52 20)", [Decimal(20)]),
            ("POINT (4 52 20 90)", [Decimal(20)]),
            (
                "LINESTRING (4 52 20, 5 53 35)",
                [Decimal(20), Decimal(35)],
            ),
            (
                "MULTIPOINT (4 52 20, 5 53 35)",
                [Decimal(20), Decimal(35)],
            ),
            (
                "MULTIPOINT ((4 52 20), (5 53 35))",
                [Decimal(20), Decimal(35)],
            ),
            (
                "MULTILINESTRING ((4 52 20, 5 53 35))",
                [Decimal(20), Decimal(35)],
            ),
            (
                "GEOMETRYCOLLECTION (POINT (4 52 20), LINESTRING (4 52 20, 5 53 35))",
                [Decimal(20), Decimal(20), Decimal(35)],
            ),
            (
                "GEOMETRYCOLLECTION (GEOMETRYCOLLECTION (POINT (4 52 20 90)))",
                [Decimal(20)],
            ),
        ],
    )
    def test_from_wkt_infers_elevation_without_z_marker(
        self, wkt: str, expected: list[Decimal]
    ) -> None:
        gpx = from_wkt(wkt)
        points = [*gpx.wpt]
        points.extend(point for route in gpx.rte for point in route.rtept)
        points.extend(
            point
            for track in gpx.trk
            for segment in track.trkseg
            for point in segment.trkpt
        )
        assert [point.ele for point in points] == expected

    def test_from_wkt_does_not_infer_elevation_from_m(self) -> None:
        gpx = from_wkt("POINT M (4 52 90)")
        assert gpx.wpt[0].ele is None

    def test_from_wkt_geometry_collection_skips_empty_members(self) -> None:
        gpx = from_wkt("GEOMETRYCOLLECTION (LINESTRING EMPTY, POINT (4 52))")
        assert len(gpx.wpt) == 1
        assert not gpx.rte

    @pytest.mark.parametrize(
        "empty",
        [
            "POINT EMPTY",
            "LINESTRING EMPTY",
            "MULTIPOINT EMPTY",
            "MULTILINESTRING EMPTY",
            "GEOMETRYCOLLECTION EMPTY",
            "POINT Z EMPTY",
            "LINESTRING ZM EMPTY",
        ],
    )
    def test_from_wkt_geometry_collection_skips_supported_empty_members(
        self, empty: str
    ) -> None:
        gpx = from_wkt(f"GEOMETRYCOLLECTION ({empty}, POINT (4 52))")
        assert len(gpx.wpt) == 1
        assert not gpx.rte
        assert not gpx.trk

    @pytest.mark.parametrize(
        "empty", ["POLYGON EMPTY", "MULTIPOLYGON EMPTY", "CIRCULARSTRING EMPTY"]
    )
    def test_from_wkt_geometry_collection_rejects_unsupported_empty_members(
        self, empty: str
    ) -> None:
        with pytest.raises(ValueError, match="Unsupported"):
            from_wkt(f"GEOMETRYCOLLECTION ({empty}, POINT (4 52))")

    def test_from_wkt_with_creator(self) -> None:
        """Test converting WKT with custom creator."""
        wkt = "POINT (13.405 52.52)"
        gpx = from_wkt(wkt, creator="MyApp")
        assert gpx.creator == "MyApp"

    def test_wkt_roundtrip(self) -> None:
        """Test WKT roundtrip conversion for a single point."""
        waypoint = Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405"))
        gpx1 = GPX(wpt=[waypoint])
        wkt = gpx1.to_wkt()
        gpx2 = from_wkt(wkt)
        assert len(gpx2.wpt) == 1
        assert float(gpx2.wpt[0].lat) == pytest.approx(float(gpx1.wpt[0].lat), rel=1e-3)

    @pytest.mark.parametrize(
        ("gpx", "expected"),
        [
            (GPX(rte=[Route()]), "LINESTRING EMPTY"),
            (GPX(trk=[Track()]), "MULTILINESTRING EMPTY"),
            (
                GPX(trk=[Track(trkseg=[TrackSegment()])]),
                "MULTILINESTRING (EMPTY)",
            ),
            (GPX(), "GEOMETRYCOLLECTION EMPTY"),
        ],
    )
    def test_empty_wkt_roundtrip(self, gpx: GPX, expected: str) -> None:
        """Empty GPX structures use valid WKT and retain their structure."""
        assert gpx.to_wkt() == expected

        parsed = from_wkt(expected)

        assert parsed.to_wkt() == expected
        assert [len(route.rtept) for route in parsed.rte] == [
            len(route.rtept) for route in gpx.rte
        ]
        assert [
            [len(segment.trkpt) for segment in track.trkseg] for track in parsed.trk
        ] == [[len(segment.trkpt) for segment in track.trkseg] for track in gpx.trk]

    @pytest.mark.parametrize(
        "fixture", ["empty_route.gpx", "empty_track.gpx", "empty_track_segment.gpx"]
    )
    def test_empty_fixture_wkt_roundtrip(self, fixture: str) -> None:
        """Existing empty route/track fixtures survive a WKT round trip."""
        path = Path(__file__).parent / "fixtures" / "valid" / fixture
        original = read_gpx(path)

        parsed = from_wkt(original.to_wkt())

        assert [len(route.rtept) for route in parsed.rte] == [
            len(route.rtept) for route in original.rte
        ]
        assert [
            [len(segment.trkpt) for segment in track.trkseg] for track in parsed.trk
        ] == [
            [len(segment.trkpt) for segment in track.trkseg] for track in original.trk
        ]


class TestWKBConversion:
    """Tests for WKB conversion functionality."""

    def test_gpx_to_wkb_single_waypoint(self) -> None:
        """Test converting GPX with single waypoint to WKB."""
        waypoint = Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405"))
        gpx = GPX(wpt=[waypoint])
        wkb = gpx.to_wkb()
        assert isinstance(wkb, bytes)
        assert len(wkb) > 0
        # Check byte order marker (little endian)
        assert wkb[0] == 1

    def test_gpx_to_wkb_big_endian(self) -> None:
        """Test converting GPX to WKB with big endian byte order."""
        waypoint = Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405"))
        gpx = GPX(wpt=[waypoint])
        wkb = gpx.to_wkb(byte_order="big")
        # Check byte order marker (big endian)
        assert wkb[0] == 0

    def test_gpx_to_wkb_rejects_unknown_byte_order(self) -> None:
        with pytest.raises(ValueError, match="byte_order"):
            GPX().to_wkb(byte_order="bogus")

    def test_gpx_to_wkb_waypoint_with_elevation(self) -> None:
        """Test converting waypoint with elevation to WKB."""
        waypoint = Waypoint(
            lat=Latitude("52.52"), lon=Longitude("13.405"), ele=Decimal("34.5")
        )
        gpx = GPX(wpt=[waypoint])
        wkb = gpx.to_wkb()
        # Read geometry type (should be Point Z = 1001)
        geom_type = struct.unpack("<I", wkb[1:5])[0]
        assert geom_type == 1001

    def test_gpx_to_wkb_route(self) -> None:
        """Test converting GPX with route to WKB."""
        route_points = [
            Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405")),
            Waypoint(lat=Latitude("52.53"), lon=Longitude("13.415")),
        ]
        route = Route(rtept=route_points)
        gpx = GPX(rte=[route])
        wkb = gpx.to_wkb()
        # Read geometry type (should be LineString = 2)
        geom_type = struct.unpack("<I", wkb[1:5])[0]
        assert geom_type == 2

    def test_gpx_to_wkb_track(self) -> None:
        """Test converting GPX with track to WKB."""
        track_points = [
            Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405")),
            Waypoint(lat=Latitude("52.521"), lon=Longitude("13.406")),
        ]
        segment = TrackSegment(trkpt=track_points)
        track = Track(trkseg=[segment])
        gpx = GPX(trk=[track])
        wkb = gpx.to_wkb()
        # Read geometry type (should be MultiLineString = 5)
        geom_type = struct.unpack("<I", wkb[1:5])[0]
        assert geom_type == 5

    def test_gpx_to_wkb_geometry_collection(self, sample_gpx: GPX) -> None:
        """Test converting GPX with multiple elements to WKB GeometryCollection."""
        wkb = sample_gpx.to_wkb()
        # Read geometry type (should be GeometryCollection = 7)
        geom_type = struct.unpack("<I", wkb[1:5])[0]
        assert geom_type == 7

    def test_from_wkb_point(self) -> None:
        """Test converting WKB POINT to GPX."""
        # Build WKB Point: byte order (1) + type (1) + x + y
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 1)  # Point type
        wkb += struct.pack("<dd", 13.405, 52.52)  # lon, lat
        gpx = from_wkb(wkb)
        assert len(gpx.wpt) == 1
        assert float(gpx.wpt[0].lon) == pytest.approx(13.405, rel=1e-3)
        assert float(gpx.wpt[0].lat) == pytest.approx(52.52, rel=1e-3)

    def test_from_wkb_point_z(self) -> None:
        """Test converting WKB POINT Z to GPX."""
        # Build WKB Point Z: byte order (1) + type (1001) + x + y + z
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 1001)  # Point Z type
        wkb += struct.pack("<ddd", 13.405, 52.52, 34.5)  # lon, lat, ele
        gpx = from_wkb(wkb)
        assert len(gpx.wpt) == 1
        assert gpx.wpt[0].ele == Decimal("34.5")

    def test_from_ewkb_point_z(self) -> None:
        """Test converting EWKB POINT Z to GPX."""
        # Build EWKB Point Z: byte order (1) + type (1 | 0x80000000) + x + y + z
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 1 | 0x80000000)  # EWKB Point Z type
        wkb += struct.pack("<ddd", 13.405, 52.52, 34.5)  # lon, lat, ele
        gpx = from_wkb(wkb)
        assert len(gpx.wpt) == 1
        assert float(gpx.wpt[0].lon) == pytest.approx(13.405, rel=1e-3)
        assert float(gpx.wpt[0].lat) == pytest.approx(52.52, rel=1e-3)
        assert gpx.wpt[0].ele == Decimal("34.5")

    def test_from_ewkb_linestring_z(self) -> None:
        """Test converting EWKB LINESTRING Z to GPX."""
        # Build EWKB LineString Z: byte order (1) + type (2 | 0x80000000) + points
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 2 | 0x80000000)  # EWKB LineString Z type
        wkb += struct.pack("<I", 2)  # Number of points
        wkb += struct.pack("<ddd", 13.405, 52.52, 34.5)  # lon, lat, ele
        wkb += struct.pack("<ddd", 13.415, 52.53, 38.0)  # lon, lat, ele
        gpx = from_wkb(wkb)
        assert len(gpx.rte) == 1
        assert len(gpx.rte[0].rtept) == 2
        assert gpx.rte[0].rtept[0].ele == Decimal("34.5")
        assert gpx.rte[0].rtept[1].ele == Decimal("38.0")

    def test_from_wkb_linestring(self) -> None:
        """Test converting WKB LINESTRING to GPX."""
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 2)  # LineString type
        wkb += struct.pack("<I", 2)  # Number of points
        wkb += struct.pack("<dd", 13.405, 52.52)
        wkb += struct.pack("<dd", 13.415, 52.53)
        gpx = from_wkb(wkb)
        assert len(gpx.rte) == 1
        assert len(gpx.rte[0].rtept) == 2

    def test_from_wkb_multilinestring(self) -> None:
        """Test converting WKB MULTILINESTRING to GPX."""
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 5)  # MultiLineString type
        wkb += struct.pack("<I", 2)  # Number of linestrings

        # First linestring
        wkb += b"\x01"
        wkb += struct.pack("<I", 2)  # LineString type
        wkb += struct.pack("<I", 2)  # Number of points
        wkb += struct.pack("<dd", 13.405, 52.52)
        wkb += struct.pack("<dd", 13.406, 52.521)

        # Second linestring
        wkb += b"\x01"
        wkb += struct.pack("<I", 2)  # LineString type
        wkb += struct.pack("<I", 2)  # Number of points
        wkb += struct.pack("<dd", 13.407, 52.522)
        wkb += struct.pack("<dd", 13.408, 52.523)

        gpx = from_wkb(wkb)
        assert len(gpx.trk) == 1
        assert len(gpx.trk[0].trkseg) == 2

    def test_from_wkb_multipoint(self) -> None:
        """Test converting WKB MULTIPOINT to GPX."""
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 4)  # MultiPoint type
        wkb += struct.pack("<I", 2)  # Number of points

        # First point
        wkb += b"\x01"
        wkb += struct.pack("<I", 1)  # Point type
        wkb += struct.pack("<dd", 13.405, 52.52)

        # Second point
        wkb += b"\x01"
        wkb += struct.pack("<I", 1)  # Point type
        wkb += struct.pack("<dd", 13.415, 52.53)

        gpx = from_wkb(wkb)
        assert len(gpx.wpt) == 2

    def test_from_wkb_with_creator(self) -> None:
        """Test converting WKB with custom creator."""
        wkb = b"\x01"
        wkb += struct.pack("<I", 1)
        wkb += struct.pack("<dd", 13.405, 52.52)
        gpx = from_wkb(wkb, creator="MyApp")
        assert gpx.creator == "MyApp"

    def test_wkb_roundtrip(self) -> None:
        """Test WKB roundtrip conversion for a single point."""
        waypoint = Waypoint(lat=Latitude("52.52"), lon=Longitude("13.405"))
        gpx1 = GPX(wpt=[waypoint])
        wkb = gpx1.to_wkb()
        gpx2 = from_wkb(wkb)
        assert len(gpx2.wpt) == 1
        assert float(gpx2.wpt[0].lat) == pytest.approx(float(gpx1.wpt[0].lat), rel=1e-3)


class TestGPXFileIO:
    """Tests for GPX file reading and writing."""

    def test_read_gpx_function(self, full_gpx_string: str, tmp_path: Path) -> None:
        """Test read_gpx function."""
        temp_file = tmp_path / "input.gpx"
        temp_file.write_text(full_gpx_string)
        gpx = read_gpx(temp_file)
        assert gpx.metadata is not None
        assert len(gpx.wpt) >= 1

    def test_write_gpx_function(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test write_gpx function."""
        temp_file = tmp_path / "output.gpx"
        sample_gpx.write_gpx(temp_file)
        content = temp_file.read_text()
        assert "<?xml" in content
        assert "<gpx" in content


class TestErrorHandling:
    """Tests for error handling in conversion functions."""

    def test_from_geo_interface_unsupported_type(self) -> None:
        """Test that unsupported GeoJSON types raise ValueError."""
        geojson = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
        # Polygon is not directly convertible to GPX elements
        with pytest.raises(ValueError, match="Unsupported GeoJSON type"):
            from_geo_interface(geojson)

    @pytest.mark.parametrize(
        "geojson",
        [
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [4.0, 52.0]},
                        "properties": None,
                    },
                    {
                        "type": "Feature",
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]],
                        },
                        "properties": None,
                    },
                ],
            },
            {
                "type": "GeometryCollection",
                "geometries": [
                    {"type": "MultiPolygon", "coordinates": []},
                ],
            },
        ],
    )
    def test_from_geo_interface_nested_unsupported_type(
        self, geojson: dict[str, Any]
    ) -> None:
        """Test that nested unsupported geometries raise instead of being dropped."""
        with pytest.raises(ValueError, match="Unsupported GeoJSON type"):
            from_geo_interface(geojson)

    @pytest.mark.parametrize(
        "wkt",
        [
            "POLYGON ((0 0, 1 0, 1 1, 0 0))",
            "MULTIPOLYGON (((0 0, 1 0, 1 1, 0 0)))",
            "GEOMETRYCOLLECTION (POINT (4 52), POLYGON ((0 0, 1 0, 1 1, 0 0)))",
        ],
    )
    def test_from_wkt_polygon_raises(self, wkt: str) -> None:
        """Test that WKT polygons raise instead of producing an empty GPX."""
        with pytest.raises(ValueError, match="Unsupported GeoJSON type"):
            from_wkt(wkt)

    def test_from_wkb_polygon_raises(self) -> None:
        """Test that WKB polygons raise instead of producing an empty GPX."""
        wkb = b"\x01" + struct.pack("<III", 3, 1, 4)
        wkb += struct.pack("<8d", 0, 0, 1, 0, 1, 1, 0, 0)
        with pytest.raises(ValueError, match="Unsupported GeoJSON type"):
            from_wkb(wkb)

    def test_from_wkt_invalid_format(self) -> None:
        """Test that invalid WKT raises ValueError."""
        with pytest.raises(ValueError, match="Invalid WKT"):
            from_wkt("INVALID GEOMETRY")

    def test_from_wkb_invalid_byte_order(self) -> None:
        """Test that invalid WKB byte order raises ValueError."""
        wkb = b"\x02"  # Invalid byte order marker
        with pytest.raises(ValueError, match="Invalid WKB byte order"):
            from_wkb(wkb)

    def test_from_wkb_unexpected_end(self) -> None:
        """Test that truncated WKB raises ValueError."""
        wkb = b"\x01"  # Only byte order, no geometry type
        with pytest.raises(ValueError, match="unexpected end of data"):
            from_wkb(wkb)

    def test_from_wkb_rejects_trailing_data(self) -> None:
        wkb = b"\x01" + struct.pack("<I", 1) + struct.pack("<dd", 4.0, 52.0)

        with pytest.raises(ValueError, match="trailing data"):
            from_wkb(wkb + b"junk")

    @pytest.mark.parametrize(
        "wkb",
        [
            b"\x01\x01\x00",  # Truncated geometry type
            b"\x01" + struct.pack("<I", 1) + struct.pack("<d", 4.0),  # Missing y
            b"\x01" + struct.pack("<II", 2, 3) + struct.pack("<dd", 4.0, 52.0),
        ],
    )
    def test_from_wkb_truncated_raises_value_error(self, wkb: bytes) -> None:
        """Test that truncated WKB raises ValueError (not struct.error)."""
        with pytest.raises(ValueError, match="unexpected end of data"):
            from_wkb(wkb)

    def test_from_wkt_point_empty(self) -> None:
        """Test that an empty WKT point produces no waypoint."""
        assert from_wkt("POINT EMPTY").wpt == []

    @pytest.mark.parametrize("wkt", ["POINT (4)", "LINESTRING (4 52, 5)"])
    def test_from_wkt_incomplete_coordinate_raises_value_error(self, wkt: str) -> None:
        """Test that coordinates with fewer than 2 values raise ValueError."""
        with pytest.raises(ValueError, match="Invalid WKT coordinate"):
            from_wkt(wkt)

    @pytest.mark.parametrize(
        "wkt",
        [
            "POINT Z (4 52)",
            "POINT Z (4 52 20 90)",
            "POINT M (4 52)",
            "POINT M (4 52 90 100)",
            "POINT ZM (4 52 20)",
            "POINT ZM (4 52 20 90 100)",
            "POINT (4 52 20 90 100)",
            "LINESTRING Z (4 52 20, 5 53)",
        ],
    )
    def test_from_wkt_rejects_incorrect_dimensional_arity(self, wkt: str) -> None:
        """Declared dimensions require exact ordinate counts."""
        with pytest.raises(ValueError, match="Invalid WKT coordinate"):
            from_wkt(wkt)

    def test_from_wkt_zm_roundtrip_preserves_elevation(self) -> None:
        """ZM input keeps Z through the GPX WKT round trip and drops only M."""
        gpx = from_wkt("POINT ZM (4 52 20 90)")
        assert gpx.wpt[0].ele == Decimal(20)

        roundtripped = from_wkt(gpx.to_wkt())

        assert roundtripped.wpt[0].ele == Decimal(20)

    def test_from_geo_interface_incomplete_position_raises_value_error(self) -> None:
        """Test that GeoJSON positions with fewer than 2 values raise ValueError."""
        with pytest.raises(ValueError, match="Invalid position"):
            from_geo_interface({"type": "LineString", "coordinates": [[4.0]]})

    def test_from_wkt_unsupported_geometry_type(self) -> None:
        """Test that unsupported WKT geometry types raise ValueError."""
        with pytest.raises(ValueError, match="Unsupported WKT geometry type"):
            from_wkt("CIRCULARSTRING (0 0, 1 1, 2 0)")

    def test_from_wkb_unsupported_geometry_type(self) -> None:
        """Test that unsupported WKB geometry types raise ValueError."""
        # Build WKB with unsupported geometry type (e.g., type 99)
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 99)  # Unsupported type
        with pytest.raises(ValueError, match="Unsupported WKB geometry type"):
            from_wkb(wkb)


class TestGeoJSONEdgeCases:
    """Tests for edge cases in GeoJSON conversion."""

    def test_from_geo_interface_with_geo_interface_protocol(self) -> None:
        """Test converting object with __geo_interface__ protocol."""

        class MockGeometry:
            """Mock geometry object with __geo_interface__."""

            @property
            def __geo_interface__(self) -> dict[str, Any]:
                """Return GeoJSON representation."""
                return {"type": "Point", "coordinates": [13.405, 52.52]}

        mock_geom = MockGeometry()
        gpx = from_geo_interface(mock_geom)
        assert len(gpx.wpt) == 1

    def test_from_geo_interface_feature(self) -> None:
        """Test converting single GeoJSON Feature to GPX."""
        feature = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [13.405, 52.52, 34.5]},
            "properties": {"name": "Test Point", "desc": "A test point"},
        }
        gpx = from_geo_interface(feature)
        assert len(gpx.wpt) == 1
        assert gpx.wpt[0].name == "Test Point"
        assert gpx.wpt[0].desc == "A test point"

    def test_from_geo_interface_null_properties_are_omitted(self) -> None:
        """Test that null Feature properties are not turned into 'None' strings."""
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [4.9, 52.3]},
                    "properties": {
                        "name": None,
                        "desc": None,
                        "cmt": None,
                        "sym": None,
                        "type": None,
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[4.9, 52.3], [5.0, 52.4]],
                    },
                    "properties": {
                        "name": None,
                        "desc": None,
                        "cmt": None,
                        "type": None,
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "MultiLineString",
                        "coordinates": [[[4.9, 52.3], [5.0, 52.4]]],
                    },
                    "properties": {
                        "name": None,
                        "desc": None,
                        "cmt": None,
                        "type": None,
                    },
                },
            ],
        }
        gpx = from_geo_interface(fc)
        assert gpx.wpt[0].name is None
        assert gpx.wpt[0].desc is None
        assert gpx.wpt[0].cmt is None
        assert gpx.wpt[0].sym is None
        assert gpx.wpt[0].type is None
        assert gpx.rte[0].name is None
        assert gpx.rte[0].desc is None
        assert gpx.trk[0].name is None
        assert gpx.trk[0].desc is None

    def test_from_geo_interface_keeps_non_null_properties_beside_null_ones(
        self,
    ) -> None:
        """Test that non-null properties still convert when sibling values are null."""
        feature = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [4.9, 52.3]},
            "properties": {"name": "Kept", "desc": None, "sym": "Flag"},
        }
        gpx = from_geo_interface(feature)
        assert gpx.wpt[0].name == "Kept"
        assert gpx.wpt[0].desc is None
        assert gpx.wpt[0].sym == "Flag"

    def test_from_geo_interface_geometry_collection(self) -> None:
        """Test converting GeoJSON GeometryCollection to GPX."""
        gc = {
            "type": "GeometryCollection",
            "geometries": [
                {"type": "Point", "coordinates": [13.405, 52.52]},
                {
                    "type": "LineString",
                    "coordinates": [[13.405, 52.52], [13.415, 52.53]],
                },
                {
                    "type": "MultiPoint",
                    "coordinates": [[13.405, 52.52], [13.415, 52.53]],
                },
            ],
        }
        gpx = from_geo_interface(gc)
        assert len(gpx.wpt) == 3  # 1 Point + 2 from MultiPoint
        assert len(gpx.rte) == 1

    def test_from_geo_interface_nested_geometry_collection(self) -> None:
        """Test converting nested GeometryCollection."""
        gc = {
            "type": "GeometryCollection",
            "geometries": [
                {"type": "Point", "coordinates": [13.405, 52.52]},
                {
                    "type": "GeometryCollection",
                    "geometries": [
                        {"type": "Point", "coordinates": [13.415, 52.53]},
                    ],
                },
            ],
        }
        gpx = from_geo_interface(gc)
        assert len(gpx.wpt) == 2

    def test_from_geo_interface_with_properties(self) -> None:
        """Test GeoJSON with all property types (name, desc, cmt, sym, type)."""
        feature = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [13.405, 52.52, 34.5]},
            "properties": {
                "name": "Test",
                "desc": "Description",
                "cmt": "Comment",
                "sym": "Symbol",
                "type": "TypeValue",
            },
        }
        gpx = from_geo_interface(feature)
        assert gpx.wpt[0].name == "Test"
        assert gpx.wpt[0].desc == "Description"
        assert gpx.wpt[0].cmt == "Comment"
        assert gpx.wpt[0].sym == "Symbol"
        assert gpx.wpt[0].type == "TypeValue"

    def test_from_geo_interface_route_with_properties(self) -> None:
        """Test GeoJSON LineString with properties for route."""
        feature = {
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [[13.405, 52.52], [13.415, 52.53]],
            },
            "properties": {
                "name": "Route Name",
                "desc": "Route Description",
                "cmt": "Route Comment",
                "type": "Route Type",
            },
        }
        gpx = from_geo_interface(feature)
        assert gpx.rte[0].name == "Route Name"
        assert gpx.rte[0].desc == "Route Description"
        assert gpx.rte[0].cmt == "Route Comment"
        assert gpx.rte[0].type == "Route Type"

    def test_from_geo_interface_track_with_properties(self) -> None:
        """Test GeoJSON MultiLineString with properties for track."""
        feature = {
            "type": "Feature",
            "geometry": {
                "type": "MultiLineString",
                "coordinates": [[[13.405, 52.52], [13.406, 52.521]]],
            },
            "properties": {
                "name": "Track Name",
                "desc": "Track Description",
                "cmt": "Track Comment",
                "type": "Track Type",
            },
        }
        gpx = from_geo_interface(feature)
        assert gpx.trk[0].name == "Track Name"
        assert gpx.trk[0].desc == "Track Description"
        assert gpx.trk[0].cmt == "Track Comment"
        assert gpx.trk[0].type == "Track Type"


class TestWKBEdgeCases:
    """Tests for edge cases in WKB conversion."""

    def test_from_wkb_geometrycollection(self) -> None:
        """Test parsing WKB GeometryCollection."""
        wkb = b"\x01"  # Little endian
        wkb += struct.pack("<I", 7)  # GeometryCollection type
        wkb += struct.pack("<I", 2)  # Number of geometries

        # First geometry: Point
        wkb += b"\x01"
        wkb += struct.pack("<I", 1)  # Point type
        wkb += struct.pack("<dd", 13.405, 52.52)

        # Second geometry: LineString
        wkb += b"\x01"
        wkb += struct.pack("<I", 2)  # LineString type
        wkb += struct.pack("<I", 2)  # Number of points
        wkb += struct.pack("<dd", 13.405, 52.52)
        wkb += struct.pack("<dd", 13.415, 52.53)

        gpx = from_wkb(wkb)
        assert len(gpx.wpt) == 1
        assert len(gpx.rte) == 1

    @pytest.mark.parametrize(
        ("geom_type", "dimensions", "expected_ele"),
        [
            (2002, 3, None),  # ISO LineString M
            (3002, 4, Decimal("10.0")),  # ISO LineString ZM
            (2 | 0x40000000, 3, None),  # EWKB LineString M
            (2 | 0x80000000 | 0x40000000, 4, Decimal("10.0")),  # EWKB LineString ZM
        ],
    )
    def test_from_wkb_drops_m_values(
        self, geom_type: int, dimensions: int, expected_ele: Decimal | None
    ) -> None:
        """Test that M values are skipped without misaligning later coordinates."""
        points = [(4.0, 52.0, 10.0, 1.0), (4.1, 52.1, 10.0, 2.0)]
        wkb = b"\x01" + struct.pack("<II", geom_type, len(points))
        for x, y, z, m in points:
            values = (x, y, z, m) if dimensions == 4 else (x, y, m)
            wkb += struct.pack(f"<{dimensions}d", *values)

        rtept = from_wkb(wkb).rte[0].rtept
        assert [(p.lon, p.lat, p.ele) for p in rtept] == [
            (Decimal("4.0"), Decimal("52.0"), expected_ele),
            (Decimal("4.1"), Decimal("52.1"), expected_ele),
        ]

    def test_from_ewkb_with_srid(self) -> None:
        """Test that the SRID of an EWKB geometry is skipped."""
        wkb = b"\x01" + struct.pack("<II", 1 | 0x80000000 | 0x20000000, 4326)
        wkb += struct.pack("<ddd", 4.0, 52.0, 10.0)

        waypoint = from_wkb(wkb).wpt[0]
        assert (waypoint.lon, waypoint.lat, waypoint.ele) == (
            Decimal("4.0"),
            Decimal("52.0"),
            Decimal("10.0"),
        )

    def test_from_wkb_invalid_dimension_flags(self) -> None:
        """Test that an unknown ISO dimension flag raises ValueError."""
        wkb = b"\x01" + struct.pack("<I", 4001) + struct.pack("<dd", 4.0, 52.0)
        with pytest.raises(ValueError, match="Unsupported WKB geometry type: 4001"):
            from_wkb(wkb)


class TestWKTEdgeCases:
    """Tests for edge cases in WKT conversion."""

    def test_from_wkt_multipoint_nested_format(self) -> None:
        """Test WKT MULTIPOINT with nested parentheses format."""
        wkt = "MULTIPOINT ((13.405 52.52), (13.415 52.53))"
        gpx = from_wkt(wkt)
        assert len(gpx.wpt) == 2

    def test_from_wkt_multipoint_simple_format(self) -> None:
        """Test WKT MULTIPOINT with simple format (no nested parens)."""
        wkt = "MULTIPOINT (13.405 52.52, 13.415 52.53)"
        gpx = from_wkt(wkt)
        assert len(gpx.wpt) == 2

    @pytest.mark.parametrize(
        "wkt",
        [
            "MULTIPOINT ((13.405 52.52), EMPTY)",
            "MULTIPOINT (EMPTY, (13.405 52.52))",
            "MULTIPOINT (13.405 52.52, EMPTY)",
            "MULTIPOINT (EMPTY, 13.405 52.52)",
        ],
    )
    def test_from_wkt_multipoint_skips_empty_members(self, wkt: str) -> None:
        """Test WKT MULTIPOINT skips EMPTY members in any position."""
        gpx = from_wkt(wkt)
        assert len(gpx.wpt) == 1
        assert float(gpx.wpt[0].lon) == pytest.approx(13.405, rel=1e-3)
        assert float(gpx.wpt[0].lat) == pytest.approx(52.52, rel=1e-3)

    @pytest.mark.parametrize(
        "wkt",
        [
            "MULTIPOINT M (1 2 3),()",
            "MULTIPOINT ((1 2), (EMPTY))",
            "MULTIPOINT (1 2, (3 4))",
            "MULTIPOINT ((1 2), 3 4)",
            "MULTIPOINT (1 2),()",
            "MULTIPOINT (1 2))",
            "MULTIPOINT ((1 2)",
            "MULTIPOINT (1 2)(",
            "MULTIPOINT (1 2), (3 4) junk",
            "MULTIPOINT (1 2)) trailing",
            "MULTIPOINT (1 2)),((3 4)",
            "MULTILINESTRING ((1 2, 3 4)), ()",
            "POINT (1 2))",
            "POINT (1 2) trailing",
            "LINESTRING (1 2, 3 4))",
            "MULTIPOINT M (1 2 nope)",
        ],
    )
    def test_from_wkt_rejects_malformed_parens_and_members(self, wkt: str) -> None:
        """Malformed outer parentheses or member boundaries raise ValueError."""
        with pytest.raises(ValueError, match="Invalid WKT"):
            from_wkt(wkt)

    def test_from_wkt_geometrycollection_complex(self) -> None:
        """Test WKT GEOMETRYCOLLECTION with multiple geometries."""
        wkt = "GEOMETRYCOLLECTION (POINT (13.405 52.52), LINESTRING (13.405 52.52, 13.415 52.53))"
        gpx = from_wkt(wkt)
        assert len(gpx.wpt) == 1
        assert len(gpx.rte) == 1


class TestDetectFormat:
    """Tests for the detect_format function."""

    def test_detect_format_gpx(self) -> None:
        """Test format detection for GPX."""
        assert detect_format(Path("file.gpx")) == "gpx"

    def test_detect_format_geojson(self) -> None:
        """Test format detection for GeoJSON."""
        assert detect_format(Path("file.geojson")) == "geojson"
        assert detect_format(Path("file.json")) == "geojson"

    def test_detect_format_kml(self) -> None:
        """Test format detection for KML."""
        assert detect_format(Path("file.kml")) == "kml"

    def test_detect_format_unknown(self) -> None:
        """Test format detection for unknown extension."""
        assert detect_format(Path("file.xyz")) is None

    def test_detect_format_accepts_strings(self) -> None:
        """Test format detection with a string path."""
        assert detect_format("file.GPX") == "gpx"


class TestConvertFile:
    """Tests for the convert_file function."""

    def test_convert_gpx_to_geojson(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test converting GPX to GeoJSON."""
        output_file = tmp_path / "output.geojson"
        formats = convert_file(sample_gpx_file, output_file)
        assert formats == ("gpx", "geojson")
        data = json.loads(output_file.read_text())
        assert data["type"] == "FeatureCollection"

    def test_convert_gpx_to_kml(self, sample_gpx_file: Path, tmp_path: Path) -> None:
        """Test converting GPX to KML."""
        output_file = tmp_path / "output.kml"
        formats = convert_file(sample_gpx_file, output_file)
        assert formats == ("gpx", "kml")
        assert "<kml" in output_file.read_text()

    def test_convert_geojson_to_gpx(self, sample_gpx: GPX, tmp_path: Path) -> None:
        """Test converting GeoJSON to GPX."""
        input_file = tmp_path / "input.geojson"
        output_file = tmp_path / "output.gpx"

        sample_gpx.write_geojson(input_file)

        formats = convert_file(input_file, output_file)
        assert formats == ("geojson", "gpx")
        gpx = read_gpx(output_file)
        assert len(gpx.wpt) >= 1

    def test_convert_with_explicit_formats(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """Test converting with explicitly given formats."""
        output_file = tmp_path / "output.json"
        formats = convert_file(
            sample_gpx_file, output_file, input_format="gpx", output_format="geojson"
        )
        assert formats == ("gpx", "geojson")

    def test_convert_undetectable_input_format(self, tmp_path: Path) -> None:
        """An undetectable input format raises a ValueError."""
        with pytest.raises(ValueError, match="Could not detect input format"):
            convert_file(tmp_path / "input.xyz", tmp_path / "output.gpx")

    def test_convert_undetectable_output_format(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """An undetectable output format raises a ValueError."""
        with pytest.raises(ValueError, match="Could not detect output format"):
            convert_file(sample_gpx_file, tmp_path / "output.xyz")

    def test_convert_unsupported_input_format(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """An unsupported input format raises a ValueError."""
        with pytest.raises(ValueError, match="Unsupported input format"):
            convert_file(sample_gpx_file, tmp_path / "output.gpx", input_format="csv")

    def test_convert_unsupported_output_format(
        self, sample_gpx_file: Path, tmp_path: Path
    ) -> None:
        """An unsupported output format raises a ValueError."""
        with pytest.raises(ValueError, match="Unsupported output format"):
            convert_file(sample_gpx_file, tmp_path / "output.gpx", output_format="csv")
