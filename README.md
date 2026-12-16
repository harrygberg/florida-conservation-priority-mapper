# Florida Conservation Priority Mapper

A reproducible workflow that screens unprotected Florida land parcels for conservation
value. One command fetches public parcel, land-cover, hydrography and conservation-land data
for an area of interest, measures parcel-level indicators, scores and ranks the eligible
parcels, and exports them to a browser viewer where the weighting can be changed live.

This is a planning aid and a screening tool. A score is not a recommendation to acquire land
or an easement, and it says nothing about acquisition feasibility or an owner's willingness
to sell.

---

## Background

Conservation agencies and land trusts decide which parcels to pursue with limited budgets.
That decision draws on several things at once: how much of a parcel is intact habitat, how
much is wetland, whether it adjoins land already conserved, how large it is, and what it
would cost. Those data exist as separate public layers and are rarely assembled per parcel.

This project automates that assembly for an area of interest and produces a ranked, auditable
shortlist. Two properties shape the design:

- **Every score is traceable.** A parcel's score decomposes into one contribution per
  indicator, and the viewer shows that breakdown alongside the raw measurements it came from.
- **The weighting is a judgement, not a finding.** Reasonable people weight habitat, wetland,
  proximity and cost differently, so the weighting is configurable and can be changed in the
  browser without re-running anything.

Scores rank parcels **within one area of interest**. Standardisation is fitted to the parcels
present, so a 0.91 in one area is not a 0.91 in another. Compare areas by what they surface,
not by score.

---

## How it works

The pipeline runs five stages and stops at the first that cannot produce what the next needs.

| Stage | What it does |
| --- | --- |
| **Preflight** | Checks each service is reachable, the requested fields exist, the AOI has features, and the output directory is writable. Fails before a long fetch rather than part-way through. |
| **Fetch** | Queries the AOI envelope, retrieves features in bounded batches, keeps whole features intersecting the exact AOI. Writes EPSG:4326 extracts with metadata sidecars. |
| **Prepare** | Repairs geometries, reprojects, and measures each parcel's overlap with conserved land. |
| **Indicators and score** | Measures per-parcel indicators, applies the eligibility screen, standardises, weights, and classifies. |
| **Export** | Writes the viewer's GeoJSON and a standalone HTML page carrying the same data. |

### Eligibility

A parcel is scored only if it is not fully protected, carries an eligible DOR use code, is at
least 5 acres, and is at least 10% combined natural cover and wetland. Parcels that fail are
kept in the output with no score, so "not eligible" is never confused with "scored low".

### The score

A weighted mean of standardised indicator values:

```
score = Σ(wᵢ · sᵢ) / Σwᵢ
```

Each indicator is converted to a percentile rank within the area of interest, so a value of
0.9 means the parcel beats nine in ten of its neighbours rather than describing an absolute
quality. Where an indicator cannot be measured on a parcel, its weight is redistributed over
the rest and `score_weight_coverage` records how much of the intended weight was backed by a
real measurement.

High / Medium / Low are the top 10%, next 20% and remaining 70% of scored parcels. Because
the breaks are percentiles, the class **counts** hold as weights change; which parcels occupy
them is what moves.

### Why the browser can re-weight without re-running

Standardisation depends on the parcels in the area and on each indicator's direction — not on
the weights. It is fitted once, by the pipeline, and the standardised values are written into
the export. Changing a weight is therefore arithmetic over values already computed.

That makes the viewer a second implementation of the scoring rules, so it is tested rather
than trusted: `tests/test_viewer.py` runs the page's own JavaScript under Node at every
preset's weights and requires exact agreement with `score_parcels` — identical scores and
identical class labels.

See [docs/SCORING.md](docs/SCORING.md) for indicator definitions, standardisation, and
validation limits, and [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) for provenance.

---

## Quick start

