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
- The FNAI FLMA source is published as a versioned statewide ZIP. The archive is cached under `data/raw/fetched/_source_cache/`; its features are extracted and locally filtered for each AOI.
- ArcGIS layers are queried again every time the fetch command runs. There is not yet a freshness check for existing AOI outputs. A cache check and a `--force` refresh option are planned.
- `src/florida_mapper/__main__.py` parses processing options, calls `prepare_parcels`, writes the output GeoPackage, and prints summary counts. The geometry repair, reprojection, and parcel/conservation overlap calculations are in `processing.py`.
- `src/florida_mapper/indicators.py` measures parcel-level land cover, surface water, conservation adjacency, area and land value, and applies use-code and area eligibility rules.
- `src/florida_mapper/scoring.py` standardizes indicators, applies configurable weights from `config/indicators.toml`, and writes a composite score with per-indicator contributions. See [SCORING.md](SCORING.md).
- `src/florida_mapper/preflight.py` checks source reachability, requested fields, per-AOI feature counts and output capacity before a fetch begins.
- `src/florida_mapper/pipeline.py` runs preflight, fetch, preparation, scoring and export as one command, stopping at the first stage that cannot supply the next.
- `src/florida_mapper/export_viewer.py` writes the viewer's GeoJSON, plus a standalone `viewer/<region>.html` with the data inlined for use without a server. Parcel identity in the export is `analysis_row_id`, which is unique within a run; `PARCEL_ID` is not, and is carried only as a label.
- `src/florida_mapper/server.py` serves `viewer/` on `127.0.0.1:8000`. FastAPI is an optional extra that adds a small JSON API; without it the same command falls back to `http.server`. The server does not score, and a test asserts it imports nothing from the scoring modules.
- `viewer/` is the frontend: hand-written `index.html`, `style.css` and `app.js`, with MapLibre GL vendored under `viewer/vendor/` so an unreachable CDN cannot break it. It re-weights indicators in the browser and is indicator-agnostic, building its panels from whatever `std_*` columns the export carries.
- `app.py` is a secondary Streamlit viewer reading the processed GeoPackages directly. It duplicates the browser viewer's re-weighting in Python via `rescore()`. Streamlit renders its own markup, so the page cannot be styled past a point; `viewer/` is the frontend that is maintained.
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
opened directly, with no server at all.

The viewer displays an export; it does not select or fetch an area of interest itself.

## Next steps

1. Add source freshness checks keyed by source version/update marker and AOI, plus an explicit force-refresh option.
2. Select/document a county-boundary source and automate county-by-county statewide runs with clear recovery from partial failures.
3. ~~Split spatial preparation from indicator calculations and add a pipeline module to coordinate stages.~~ Done: `indicators.py` is separate from `processing.py`, coordinated by `pipeline.py`.
4. ~~Define land-cover and hydrology indicators, classification crosswalks, missing-data handling, and measurement units.~~ Done for FLUCCS level 1 and FHD areas; a level-2/3 crosswalk and flowline measures remain.
5. ~~Document indicator direction and standardization, then implement configurable weights.~~ Done: see [SCORING.md](SCORING.md) and `config/indicators.toml`.
6. ~~Expand the dashboard to explore fetched inputs and scored outputs while keeping analysis calculations outside the UI.~~ Done: the browser viewer shows priority scores, classes and per-indicator contributions, and re-weights live. Standardisation stays in the pipeline.
9. Remove the Streamlit viewer (`app.py`) and its dependencies; `viewer/` supersedes it.
7. Confirm the default eligibility rules and set an area floor; the defaults in `config/indicators.toml` are a starting point for review.
8. Validate weight sensitivity, and compare rankings against an external benchmark such as Florida Forever once a candidate set is large enough.

