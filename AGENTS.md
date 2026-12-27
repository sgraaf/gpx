# AGENTS.md

This file provides guidance to Pi / OpenCode / Claude Code / OpenAI Codex / Gemini CLI or similar when working with code in this repository.

## Project shape

`gpx` is a zero-runtime-dependency, pure-Python 3.11+ library and CLI for reading, writing, validating, editing, and converting GPX 1.1 data. Source lives in `src/gpx/`; public API imports are re-exported from `src/gpx/__init__.py`. Build settings, dependency groups, and tool configuration are in `pyproject.toml`.

Use `uv` for environment and command management. Do not edit `uv.lock` manually.

## Commands

### Setup

```shell
uv sync --dev
uv run prek install
```

Use `uv sync --group tests` for only the test dependencies, or `--group docs` / `--group typing` for those individual groups.

### Tests

```shell
uv run pytest                                      # full suite
uv run pytest tests/test_gpx.py                   # one file
uv run pytest tests/test_gpx.py::TestGPXParsing::test_parse_minimal_gpx  # one test
uv run pytest tests/smoke_test.py                 # package smoke tests
```

Tests are organized by source module. Shared objects and XML files are in `tests/conftest.py` and `tests/fixtures/{valid,invalid,warnings}/`.

### Format, lint, and type-check

```shell
uv run ruff format .
uv run ruff check --fix .
uv run prek run --all-files                       # canonical full check
```

The full `prek` run also checks formatting, all configured type checkers (`ty`, `pyrefly`, `mypy`, `pyright`, and `zuban`), spelling, generated CLI docs, and structured files. Type-checker scopes differ and are configured in `pyproject.toml`; use the full hook run rather than assuming every checker targets `src/`. CI runs these hooks and the tests on Python 3.11–3.15.

### Build, docs, and CLI

```shell
uv build                                          # wheel and source distribution
uv run --isolated --no-project --with dist/*.whl --with pytest pytest tests/smoke_test.py
uv run sphinx-build docs docs/_build/html         # documentation
uv run cog -r docs/cli.md                         # after changing CLI help
uv run gpx --help                                 # local CLI
uv run python -m gpx --help                       # equivalent module entry point
```

The isolated smoke-test command is also used by the publish workflow to test the built wheel; the workflow repeats it for the source distribution.

## Architecture and cross-file invariants

### Dataclass models drive XML and GeoJSON mapping

- `base.py` provides `GPXModel` XML parsing/serialization and `GeoGPXModel` for models implementing `__geo_interface__`. GPX elements are slotted dataclasses in their respective model modules.
- `utils.py` caches dataclass field specs and uses annotations to drive both XML and GeoJSON property conversion: non-optional fields are XML attributes, `| None` fields are optional child elements, and lists are repeated child elements. Dataclass field order is also XML serialization order.
- Consequently, changing a field annotation can change the wire format, not just its Python type. Preserve the GPX tag names and schema order, and update round-trip tests when changing this mapping.

### Parsing, validation, and serialization are separate paths

- File input and format dispatch are in `io.py`; inbound XML-string, GeoJSON, WKT, and WKB conversion is in `convert.py`. Outbound GPX/GeoJSON/KML/WKT/WKB writers are on `GPX` in `gpx.py`; geographic models expose `__geo_interface__`.
- `convert.from_string()` optionally validates, extracts root namespace declarations before ElementTree discards prefix information, parses through `GPX.from_xml()`, and stores the namespace map on the resulting `GPX`. Serialization flows through `build_to_xml()` in `utils.py`.
- `validation.py` deliberately validates the raw XML tree before and independently of dataclass parsing; lenient parsing cannot detect unknown elements, duplicates, or ordering problems. Its declarative `SCHEMA` separately encodes GPX attributes, child order, and cardinality.
- When adding or changing a GPX element, update both its dataclass model and `validation.SCHEMA`, plus the appropriate valid/invalid/warnings fixtures. Strict parsing enters through `read_gpx()` / `from_string()` and the CLI; do not implement validation solely in the lenient model parser.
- Extensions remain raw ElementTree elements. Namespace prefixes, encoded XML input, and extension round-trips are compatibility-sensitive and have dedicated tests.

### Geometry and statistics have host-specific semantics

- `waypoint.py` implements point calculations, including haversine distance. `mixins.py` implements shared statistics over a flattened `_points` property and GeoJSON LineString construction.
- `Track`, `Route`, and `TrackSegment` do not share iteration semantics: tracks iterate segments, while routes and segments iterate points. `Track` overrides several statistics so distance, duration, speed, and elevation profiles do not accidentally cross segment gaps.
- Geometry-related changes commonly affect `base.py`, `mixins.py`, the host model, and `utils.py`; verify them with `tests/test_statistics.py` and `tests/test_io_convert.py`, not only model tests.

### Operations are pure, but not deep copies

`operations.py` contains the public editing/merging API used by the CLI. Operations return new `GPX` instances and new changed containers via `dataclasses.replace()`, but unchanged points, routes, tracks, and extensions may be shared with the input. Do not mutate those shared objects in place. Operations that drop or move points must keep existing metadata bounds synchronized through `_refresh_bounds()`.

`cli.py` is the argparse layer and delegates substantive work to `operations.py`, `io.py`, and `validation.py`. Keep new editing behavior in the public operation rather than only in a CLI handler, and export new public API from `__init__.py`.

## Project-specific change checklist

- Add or update tests in the corresponding `tests/test_*.py` module for behavioral changes; use the existing fixture directories for XML cases.
- Update `README.md` and `CHANGELOG.md` under `[Unreleased]` for user-facing changes. Marked sections of `README.md` are included into `docs/index.md`, `docs/installation.md`, and `docs/usage.md`; edit the marked source rather than maintaining duplicate copies.
- Add new source modules to `docs/api.md`. After changing CLI arguments or help, regenerate `docs/cli.md` with cog.
- Runtime code must remain standard-library-only. Coordinates use WGS84 and `Decimal`-based custom types where applicable; distances/elevations are metres, speeds are metres/second, and timestamps use ISO 8601 with UTC expected.
- Follow the existing fully typed style, Google-style docstrings, and Ruff configuration (`select = ["ALL"]`).
