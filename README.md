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

The viewer is a static page under `viewer/`. The pipeline's last stage exports the scored
layer to `viewer/data/<region>.geojson`; the page reads that file and does the rest in the
browser.

```bash
uv run python -m florida_mapper.server
```

That serves the viewer and its exports on `http://127.0.0.1:8000/` and opens a browser.
`--port`, `--region` and `--no-open` are available; `--reload` restarts on edits.

It needs nothing beyond the standard library. FastAPI is an optional extra
(`uv sync --extra api`) that adds the JSON API below; without it the same command falls
back to `http.server` and serves the viewer identically. That matters on a machine that
cannot reach PyPI, and a test covers the fallback.

If even that is awkward, open `viewer/<region>.html` directly -- it carries its own data
and needs no server.

The server only serves. Scoring happens in the pipeline (which fits the standardised
values) and in the browser (which re-weights them). A test asserts the server imports
nothing from the scoring modules, so a third copy of the rules cannot creep in.

| Route | What it returns |
| --- | --- |
| `/` | the viewer |
| `/api/health` | whether the viewer and any exports are present |
| `/api/regions` | each export, with parcel counts and indicator names |
| `/api/data/<region>` | that region's GeoJSON |

The exporter also writes `viewer/<region>.html`, a standalone copy with the data inlined.
Open that file directly when you want the viewer with no server at all.

Weight sliders re-rank the parcels live. That is possible because standardisation is fitted
when the pipeline runs and does not depend on the weights, so the stored standardised values
can be re-weighted directly. The page's scoring is a second implementation of the rules in
`scoring.py`, so `tests/test_viewer.py` runs it under Node against a real pipeline output and
requires exact agreement -- identical scores and identical class labels.

Clicking a parcel, on the map or in the ranking, opens its decomposition: each indicator's
contribution, the weight coverage behind it, and the underlying measurements. The theme
button switches light and dark, and swaps the basemap with it.

MapLibre GL is vendored under `viewer/vendor/` rather than loaded from a CDN, so an
unreachable CDN cannot break a demo. Map tiles still need a network connection.

### The Streamlit viewer

`app.py` remains as a secondary tool and reads the same processed GeoPackages directly.
It is plainer than the static viewer: Streamlit renders its own markup, so the page cannot
be styled past a point.



Start the local interactive viewer from the project folder:

```bash
uv run streamlit run app.py
```

Streamlit opens the parcel explorer in your browser. It reads the processed GeoPackage on this computer, lets you filter by parcel ID/number, overlap status, and ID quality, and shows a map, selectable table, parcel details, and filtered CSV download. The map limits and simplifies displayed geometries for responsiveness; this does not change the saved analysis or its measurements. The basemap uses third-party map tiles, but the parcel geometries stay local.

The sidebar lists the GeoPackages found in `data/processed/`, scored outputs first, and selects the first of them. Choose *Other path…* to enter a path by hand. The viewer does not draw the conservation-land boundaries themselves.

A scored layer adds the weighting panel. Sliders in the sidebar set each indicator's weight and the score, ranking, class counts and map colours update immediately. This does **not** re-run the pipeline: standardisation is fitted when the pipeline runs and does not depend on the weights, so the stored `std_*` columns can be re-weighted directly. `rescore()` mirrors `scoring.py` exactly, and a test asserts that at the configured weights it reproduces a real pipeline output bit for bit, class labels included.

Because the class breaks are percentiles, the high/medium/low counts hold as weights change; the membership is what moves.

The page is one screen: weights on the left, map in the middle, ranking on the right. Clicking a parcel — on the map or in the ranking — opens its score decomposition, showing each indicator's contribution, the weight coverage behind it, and the underlying measurements. A Theme control switches light and dark, and the basemap is chosen separately so a tile source that cannot be reached can be swapped live. CartoDB tiles now require an API key and are not offered.

Parcels that failed the eligibility gate carry no score and are shaded pale so they do not read as low priority. A review layer has no score columns; the weighting panel is simply absent and the viewer behaves as it did before.

## Run the whole workflow for a region

One command chains preflight, fetch, parcel preparation, indicators and scoring, stopping at
the first stage that cannot produce what the next one needs.

```bash
uv run python -m florida_mapper.pipeline \
  --bbox -82.38 28.07 -82.36 28.08 \
  --region tampa_test \
  --target-crs EPSG:6439
```

