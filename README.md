# Florida Conservation Priority Mapper

A reproducible GIS workflow for exploring unprotected Florida parcels with potential conservation value. One pipeline command fetches public parcel, land-cover, hydrography and conservation-land data for an area of interest, measures parcel-level indicators, scores and ranks the eligible parcels, and exports them to a browser viewer where the weights can be moved live.

This project is a planning aid and screening tool. A score is not a recommendation or decision to acquire a conservation easement.

## Getting started

Requirements: Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
```

The raw source files belong under `data/raw/`; generated layers belong under `data/processed/`. Both folders are excluded from Git. Keep source downloads unchanged and record the source URL, retrieval date, version, license/terms, CRS, and processing notes in `data/README.md`.

`uv sync` needs PyPI. On a machine that cannot reach it, use `uv run --no-sync ...` with the
environment that is already installed; every command below works that way.

## Quick reference

### Open the viewer

Any of these shows the same data. Run them from the repository root.

```bash
# 1. No server: double-click the standalone file, or
start viewer/hillsborough_river.html      # Windows; use `open` on macOS

# 2. Local server, standard library only
uv run --no-sync python -m florida_mapper.server

# 3. The same server plus the JSON API (installs FastAPI once)
uv sync --extra api
uv run --no-sync python -m florida_mapper.server
```

The server opens `http://127.0.0.1:8000/?region=<region>`; add `--region <name>` to choose
which export opens, `--no-open` to skip the browser, `--port` to move it. Map tiles need a
network connection; everything else, MapLibre included, is local.

### Refresh the data after a scoring change

The viewer shows whatever the pipeline last exported. After the indicators, weights or
presets change, re-run it; with `--skip-fetch` it reuses the downloaded extracts and takes
about 15 seconds:

```bash
uv run --no-sync python -m florida_mapper.pipeline \
  --bbox -82.26 28.11 -82.19 28.18 --region hillsborough_river --target-crs EPSG:6439 \
  --skip-fetch --skip-preflight --preset low_assessed_value_connectivity
```

That rewrites `data/processed/hillsborough_river_parcel_{review,scored}.gpkg`,
`viewer/data/hillsborough_river.geojson` and `viewer/hillsborough_river.html`. Drop `--preset`
for the default weights in `config/indicators.toml`.

Conservation land is now fetched 20 km beyond the AOI so that distances near its edge are
real. An extract fetched before that change holds only the land inside the AOI; refresh it
once (needs the network; the statewide FNAI archive is reused from the cache):

```bash
uv run --no-sync python -m florida_mapper.fetch \
  --bbox -82.26 28.11 -82.19 28.18 --region hillsborough_river --sources conservation
```

On the Hillsborough River AOI that raised the conservation features from 3 to 50.

### Try another area

Pick a box of roughly the same size (0.07 degrees, about 7 km, a side) that contains farm,
timber, ranch or vacant land -- built-up areas have no eligible parcels -- and give it its own
region name:

```bash
uv run --no-sync python -m florida_mapper.preflight --bbox WEST SOUTH EAST NORTH --parcel-fields scoring
uv run --no-sync python -m florida_mapper.pipeline --bbox WEST SOUTH EAST NORTH \
  --region my_area --target-crs EPSG:6439 --preset low_assessed_value_connectivity
uv run --no-sync python -m florida_mapper.server --region my_area
```

EPSG:6439 (Florida GDL Albers, metres) works anywhere in the state. Each region keeps its own
files, and `?region=` in the URL switches between them. Scores rank parcels within their own
area only, so compare areas by what they surface, not by score. If a fetch fails, re-run with
a new region name: a failed fetch leaves the previous extract for that region in place, and the
pipeline will use it.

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

| File | Role |
| --- | --- |
| `viewer/index.html` | the page |
| `viewer/style.css` | its styling |
| `viewer/app.js` | loading, scoring, weight sliders, map and ranking |
| `viewer/vendor/maplibre-gl.{js,css}` | the map library, vendored so no CDN is needed |
| `viewer/data/<region>.geojson` | one region's export, written by the pipeline |
| `viewer/<region>.html` | the standalone page: `index.html` with that export inlined |
| `src/florida_mapper/server.py` | serves the folder; never scores |

