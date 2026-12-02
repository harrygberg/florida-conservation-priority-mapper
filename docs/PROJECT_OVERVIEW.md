# Project overview

## Purpose

The Florida Conservation Priority Mapper is a screening workflow for exploring parcels that may have conservation value. The intended product combines parcels with environmental and conservation datasets, derives parcel-level indicators, and produces documented priority scores for review. A score is a planning aid; it does not determine legal protection, acquisition feasibility, or an owner's willingness to sell.

## Workflow

1. **Choose an area of interest (AOI).** Supply a polygon file or a small WGS84 bounding box. County boundaries are the intended unit for statewide runs.
2. **Fetch source layers.** Query statewide parcels, DEP land cover, DEP hydrography, and FNAI managed conservation lands for that AOI.
3. **Prepare and analyze.** The current processing step repairs geometries, reprojects data, and measures parcel overlap with conservation lands.
4. **Develop indicators and scores.** Measure parcel-level environmental characteristics, make indicators comparable, and combine them using documented weights. The indicator set and its weights are still under review.
5. **Explore results.** The pipeline exports the scored layer to `viewer/data/<region>.geojson`, and a static browser viewer displays it. Weights can be moved on screen; see [SCORING.md](SCORING.md) for why that does not need a pipeline run.

ArcGIS layers are queried using the AOI envelope; returned features are then filtered locally against the exact AOI. Complete features that intersect the AOI are retained, not clipped at its boundary. Fetch outputs use EPSG:4326 for interchange; analysis should use an appropriate projected CRS.

## Current implementation

- `src/florida_mapper/fetch.py` is the source-fetch command-line entry point.
- `src/florida_mapper/aoi.py` reads an AOI polygon file or validates a WGS84 bounding box.
- `src/florida_mapper/sources/` contains adapters for parcels, land cover, hydrography, and FNAI conservation lands; `arcgis.py` contains the shared ArcGIS query helper.
- The fetch command writes AOI-specific GeoPackages and metadata under `data/raw/fetched/<region>/`.
- The FNAI FLMA source is published as a versioned statewide ZIP. The archive is cached under `data/raw/fetched/_source_cache/`; its complete features are extracted and locally filtered for the AOI buffered by 20 km. Parcel selection remains on the original AOI.
- ArcGIS layers are queried again every time the fetch command runs. There is not yet a freshness check for existing AOI outputs. A cache check and a `--force` refresh option are planned.
- `src/florida_mapper/__main__.py` parses processing options, calls `prepare_parcels`, writes the output GeoPackage, and prints summary counts. The geometry repair, reprojection, and parcel/conservation overlap calculations are in `processing.py`.
- `src/florida_mapper/indicators.py` measures parcel-level land cover, surface water, conservation adjacency, area and land value, and applies use-code and area eligibility rules.
- `src/florida_mapper/scoring.py` standardizes indicators, applies configurable weights from `config/indicators.toml`, and writes a composite score with per-indicator contributions. See [SCORING.md](SCORING.md).
- `src/florida_mapper/preflight.py` checks source reachability, requested fields, per-AOI feature counts and output capacity before a fetch begins.
- `src/florida_mapper/pipeline.py` runs preflight, fetch, preparation, scoring and export as one command, stopping at the first stage that cannot supply the next.
- `src/florida_mapper/export_viewer.py` writes the viewer's GeoJSON, plus a standalone `viewer/<region>.html` with the data inlined for use without a server. The pipeline's export stage calls the same writer, so the two files always come from one payload. Parcel identity in the export is `analysis_row_id`, which is unique within a run; `PARCEL_ID` is not, and is carried only as a label.
- `src/florida_mapper/server.py` serves `viewer/` on `127.0.0.1:8000`. FastAPI is an optional extra that adds a small JSON API; without it the same command falls back to `http.server`. The server does not score, and a test asserts it imports nothing from the scoring modules.
- `viewer/` is the frontend: hand-written `index.html`, `style.css` and `app.js`, with MapLibre GL vendored under `viewer/vendor/` so an unreachable CDN cannot break it. It re-weights indicators in the browser and is indicator-agnostic, building its panels from whatever `std_*` columns the export carries. The pipeline standardises every measurable indicator whatever its weight, and the export carries every preset and the standardisation method, so the viewer switches presets live; it lists the top 25 parcels and pins the selected parcel's breakdown above them.
- No county-boundary dataset is included. Supply one yourself for a county run, or use a bbox for a small test. Raw downloads and generated outputs are ignored by Git.

