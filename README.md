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
# 1. No server: a pipeline run writes viewer/<region>.html; open it directly
start viewer/upper_myakka.html            # Windows
open viewer/upper_myakka.html             # macOS

# Or serve all region exports locally (standard library only):
uv run --no-sync python -m florida_mapper.server --region <region>

# Optional FastAPI extra adds the JSON API:
uv sync --extra api
uv run --no-sync python -m florida_mapper.server --region <region>
```

The server opens `http://127.0.0.1:8000/?region=<region>`; add `--region <name>` to choose
which export opens, `--no-open` to skip the browser, `--port` to move it. Map tiles need a
network connection; everything else, MapLibre included, is local.

### The demo area

The demo region is `upper_myakka`: a box of about 14 km a side in Manatee County, around the
Myakka River headwaters and beside Myakka River State Park. It is ranch, crop and vacant land
with wetlands, some subdivisions, and conservation land both inside and nearby, so every
indicator varies. With the current eligibility rules (5 acres, 10% natural cover plus wetland)
it has 2,331 parcels, 318 eligible and scored, and 32 / 64 / 222 High / Medium / Low; the
three weight sets' top 25s share only 10 to 16 parcels. Fetch it once (needs the network and
a few minutes):

```bash
uv run --no-sync python -m florida_mapper.pipeline \
  --bbox -82.30 27.26 -82.16 27.39 --region upper_myakka --target-crs EPSG:6439
```

The earlier `hillsborough_river` box (`-82.26 28.11 -82.19 28.18`) still works but keeps only
77 parcels once the 5-acre floor applies, since most of its land is small residential lots.

### Refresh scores or viewer exports

Moving the weight sliders in the viewer is immediate and does not run the pipeline. Rerun the
pipeline after changing indicator definitions, eligibility thresholds, class breaks, or preset
configuration. `--skip-fetch --skip-preflight` reuses the existing AOI extracts, but it still
rebuilds parcel indicators and spatial overlays; runtime depends on AOI size.

```bash
uv run --no-sync python -m florida_mapper.pipeline \
  --bbox WEST SOUTH EAST NORTH --region my_area --target-crs EPSG:6439 \
  --skip-fetch --skip-preflight --preset low_assessed_value_connectivity
```

Add `--preset` only when choosing a named preset; omit it for the Default weights. A normal run
without `--skip-fetch` queries the ArcGIS sources again. The FNAI versioned archive is reused
when its version is already cached, but the AOI-specific extracts are rebuilt.

For the demo area that rewrites `data/processed/upper_myakka_parcel_{review,scored}.gpkg`,
`viewer/data/upper_myakka.geojson` and `viewer/upper_myakka.html`.

Conservation land is fetched 20 km beyond the AOI so that distances near its edge are real.
An extract fetched before that change holds only the land inside the AOI; refresh it once
(needs the network; the statewide FNAI archive is reused from the cache):

```bash
uv run --no-sync python -m florida_mapper.fetch \
  --bbox -82.26 28.11 -82.19 28.18 --region hillsborough_river --sources conservation
```

On the Hillsborough River AOI that raised the conservation features from 3 to 50.

### Try another area

Pick a box of roughly the same size (0.13-0.14 degrees, about 14 km, a side) that is mostly
farm, timber, ranch or vacant land -- built-up areas have no eligible parcels, and the 5-acre
floor removes residential lots -- and give it its own region name. Avoid dense subdivisions:
the statewide parcel service can time out (HTTP 504) listing their parcels. On 2026-12-02 two
other boxes scored 165 parcels (Wimauma-Duette, `-82.24 27.58 -82.10 27.71`) and 190 (Green
Swamp edge, `-82.06 28.20 -81.92 28.33`), and one over Sun City Center timed out.

```bash
uv run --no-sync python -m florida_mapper.preflight --bbox WEST SOUTH EAST NORTH --parcel-fields scoring
uv run --no-sync python -m florida_mapper.pipeline --bbox WEST SOUTH EAST NORTH \
  --region my_area --target-crs EPSG:6439
uv run --no-sync python -m florida_mapper.server --region my_area
```

EPSG:6439 (Florida GDL Albers, metres) works anywhere in the state. Each region keeps its own
files, and `?region=` in the URL switches between them. Scores rank parcels within their own
area only, so compare areas by what they surface, not by score. If a fetch fails, re-run with
a new region name: a failed fetch leaves the previous extract for that region in place, and the
pipeline will use it.

## Optional: prepare local parcel files

This lower-level command prepares parcels and flags conservation overlap; it does not run the full
indicator/scoring pipeline. The sample paths below refer to local files under `data/raw/`, which
are ignored by Git and are not included in a fresh clone. Keep all Shapefile companion files
(`.shp`, `.shx`, `.dbf`, `.prj`, `.cpg`) together.