`viewer/verify_scoring.mjs` and `viewer/render_check.mjs` are test helpers, not part of the
page.

```bash
uv run python -m florida_mapper.server
```

That serves the viewer and its exports on `http://127.0.0.1:8000/` and opens a browser.
`--port`, `--region` and `--no-open` are available; `--reload` restarts on edits, but only
under FastAPI -- the standard-library fallback ignores it.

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

The pipeline's export stage also writes `viewer/<region>.html`, a standalone copy with the
data inlined. Open that file directly when you want the viewer with no server at all. It is
written from the same payload as the GeoJSON, so a re-run refreshes both. To rebuild the pair
from an existing scored layer without re-running the pipeline:
`python -m florida_mapper.export_viewer --parcels data/processed/<region>_parcel_scored.gpkg`.

Weight sliders re-rank the parcels live. That is possible because standardisation is fitted
when the pipeline runs and does not depend on the weights, so the stored standardised values
can be re-weighted directly. The pipeline standardises every indicator that has values, even
one at weight 0 in that run, and the export carries every preset, so the **Preset** buttons
switch between "Default" (the weights in `config/indicators.toml`) and each preset in
`config/presets.toml`, showing its label and description. The page starts at the preset the
pipeline ran with. Moving a slider marks the weights "Custom" and offers "Reset to <preset>".
An indicator at weight 0 shows "off" and contributes nothing. The page's scoring is a second
implementation of the rules in `scoring.py`, so `tests/test_viewer.py` runs it under Node at
every preset's weights against `score_parcels` and requires exact agreement -- identical
scores and identical class labels.

Because the class breaks are percentiles, the high/medium/low counts hold as weights change;
the membership is what moves. Parcels that failed the eligibility gate carry no score and are
shaded pale under "Failed eligibility" in the legend, so they do not read as low priority. An
eligible parcel whose measured indicators all sit at weight 0 is drawn as a hollow outline
under "Not scored at these weights", a legend entry that appears only when there are any.

The right column lists the top 25 parcels in a scrolling list. Clicking a parcel, on the map
or in the list, pins a **Selected parcel** panel above the list with its rank, score, class,
each indicator's contribution, the weight coverage and the underlying measurements. It also
highlights and scrolls to its row (a parcel ranked below 25 is added after the list), and
zooms the map to it with a heavier outline. Clear it with the panel's Clear button, Esc,
clicking the row again, or clicking empty map. The theme button switches light and dark, and
swaps the basemap with it.

MapLibre GL is vendored under `viewer/vendor/` rather than loaded from a CDN, so an
unreachable CDN cannot break a demo. Map tiles still need a network connection.

## Run the whole workflow for a region

One command chains preflight, fetch, parcel preparation, indicators and scoring, stopping at
the first stage that cannot produce what the next one needs.

```bash
uv run python -m florida_mapper.pipeline \
  --bbox -82.38 28.07 -82.36 28.08 \
  --region tampa_test \
  --target-crs EPSG:6439 \
  --preset low_assessed_value_connectivity
```

It writes `data/processed/<region>_parcel_review.gpkg`,
`data/processed/<region>_parcel_scored.gpkg`, `viewer/data/<region>.geojson` and
`viewer/<region>.html`. `--target-crs` must be a projected CRS suitable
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

An ArcGIS source with no features in the AOI is a failure. FNAI conservation is a special case:
no mapped lands within the AOI's 20 km search buffer produces a valid empty GeoPackage, and
the pipeline can continue without a connectivity measurement. A real fetch error still fails
preflight or the fetch stage.

### Scoring

Indicator definitions and default weights live in `config/indicators.toml`; the named presets
`habitat_wetland_focus` and `low_assessed_value_connectivity` live in `config/presets.toml`
and are selected with `--preset`.
See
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