## Command-line entry points

Run these from the repository root after `uv sync`.

### Fetch source data for a small test AOI

```bash
uv run python -m florida_mapper.fetch \
  --bbox -82.38 28.07 -82.36 28.08 \
  --region tampa_test \
  --sources all
```

BBox values are four numeric coordinates in this order: west longitude, south latitude, east longitude, north latitude. For a county, replace `--bbox ...` with `--aoi-file path/to/county_boundaries.gpkg --aoi-layer counties`.

### Process parcel/conservation overlap

```bash
uv run python -m florida_mapper \
  --parcels data/raw/fetched/tampa_test/parcels.gpkg \
  --parcel-id-column PARCEL_ID \
  --protected data/raw/fetched/tampa_test/fnai_flma.gpkg \
  --protected-layer fnai_flma \
  --target-crs EPSG:6439 \
  --output data/processed/tampa_test_parcel_review.gpkg
```

`EPSG:6439` is the projected CRS used for the existing Tampa workflow. Choose a suitable projected CRS for other regions before calculating area.

### Open the viewer

```bash
uv run --no-sync python -m florida_mapper.server
```

Serves `viewer/` on `http://127.0.0.1:8000/` and opens a browser. Needs nothing beyond the
standard library; `uv sync --extra api` adds the JSON API. `viewer/<region>.html` can also be
opened directly, with no server at all; every pipeline run rebuilds it alongside the GeoJSON.

The viewer displays an export; it does not select or fetch an area of interest itself.

## Next steps

1. Add source freshness checks keyed by source version/update marker and AOI, plus an explicit force-refresh option.
2. Select/document a county-boundary source and automate county-by-county statewide runs with clear recovery from partial failures.
3. ~~Split spatial preparation from indicator calculations and add a pipeline module to coordinate stages.~~ Done: `indicators.py` is separate from `processing.py`, coordinated by `pipeline.py`.
4. ~~Define land-cover and hydrology indicators, classification crosswalks, missing-data handling, and measurement units.~~ Done for FLUCCS level 1 and FHD areas; a level-2/3 crosswalk and flowline measures remain.
5. ~~Document indicator direction and standardization, then implement configurable weights.~~ Done: see [SCORING.md](SCORING.md) and `config/indicators.toml`.
6. ~~Expand the dashboard to explore fetched inputs and scored outputs while keeping analysis calculations outside the UI.~~ Done: the browser viewer shows priority scores, classes and per-indicator contributions, and re-weights live. Standardisation stays in the pipeline.
7. Confirm the default eligibility rules and set an area floor; the defaults in `config/indicators.toml` are a starting point for review.
8. Validate weight sensitivity, and compare rankings against an external benchmark such as Florida Forever once a candidate set is large enough.

## Known issues

Recorded 2026-12-02, at commit `d30334b` (the `expand_and_connect` preset); updated the same day after the demo preparation.

### Failing tests

- ~~`tests/test_indicators.py::test_partial_coverage_is_used_when_the_threshold_allows_it` expected wetlands to count as natural cover.~~ Fixed: it now expects 0.0, matching `d30334b`'s deliberate split.
- ~~`tests/test_scoring.py::test_brief_extracts_the_innermost_cause` caught a real regression in `_brief`.~~ Fixed: `_brief` looked for `Caused by:` with a colon, which requests never writes. It now reads the nested constructor messages after `Caused by` and keeps the innermost, while keeping Harrison's HTTPError and ArcGIS-retry handling. Tests cover the proxy case, a DNS failure that quotes the hostname, and an ArcGIS error body.

The suite now passes: 82 passed, 2 skipped (the two Node tests).

### Generated outputs on the development machine

