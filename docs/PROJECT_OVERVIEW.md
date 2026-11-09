# Project overview

## Purpose

The Florida Conservation Priority Mapper is a screening workflow for exploring parcels that may have conservation value. The intended product combines parcels with environmental and conservation datasets, derives parcel-level indicators, and produces documented priority scores for review. A score is a planning aid; it does not determine legal protection, acquisition feasibility, or an owner's willingness to sell.

## Workflow

1. **Choose an area of interest (AOI).** Supply a polygon file or a small WGS84 bounding box. County boundaries are the intended unit for statewide runs.
2. **Fetch source layers.** Query statewide parcels, DEP land cover, DEP hydrography, and FNAI managed conservation lands for that AOI.
3. **Prepare and analyze.** The current processing step repairs geometries, reprojects data, and measures parcel overlap with conservation lands.
4. **Develop indicators and scores.** Planned work will measure parcel-level environmental characteristics, make indicators comparable, and combine them using documented weights.
5. **Explore results.** Streamlit displays a processed parcel-review GeoPackage and can display a fetched FHD hydrography GeoPackage.

ArcGIS layers are queried using the AOI envelope; returned features are then filtered locally against the exact AOI. Complete features that intersect the AOI are retained, not clipped at its boundary. Fetch outputs use EPSG:4326 for interchange; analysis should use an appropriate projected CRS.

## Current implementation

- `src/florida_mapper/fetch.py` is the source-fetch command-line entry point.
- `src/florida_mapper/aoi.py` reads an AOI polygon file or validates a WGS84 bounding box.
- `src/florida_mapper/sources/` contains adapters for parcels, land cover, hydrography, and FNAI conservation lands; `arcgis.py` contains the shared ArcGIS query helper.
- The fetch command writes AOI-specific GeoPackages and metadata under `data/raw/fetched/<region>/`.
- The FNAI FLMA source is published as a versioned statewide ZIP. The archive is cached under `data/raw/fetched/_source_cache/`; its features are extracted and locally filtered for each AOI.
- ArcGIS layers are queried again every time the fetch command runs. There is not yet a freshness check for existing AOI outputs. A cache check and a `--force` refresh option are planned.
- `src/florida_mapper/__main__.py` parses processing options, calls `prepare_parcels`, writes the output GeoPackage, and prints summary counts. The geometry repair, reprojection, and parcel/conservation overlap calculations are in `processing.py`.
- The current analysis only measures conservation-land overlap. Land-cover and hydrology indicators, score standardization, and weights are not implemented.
- `app.py` is a viewer, not a fetch orchestrator. Run fetch and processing commands separately, then select the local GeoPackages in the app.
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

The sidebar accepts a processed parcel-review GeoPackage and an optional fetched FHD GeoPackage. The viewer does not select or fetch an AOI itself.

## Next steps

1. Add source freshness checks keyed by source version/update marker and AOI, plus an explicit force-refresh option.
2. Select/document a county-boundary source and automate county-by-county statewide runs with clear recovery from partial failures.
3. Split spatial preparation from indicator calculations and add a pipeline module to coordinate stages.
4. Define land-cover and hydrology indicators, classification crosswalks, missing-data handling, and measurement units.
5. Document indicator direction and standardization, then implement configurable weights.
6. Expand the dashboard to explore fetched inputs and scored outputs while keeping analysis calculations outside the UI.