The command saves each extract under `data/raw/fetched/tampa_smoke_test/`. For a more realistic test, pass an independently sourced county polygon with `--aoi-file path/to/counties.gpkg --aoi-layer counties --region hillsborough`. The DEP land-cover, DEP FHD 24K Area, and statewide parcel services are spatially queried. FNAI publishes FLMA as a downloadable archive rather than an AOI query service, so the fetcher downloads the current archive once into `data/raw/fetched/_source_cache/` and locally subsets complete features intersecting an AOI buffered by 20 km. That source archive is statewide even for a small AOI; versioned filenames let a later FNAI release be cached separately. Parcel selection and other source queries still use the exact AOI.

For statewide work, repeat the same command county by county, using one county polygon and a distinct `--region` each time. This bounds each request and gives the later pipeline a county-sized unit of work. The fetch command retrieves source data only; indicators and scoring run in the pipeline. DEP describes the [statewide land-use/land-cover layer](https://geodata.dep.state.fl.us/datasets/FDEP::statewide-land-use-land-cover/about) and [Florida Hydrography Dataset](https://floridadep.gov/dear/watershed-services-program/content/about-florida-hydrography-dataset); the [FNAI GIS data page](https://www.fnai.org/publications/gis-data) publishes Florida Conservation Lands; and the parcel service is published through [Florida's cadastral GIS data service](https://floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx).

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

The fetching step is implemented for all four sources. Use a separate `--region` and output path for each county so completed counties remain available if a later county run needs to be repeated. Viewers display what the pipeline has already written; they do not fetch data themselves.

Use `--parcel-columns FIELD1,FIELD2` to keep additional non-sensitive fields required for analysis. Avoid carrying owner names, mailing or site addresses, contact details, or sale records into derived outputs unless the project has a clear need for them. Use a projected CRS with linear units; the program converts calculated areas to square metres.

## Data sources to investigate

- Florida statewide parcels: Florida Geospatial Open Data Portal.
- Florida Conservation Lands / managed areas: Florida Natural Areas Inventory (FNAI).
- Later additions: Florida Cooperative Land Cover (FWC), Florida Ecological Greenways Network, wetlands/floodplains, and a documented development-pressure layer.

Do not commit raw or restricted datasets. The repository ignores files under `data/raw/` and `data/processed/`.

## Tests

```bash
uv run --no-sync pytest -q
```

`tests/test_server.py` needs the `api` extra and skips without it. Two tests in
`tests/test_viewer.py` need Node.js: one runs `app.js`'s scoring at every preset's weights
against `score_parcels` and requires exact agreement, the other boots the standalone page,
switches presets, selects and clears a parcel (and also needs `jsdom`). Without Node they skip,
so a passing suite does not by itself prove the viewer agrees with the pipeline -- install Node
before relying on it, or repeat the comparison in a browser (serve the viewer, run the page's
`scoreAll()` at each weight set, and compare with `score_parcels` at the same weights). Tests that read a real pipeline output skip when
`data/processed/hillsborough_river_parcel_scored.gpkg` is absent.

Lint only the files you change (`uv run --no-sync ruff check <files>`); do not run
`ruff --fix` across the tree.

## Status and next steps

Open issues, known test failures and pending decisions are tracked in
[docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md#known-issues).

## Layout

```text
src/florida_mapper/   reusable processing code and command line entry point
config/               indicator definitions, weights and eligibility rules
viewer/               the static browser viewer; viewer/data/ holds its exports (ignored by Git)
tests/                pytest suite
data/raw/             downloaded source data (ignored by Git)
data/processed/       cleaned and derived data (ignored by Git)
docs/                 methods and data provenance notes
```

## Limitations

Parcel boundaries, conservation status, and environmental layers may have different dates, scales, and definitions. The overlap workflow flags parcels for review; it does not infer ownership, acquisition feasibility, or landowner willingness. Partial overlaps are retained for review. Confirm conservation status, parcel identifiers, and eligibility rules before using the results for any decision.