~~The Hillsborough River outputs predated `d30334b`.~~ Refreshed on 2026-12-02 with the two commands under "Refresh the data" in the README: 50 conservation features; 1,538 parcels, 1,074 eligible and scored on five weighted indicators with `--preset expand_and_connect` (215 / 322 / 537). Surface water is standardised too, at weight 0. The pipeline's scores equal `score_parcels` at the preset's weights exactly. In a browser, the viewer's scoring matched `score_parcels` for both presets and four custom weight sets: max score difference 0, zero class mismatches, 215 / 322 / 537 each time.

### Open findings from the 2026-12-01 audit (not fixed)

- Surface water has no coverage column: a parcel no FHD feature reaches records 0, which reads as measured "no water". Every preset still weights it 0, but the viewer now offers it as a slider (at "off"), so a user can weight it on screen and this caveat then applies.
- `score_weight_coverage` counts only the indicators that survived the run. An indicator dropped whole -- for example connectivity when no conservation land lies within 20 km, now a valid empty result -- still leaves every parcel at 100% coverage.
- A failed fetch leaves the previous extract for that region in place, and the pipeline uses it.
- Preflight approximates: it estimates requests at `maxRecordCount` though the fetch batches at 500 (reports 1 request, makes 4), and counts features by envelope (1,654 parcels counted, 1,538 kept; the 116 lie 0.7-84 m outside the AOI). Its `--output-root` default is relative to the working directory. (~~Its module docstring's second sentence~~ is fixed.)
- ~~The pipeline does not run `score.py`'s warning for an indicator with one value, and with every weight at zero it reports "No configured indicator could be measured".~~ Fixed: both commands share the warning, and an all-zero configuration says so by name.
- ~~Viewer text: the summary always said "percentile standardisation"; the measured-only note read "is measured but carry"; "Reset to the selected preset" showed even when no preset was used; an eligible parcel whose measured indicators are all weighted zero rendered as "Failed eligibility".~~ Fixed: the method comes from the export; the note now names indicators with no values in the area with correct agreement; Reset appears only for custom weights and names the preset it returns to; such parcels show as "Not scored at these weights". Also fixed: sliders were rebuilt on every input event, which could drop a drag part-way.
- `indicators_scored` now counts only indicators with a positive weight (the pipeline passes weight-0 ones for the viewer). Scores, contributions and coverage are unchanged.
- The export's `measured_only` key is now `unavailable` (configured indicators with no values in this run). The viewer still reads the old key from older exports.
- `tests/test_server.py`'s no-scoring guard checks imports from `scoring`, `indicators` and `processing`, not `score` or `export_viewer`.
- `processing.py` has two pre-existing ruff findings (I001, UP035), left alone deliberately.
- Node.js is not installed on the development machine, so the viewer-agreement tests skip there; the agreement was checked in a browser instead. `viewer/verify_scoring.mjs` (now takes an optional weights file) and `viewer/render_check.mjs` (now checks 25 rows, the preset buttons, and selecting and clearing a parcel) were updated for the new viewer but have not been run under Node.

### Decisions for the subject-matter lead

- The eligibility use codes and area floor. `min_acres` is 0, and 981 of 1,074 eligible parcels in the test AOI are under 5 acres; 123 of the 215 High parcels are. Because size is standardised by percentile, a quarter-acre lot outranks most of that pool on size (0.57 at 0.2 acres, 0.88 at 0.5, 1.00 at 650), so raising the size weight lifts small lots' scores. Options and figures are in SCORING.md, "Observed behaviour, refreshed run": an area floor, `robust_minmax`, or a log scale for size (the last needs a per-indicator method in `scoring.py`).
- `surface_water`: its direction, which FHD layer (5, 6 or 4), and a missing-data rule before it is weighted.
- Developed parcels outscoring agricultural ones (see SCORING.md); `lc_developed_ratio` with `direction = "lower"` is a candidate.
- The `land_cost` comment in `config/indicators.toml` says the default parcel fetch does not request `LND_VAL`; the pipeline does, and the preset weights it. The viewer's Default button uses `indicators.toml`'s weights, so it shows land cost at 0.
- The "Observed behaviour, first real run" figures in SCORING.md predate the wetland change; "Observed behaviour, refreshed run" has the current figures.
- In the test AOI, Default and Expand and Connect select the same top 25 parcels in a different order (178 parcels change class). Whether the preset should separate more sharply is a weighting question.
- Everything has been validated on one AOI.