Requirements: Python 3.11+ and [`uv`](https://docs.astral.sh/uv/). Node.js is optional and
only needed to run two of the tests.

```bash
uv sync
```

`uv sync` needs PyPI. On a machine that cannot reach it, every command below also works as
`uv run --no-sync ...` against an environment that is already installed.

### Run the demo area

`upper_myakka` is a box about 14 km a side in Manatee County, at the Myakka River headwaters
beside Myakka River State Park. It is ranch, crop and vacant land with wetlands, some
subdivisions, and conserved land both inside and nearby, so every indicator varies.

```bash
uv run python -m florida_mapper.pipeline \
  --bbox -82.30 27.26 -82.16 27.39 --region upper_myakka --target-crs EPSG:6439
```

Needs the network and a few minutes. It yields 2,331 parcels, 318 eligible and scored, and
32 / 64 / 222 High / Medium / Low. The three weight sets' top 25s share only 10 to 16 parcels,
so the weighting genuinely changes the answer.

### Open the viewer

```bash
uv run python -m florida_mapper.server --region upper_myakka
```

Serves `http://127.0.0.1:8000/` and opens a browser. `--port` moves it, `--no-open` skips the
browser. It needs nothing beyond the standard library.

Alternatively open `viewer/upper_myakka.html` directly — the pipeline writes it with the data
inlined, so it needs no server at all. Map tiles need a network connection; everything else,
MapLibre included, is local.

---

## Using it on your own area

```bash
# 1. Check the sources first. Each check is one small request.
uv run python -m florida_mapper.preflight \
  --bbox WEST SOUTH EAST NORTH --parcel-fields scoring

# 2. Run it.
uv run python -m florida_mapper.pipeline \
  --bbox WEST SOUTH EAST NORTH --region my_area --target-crs EPSG:6439

# 3. Look at it.
uv run python -m florida_mapper.server --region my_area
```

**Choosing an area.** Use a box of roughly 0.13–0.14 degrees (about 14 km) a side, mostly
farm, timber, ranch or vacant land. Built-up areas yield no eligible parcels, and the 5-acre
floor removes residential lots. Dense subdivisions can make the statewide parcel service time
out. Preflight tells you the feature counts before you commit to a fetch.

**CRS.** `EPSG:6439` (NAD83(2011) / Florida GDL Albers, metres) is an equal-area projection
covering the whole state, so it suits any Florida AOI. `--target-crs` must be projected,
because areas and distances are measured in its units.

**Region names.** Each region keeps its own extracts and outputs, and `?region=` in the viewer
URL switches between them. If a fetch fails, re-run with a new region name: a failed fetch
leaves the previous extract in place and the pipeline will use it.

### Changing the weighting

Moving the sliders in the viewer is immediate and runs nothing. Re-run the pipeline only after
changing indicator definitions, eligibility thresholds, class breaks or preset configuration.
`--skip-fetch` reuses the extracts already under `data/raw/fetched/<region>/`, which is the
fast loop.

Default weights live in `config/indicators.toml`. Named presets — `habitat_wetland_focus` and
`low_assessed_value_connectivity` — live in `config/presets.toml` and are chosen with
`--preset`. The export carries every preset, so the viewer offers all of them whichever one
the pipeline ran with.

### A county-sized area

Supply a polygon file holding one county: `--aoi-file one_county.gpkg --aoi-layer county`.
The repository includes no county boundaries and does not loop over all 67 counties; use a
distinct `--region` per county. Each county's scores are standardised within that county and
are not statewide ranks.

---

## The viewer

A static page: `viewer/index.html`, `style.css` and `app.js`, with MapLibre GL vendored under
`viewer/vendor/` so no CDN is needed. The server only serves it — a test asserts it imports
nothing from the scoring modules, so a third copy of the rules cannot creep in.

- **Weight sliders** re-rank live. Moving one marks the weighting "Custom" and offers a reset
  to the preset it started from.
- **Preset buttons** switch between Default and each configured preset.
- **Clicking a parcel**, on the map or in the top-25 list, pins a panel with its rank, score,
  class, each indicator's contribution, the weight coverage and the underlying measurements.
- **Ineligible parcels** are shaded pale under "Failed eligibility" so they do not read as low
  priority. An eligible parcel whose measured indicators all sit at weight 0 is drawn hollow
  under "Not scored at these weights".

The basemap is Esri's dark canvas. A light theme over OpenStreetMap tiles was removed: OSM's
volunteer servers returned `403 Access blocked` for every tile, because a page like this one
does not meet their tile usage policy and a browser cannot send the identifying User-Agent
the policy asks for.

With the `api` extra (`uv sync --extra api`) the server also exposes `/api/health`,
`/api/regions` and `/api/data/<region>`. Without it, the same command falls back to
`http.server` and serves the viewer identically.

---

## Data sources

| Source | Publisher | Access |
| --- | --- | --- |
| Statewide parcels | Florida Department of Revenue | [cadastral GIS service](https://floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx) |
| Land use / land cover (FLUCCS) | FDEP | [statewide layer](https://geodata.dep.state.fl.us/datasets/FDEP::statewide-land-use-land-cover/about) |
| Hydrography (FHD 24K Area) | FDEP | [Florida Hydrography Dataset](https://floridadep.gov/dear/watershed-services-program/content/about-florida-hydrography-dataset) |
| Conservation lands (FLMA) | Florida Natural Areas Inventory | [FNAI GIS data](https://www.fnai.org/publications/gis-data) |

The three ArcGIS services are queried per AOI. FNAI publishes a versioned statewide archive
instead, so it is downloaded once, cached by version, and subset locally to the AOI buffered
by 20 km — so that distances to conserved land near the AOI edge are real rather than
truncated.

Raw downloads and generated outputs are excluded from Git.

---

## Tests

```bash
uv run pytest -q
```

84 passed with Node.js and `jsdom` installed; 82 passed and 2 skipped without them. The two
skipped tests are the ones that check the viewer's scoring against the pipeline, so a passing
suite without Node does not by itself prove the viewer agrees. `tests/test_server.py` needs
the `api` extra and skips without it, and tests that read generated pipeline outputs skip when
the local data is absent.

---

## Layout

```text
src/florida_mapper/   pipeline, indicators, scoring, fetch, preflight, server
config/               indicator definitions, default weights, eligibility rules, presets
viewer/               the static browser viewer; viewer/data/ holds exports (ignored by Git)
tests/                pytest suite
docs/                 scoring methods, data provenance, known issues
data/raw/             downloaded source data (ignored by Git)
data/processed/       derived layers (ignored by Git)
```

---

## Limitations

Parcel boundaries, conservation status and environmental layers come from different sources
with different dates, scales and definitions. The workflow flags parcels for review; it does
not infer ownership, acquisition feasibility or landowner willingness. `analysis_row_id` is
unique within a run and is not a permanent parcel identifier.

The eligibility thresholds and the indicator set are working defaults that have been run on
several areas but checked against local knowledge on none. Known issues, open findings and the
decisions still outstanding are tracked in
[docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md#known-issues-and-open-findings).

Confirm conservation status, parcel identifiers and eligibility rules before using these
results for any decision.
