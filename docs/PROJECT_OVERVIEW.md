# Project overview

## Purpose

The Florida Conservation Priority Mapper is a screening workflow for exploring parcels that may have conservation value. The intended product combines parcels with environmental and conservation datasets, derives parcel-level indicators, and produces documented priority scores for review. A score is a planning aid; it does not determine legal protection, acquisition feasibility, or an owner's willingness to sell.

## Workflow

1. **Choose an area of interest (AOI).** Supply a polygon file or a small WGS84 bounding box. County boundaries are the intended unit for statewide runs.
2. **Fetch source layers.** Query statewide parcels, DEP land cover, DEP hydrography, and FNAI managed conservation lands for that AOI.
3. **Prepare and analyze.** The current processing step repairs geometries, reprojects data, and measures parcel overlap with conservation lands.
4. **Develop indicators and scores.** Measure parcel-level environmental characteristics, make indicators comparable, and combine them using documented weights. The indicator set and its weights are still under review.
5. **Explore results.** Streamlit displays a processed parcel GeoPackage — review or scored — and can display a fetched FHD hydrography GeoPackage.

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
- `src/florida_mapper/pipeline.py` runs preflight, fetch, preparation and scoring as one command, stopping at the first stage that cannot supply the next.
- `app.py` is a viewer, not a fetch orchestrator. Run the pipeline (or the individual commands), then pick a local GeoPackage from the sidebar list. It discovers what is in `data/processed/` rather than assuming a filename, and reads the scoring columns when the selected layer has them. It is indicator-agnostic: weights, score columns, map popups and the contribution breakdown are built from whatever `std_*` and `contrib_*` columns the layer carries, so changing the indicator set in `config/indicators.toml` needs no change here.
- `app.py` re-weights interactively via `rescore()`, which reapplies weights to the stored standardised values and mirrors `scoring.py`'s aggregation and percentile classification. Weights are a view-level override; the file on disk is unchanged, and the configured defaults still live in `config/indicators.toml`. Re-standardising, and therefore changing an AOI or an indicator definition, still requires a pipeline run.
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

### Launch the dashboard

```bash
uv run streamlit run app.py
```

The sidebar lists the GeoPackages in `data/processed/` (scored first) and an optional fetched FHD GeoPackage, whose default path follows the region of the selected output. The viewer does not select or fetch an AOI itself.

## Next steps

1. Add source freshness checks keyed by source version/update marker and AOI, plus an explicit force-refresh option.
2. Select/document a county-boundary source and automate county-by-county statewide runs with clear recovery from partial failures.
3. ~~Split spatial preparation from indicator calculations and add a pipeline module to coordinate stages.~~ Done: `indicators.py` is separate from `processing.py`, coordinated by `pipeline.py`.
4. ~~Define land-cover and hydrology indicators, classification crosswalks, missing-data handling, and measurement units.~~ Done for FLUCCS level 1 and FHD areas; a level-2/3 crosswalk and flowline measures remain.
5. ~~Document indicator direction and standardization, then implement configurable weights.~~ Done: see [SCORING.md](SCORING.md) and `config/indicators.toml`.
6. ~~Expand the dashboard to explore fetched inputs and scored outputs while keeping analysis calculations outside the UI.~~ Done: the viewer discovers processed outputs and surfaces priority scores, classes and per-indicator contributions; all calculations remain in the pipeline.
7. Confirm the default eligibility rules and set an area floor; the defaults in `config/indicators.toml` are a starting point for review.
8. Validate weight sensitivity, and compare rankings against an external benchmark such as Florida Forever once a candidate set is large enough.