```bash
uv run python -m florida_mapper \
  --parcels data/raw/<parcel_file>.shp \
  --parcel-id-column PARCEL_ID \
  --protected data/raw/<conservation_file>.gdb \
  --protected-layer flma \
  --target-crs EPSG:6439 \
  --output data/processed/<region>_parcel_review.gpkg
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
clicking the row again, or clicking empty map.

MapLibre GL is vendored under `viewer/vendor/` rather than loaded from a CDN, so an
unreachable CDN cannot break a demo. Map tiles still need a network connection.

The viewer has one basemap, Esri's dark canvas. A light theme over OpenStreetMap tiles was
removed: OSM's volunteer servers answered `403 Access blocked` for every tile, because a page
like this one does not meet their tile usage policy and a browser cannot send the identifying
User-Agent the policy asks for. Any replacement light basemap needs a provider whose terms
cover this use.

## Run the whole workflow for a region

One command chains preflight, fetch, parcel preparation, indicators and scoring, stopping at
the first stage that cannot produce what the next one needs.

```bash
uv run python -m florida_mapper.pipeline \
  --bbox WEST SOUTH EAST NORTH \
  --region my_area \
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
  --bbox WEST SOUTH EAST NORTH --parcel-fields scoring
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
The current eligibility screen excludes fully protected parcels and ineligible use codes, then
requires at least 5 acres and 10% combined natural cover and wetland. High/Medium/Low are the
top 10%, next 20%, and remaining 70% of scored parcels within the AOI.

See [docs/SCORING.md](docs/SCORING.md) for indicator definitions, standardisation, missing-data
handling, presets, and validation limits.

### Fetch source layers for a study area

The source fetch CLI takes an AOI independently of parcel data. During development, use a small WGS84 bounding box or a county boundary file. The ArcGIS sources query the AOI envelope, retrieve features in bounded batches, and then keep only complete features that intersect the exact AOI geometry. The parcel request is restricted to `PARCEL_ID`, `PARCELNO`, and `CO_NO`. Outputs use EPSG:4326 for interchange and include a metadata sidecar; later processing should reproject them to the chosen analysis CRS.

For a small-area smoke run, provide suitable WGS84 longitude/latitude bounds:

```bash
uv run python -m florida_mapper.fetch \
  --bbox WEST SOUTH EAST NORTH \
  --region my_area \
  --sources parcels landcover hydrography conservation
```

The command saves each extract under `data/raw/fetched/<region>/`. For a county-sized AOI, provide a polygon file containing only the county to process, with `--aoi-file path/to/one_county.gpkg --aoi-layer county --region county_name`. The DEP land-cover, DEP FHD 24K Area, and statewide parcel services are spatially queried. FNAI publishes FLMA as a downloadable archive rather than an AOI query service, so the fetcher downloads the current archive once into `data/raw/fetched/_source_cache/` and locally subsets complete features intersecting an AOI buffered by 20 km. That source archive is statewide even for a small AOI; versioned filenames let a later FNAI release be cached separately. Parcel selection and other source queries still use the exact AOI.

For statewide work, repeat the same command county by county, using one county polygon and a distinct `--region` each time. This bounds each request and gives the later pipeline a county-sized unit of work. The fetch command retrieves source data only; indicators and scoring run in the pipeline. DEP describes the [statewide land-use/land-cover layer](https://geodata.dep.state.fl.us/datasets/FDEP::statewide-land-use-land-cover/about) and [Florida Hydrography Dataset](https://floridadep.gov/dear/watershed-services-program/content/about-florida-hydrography-dataset); the [FNAI GIS data page](https://www.fnai.org/publications/gis-data) publishes Florida Conservation Lands; and the parcel service is published through [Florida's cadastral GIS data service](https://floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx).

## County AOIs and statewide work

The pipeline can run a single county AOI if you supply a polygon file containing that county.
The repository does not include county boundaries, select a county from a multi-county layer, or
automatically loop over all 67 counties. `--aoi-file` reads every usable feature in the selected
layer and treats them together as one AOI, so provide a file/layer for just one county per run.

```bash
uv run --no-sync python -m florida_mapper.pipeline \
  --aoi-file path/to/one_county.gpkg --aoi-layer county \
  --region county_name --target-crs EPSG:6439 \
  --preset low_assessed_value_connectivity
```

Use a distinct `--region` for each county so its source extracts and outputs stay separate. This
is manual county-by-county operation, not a statewide batch runner. Each county's scores are
standardised within that AOI and are not directly comparable as statewide ranks. ArcGIS sources
are fetched again on normal runs; `--skip-fetch` reuses local extracts but does not check their
freshness.

## Additional data sources under consideration

Potential later additions: Florida Cooperative Land Cover (FWC), Florida Ecological Greenways Network, wetlands/floodplains, and a documented development-pressure layer.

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
`scoreAll()` at each weight set, and compare with `score_parcels` at the same weights).
With Node and `jsdom` installed the suite is 84 passed, 0 skipped; without Node, 82 passed,
2 skipped. Both Node scripts were last run on 2026-12-14 and agreed with the pipeline exactly
on Upper Myakka. Tests that read generated pipeline outputs skip when the required local data
is absent.

Lint only the files you change (`uv run --no-sync ruff check <files>`); do not run
`ruff --fix` across the tree.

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