It writes `data/processed/<region>_parcel_review.gpkg` and
`data/processed/<region>_parcel_scored.gpkg`. `--target-crs` must be a projected CRS suitable
for the region, because areas and distances are measured in its units. Add `--skip-fetch` to
reuse extracts already under `data/raw/fetched/<region>/`, which is the fast loop while
adjusting weights.

### Check the sources before fetching

The pipeline runs this first, but it is also a command of its own:

```bash
uv run python -m florida_mapper.preflight \
  --bbox -82.38 28.07 -82.36 28.08 --parcel-fields scoring
```

Each check is one small request. It confirms every service is reachable and supports Query,
that the requested parcel fields exist, that each source actually has features in this AOI,
that the FNAI page still publishes a versioned archive, and that the output directory is
writable with room for the statewide download. It exits non-zero if any check fails, naming
the source and what to do, rather than failing part-way through a long fetch.

A source with no features in the AOI is a failure rather than a warning: the fetch writes no
GeoPackage for it, and a missing conservation extract makes the preparation step impossible.

### Scoring

Indicator definitions, direction and weights live in `config/indicators.toml`; see
[docs/SCORING.md](docs/SCORING.md) for the standardisation method, how missing data is handled,
and what validation does and does not establish.

### Fetch source layers for a study area

The source fetch CLI takes an AOI independently of parcel data. During development, use a small WGS84 bounding box or a county boundary file. The ArcGIS sources query the AOI envelope, retrieve features in bounded batches, and then keep only complete features that intersect the exact AOI geometry. The parcel request is restricted to `PARCEL_ID`, `PARCELNO`, and `CO_NO`. Outputs use EPSG:4326 for interchange and include a metadata sidecar; later processing should reproject them to the chosen analysis CRS.

For a tiny Tampa-area smoke run, replace the example coordinates with any suitable longitude/latitude bounds:

```bash
uv run python -m florida_mapper.fetch \
  --bbox -82.38 28.07 -82.36 28.08 \
  --region tampa_smoke_test \
  --sources parcels landcover hydrography conservation
```

The command saves each extract under `data/raw/fetched/tampa_smoke_test/`. For a more realistic test, pass an independently sourced county polygon with `--aoi-file path/to/counties.gpkg --aoi-layer counties --region hillsborough`. The DEP land-cover, DEP FHD 24K Area, and statewide parcel services are spatially queried. FNAI publishes FLMA as a downloadable archive rather than an AOI query service, so the fetcher downloads the current archive once into `data/raw/fetched/_source_cache/` and locally subsets complete intersecting features for each region. That source archive is statewide even for a small AOI; versioned filenames let a later FNAI release be cached separately.

For statewide work, repeat the same command county by county, using one county polygon and a distinct `--region` each time. This bounds each request and gives the later pipeline a county-sized unit of work. The fetch step currently retrieves source data only; indicator calculations, score standardization, and weights are not yet implemented. DEP describes the [statewide land-use/land-cover layer](https://geodata.dep.state.fl.us/datasets/FDEP::statewide-land-use-land-cover/about) and [Florida Hydrography Dataset](https://floridadep.gov/dear/watershed-services-program/content/about-florida-hydrography-dataset); the [FNAI GIS data page](https://www.fnai.org/publications/gis-data) publishes Florida Conservation Lands; and the parcel service is published through [Florida's cadastral GIS data service](https://floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx).

## County processing

The fetch stage is county-AOI based, so statewide work should fetch one county at a time. For example, after obtaining a county-boundary layer:

```bash
uv run python -m florida_mapper.fetch \
  --aoi-file data/raw/florida_counties.gpkg \
  --aoi-layer counties \
  --region hillsborough \
  --sources all
```

This produces that county's parcels, land cover, hydrography, and FNAI conservation lands in `data/raw/fetched/hillsborough/`. The existing parcel-overlap command can then use the fetched parcel and conservation extracts:

```bash
uv run python -m florida_mapper \
  --parcels data/raw/fetched/hillsborough/parcels.gpkg \
  --parcel-id-column PARCEL_ID \
  --protected data/raw/fetched/hillsborough/fnai_flma.gpkg \
  --protected-layer fnai_flma \
  --target-crs EPSG:6439 \
  --output data/processed/counties/hillsborough_parcel_review.gpkg
```

The fetching step is implemented for all four sources. Use a separate `--region` and output path for each county so completed counties remain available if a later county run needs to be repeated. The Streamlit viewer can display the fetched hydrography GeoPackage when you enter its path in the sidebar; it no longer fetches data itself.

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
