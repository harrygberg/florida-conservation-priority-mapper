# Florida Conservation Priority Mapper

A reproducible GIS workflow for exploring unprotected Florida parcels with potential conservation value. The first milestone loads a local parcel subset and Florida conservation lands, validates and aligns the layers, flags parcels that overlap conserved lands, and exports a review layer for later scoring.

This project is a planning aid and screening tool. A score is not a recommendation or decision to acquire a conservation easement.

## Getting started

Requirements: Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
```

The raw source files belong under `data/raw/`; generated layers belong under `data/processed/`. Both folders are excluded from Git. Keep source downloads unchanged and record the source URL, retrieval date, version, license/terms, CRS, and processing notes in `data/README.md`.

## First local run

The supplied Tampa parcel subset is a Shapefile. Keep its companion `.shp`, `.shx`, `.dbf`, `.prj`, and `.cpg` files together. Its identifier field is `PARCEL_ID`, and the parcel CRS is EPSG:6439. The conservation-land geodatabase has one layer named `flma`.

```bash
uv run python -m florida_mapper \
  --parcels data/raw/ParcelTampa/CADASTRAL_DOR.shp \
  --parcel-id-column PARCEL_ID \
  --protected data/raw/AlreadyConserved/FloridaConservationLands.gdb \
  --protected-layer flma \
  --target-crs EPSG:6439 \
  --output data/processed/tampa_parcel_review.gpkg
```

The program reads only the parcel ID plus the available `PARCELNO` and `CO_NO` fields by default. It filters conservation features to the parcel extent before reading their geometry, reprojects both layers, repairs invalid geometries, and computes overlap area and ratio. The output includes flags for missing and repeated parcel IDs, overlap, full coverage, and review eligibility. It assigns an `analysis_row_id` unique within that run; it is not a permanent parcel identifier.

## Explore processed parcels

Start the local interactive viewer from the project folder:

```bash
uv run streamlit run app.py
```

Streamlit opens the parcel explorer in your browser. It reads the processed GeoPackage on this computer, lets you filter by parcel ID/number, overlap status, and ID quality, and shows a map, selectable table, parcel details, and filtered CSV download. The map limits and simplifies displayed geometries for responsiveness; this does not change the saved analysis or its measurements. It shows parcel boundaries colored by the overlap flags; it does not draw the conservation-land boundaries themselves. The basemap uses third-party map tiles, but the parcel geometries stay local.

The default data path is `data/processed/tampa_parcel_review.gpkg`. You can change the path and layer in the sidebar to browse another processed GeoPackage with the same output fields.

### Fetch public DEP hydrography for the displayed parcel area

Use the sidebar button **Fetch DEP hydrography for this area** to retrieve the FHD 24K Area features that intersect the bounding box of the selected parcel layer. The app queries Florida DEP's public ArcGIS service in batches, stores the result at `data/processed/fhd_24k_areas.gpkg`, and writes a small metadata sidecar with the source URL, retrieval time, query extent, and feature count. Turn on **Show DEP FHD 24K water areas** to display it as a toggleable map layer. The request is limited to the loaded parcel layer's extent; it does not download the entire state. It uses the public FHD area polygon layer and does not yet calculate hydrology indicators or fetch the line and waterbody layers. DEP describes FHD as a statewide hydrography dataset and publishes its service through the [DEP Open Data Portal](https://geodata.dep.state.fl.us/).

The fetch can also run from Terminal:

```bash
uv run python -m florida_mapper.fetch_fhd_areas \
  --parcels data/processed/tampa_parcel_review.gpkg \
  --parcel-layer tampa_parcel_review \
  --output data/processed/fhd_24k_areas.gpkg
```

## Statewide processing

For a statewide run, first build a geometry-only conservation cache in the same projected CRS as the parcel analyses. This is a one-time operation per conservation-data release; keep the original geodatabase unchanged.

```bash
uv run python -m florida_mapper.cache_protected \
  --source data/raw/AlreadyConserved/FloridaConservationLands.gdb \
  --source-layer flma \
  --target-crs EPSG:6439 \
  --output data/processed/conservation_lands_epsg6439.gpkg
```

Then process one county at a time from the parcel source. The conservation cache is spatially filtered to each county's parcel extent, and the county filter is applied while reading the parcel source.

```bash
uv run python -m florida_mapper \
  --parcels data/raw/florida_statewide_parcels.gpkg \
  --parcel-id-column PARCEL_ID \
  --county-column COUNTY_CODE \
  --county-value 01 \
  --protected data/processed/conservation_lands_epsg6439.gpkg \
  --protected-layer conservation_lands \
  --target-crs EPSG:6439 \
  --output data/processed/counties/county_01_parcel_review.gpkg
```

Use the source's documented county field and code mapping. For the supplied Tampa subset, `CO_NO` includes code 39 and code 0; confirm what code 0 means before excluding those records or treating 39 as a confirmed county mapping. Save each county to a separate output so an interrupted statewide run can resume without overwriting completed counties.

Use `--parcel-columns FIELD1,FIELD2` to keep additional non-sensitive fields required for analysis. Avoid carrying owner names, mailing or site addresses, contact details, or sale records into derived outputs unless the project has a clear need for them. Use a projected CRS with linear units; the program converts calculated areas to square metres.

## Data sources to investigate

- Florida statewide parcels: Florida Geospatial Open Data Portal.
- Florida Conservation Lands / managed areas: Florida Natural Areas Inventory (FNAI).
- Later additions: Florida Cooperative Land Cover (FWC), Florida Ecological Greenways Network, wetlands/floodplains, and a documented development-pressure layer.

Do not commit raw or restricted datasets. The repository ignores files under `data/raw/` and `data/processed/`.

## First milestones

1. Run the local overlap workflow and inspect data-quality counts and sample geometries.
2. Verify county-code and parcel-ID behavior against the source documentation.
3. Add land-cover, connectivity, and hydrology indicators.
4. Standardize indicators and implement configurable, documented weights.
5. Add scenario comparisons, maps, exports, and source-update detection.

## Layout

```text
src/florida_mapper/   reusable processing code and command line entry point
data/raw/             downloaded source data (ignored by Git)
data/processed/       cleaned and derived data (ignored by Git)
docs/                 methods and data provenance notes
```

## Limitations

Parcel boundaries, conservation status, and environmental layers may have different dates, scales, and definitions. The overlap workflow flags parcels for review; it does not infer ownership, acquisition feasibility, or landowner willingness. Partial overlaps are retained for review. Confirm conservation status, parcel identifiers, and eligibility rules before using the results for any decision.
