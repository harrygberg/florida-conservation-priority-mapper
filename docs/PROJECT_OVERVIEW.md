# Project overview

## Purpose and current status

The Florida Conservation Priority Mapper is a screening prototype for comparing parcels with potential conservation value. For one user-defined area of interest (AOI), it fetches public spatial data, measures parcel indicators, applies eligibility and scoring rules, and exports an interactive browser map. A score is a planning aid; it is not a purchase recommendation, a legal determination, or evidence of owner willingness to sell.

The end-to-end workflow is implemented for one AOI per run. 

## workflow

1. **Define one AOI.** Use a WGS84 bounding box or a polygon file. When a file is used, the loader reads every usable geometry in the selected layer and treats them together as the AOI; it does not select a county by name.
2. **Fetch sources.** The pipeline queries the statewide parcel, DEP land-cover, and DEP FHD 24K Area services. It obtains FNAI Florida Managed Areas from a versioned statewide ZIP and subsets the conservation features to a 20 km buffer around the AOI. Parcel selection remains on the original AOI.
3. **Prepare parcels.** Geometries are repaired, reprojected to a projected CRS, and measured against the union of nearby conservation features. Fully protected parcels are excluded; partial overlaps are retained.
4. **Measure indicators and screen candidates.** The pipeline measures land-cover shares, surface-water share, distance to conservation lands, parcel area, and assessed land value per acre when those fields are present. Eligibility is applied before standardisation and scoring.
5. **Score and export.** The pipeline standardises measurable indicators, calculates a weighted score and class, writes GeoPackages, and exports a GeoJSON plus a standalone HTML viewer.

ArcGIS queries use the AOI envelope to find candidate features, then filter returned features locally against the exact AOI geometry. Features are retained whole when they intersect the AOI; they are not clipped to the boundary. Fetch outputs use EPSG:4326. Area and distance calculations require a projected analysis CRS.

## Eligibility and scoring

The active rules are in `config/indicators.toml`:

- Exclude parcels that are fully covered by mapped conservation land and use codes outside the configured eligible set.
- Require a parcel to be at least **5 acres**.
- Require at least **10% combined natural cover and wetland**.
- Use percentile standardisation by default. Scores and percentile ranks are relative to the eligible parcels in the current AOI; scores from separate AOIs are not directly comparable.
- Classify the top 10% of scored parcels as High, the next 20% as Medium, and the remaining 70% as Low.

The configured indicators are natural cover, wetland, connectivity to protected land, parcel size, land cost, and surface water. Natural cover and wetland are separate FLUCCS groups. The two named presets are **Habitat & Wetland Focus** and **Low Assessed Value & Connectivity**; the Default button uses `config/indicators.toml`. Land cost is assessed land value per acre, not market sale price. Surface water is measured but remains at weight zero pending review of its meaning and source coverage. See [SCORING.md](SCORING.md) for definitions, weights, missing-data behavior, and limitations.

Partially protected parcels remain candidates, and current parcel indicators use the full parcel geometry, including the protected portion. Repeated parcel IDs are flagged, but parcel-to-parcel geometric overlaps are not currently detected or removed.

## Implementation map

- `src/florida_mapper/pipeline.py` coordinates preflight, fetching, parcel preparation, indicator measurement, scoring, and export.
- `src/florida_mapper/fetch.py` is the fetch command; `src/florida_mapper/sources/` contains the parcel, land-cover, hydrography, conservation, and shared ArcGIS request adapters.
- `src/florida_mapper/aoi.py` loads a bbox or polygon AOI. No county-boundary dataset is included, and there is no county-selection or 67-county batch command.
- `src/florida_mapper/processing.py` repairs and projects parcel geometry and measures conservation overlap.
- `src/florida_mapper/indicators.py` calculates parcel-level measurements and applies eligibility rules; `src/florida_mapper/scoring.py` standardises and combines them.
- `src/florida_mapper/preflight.py` checks service access, fields, AOI feature counts, and output capacity before a fetch.
- `src/florida_mapper/export_viewer.py` writes the GeoJSON and standalone HTML from the scored layer.
- `src/florida_mapper/server.py` serves the static viewer. The default server uses Python's standard library; an optional FastAPI extra provides API routes.
- `viewer/index.html`, `viewer/style.css`, and `viewer/app.js` implement the browser interface. The viewer can switch presets and reweight stored standardized values without fetching or rescoring; it does not choose an AOI or run the pipeline.

## Running one AOI

Run from the repository root after `uv sync`:

```bash
uv run --no-sync python -m florida_mapper.pipeline \
  --bbox WEST SOUTH EAST NORTH \
  --region my_area \
  --target-crs EPSG:6439 \
  --preset low_assessed_value_connectivity
```

Replace the bbox values with four numeric WGS84 coordinates in west, south, east, north order. To use a polygon, pass `--aoi-file path/to/one_aoi.gpkg` and, if needed, `--aoi-layer layer_name` instead of `--bbox`. The polygon file should contain only the AOI for that run.

To reuse existing AOI extracts, add `--skip-fetch --skip-preflight`. This is a manual reuse option: the pipeline does not check whether those extracts are current. For the viewer, run:

```bash
uv run --no-sync python -m florida_mapper.server --region my_area
```

A standalone `viewer/my_area.html` is also written by the pipeline and can be opened directly. Raw downloads and generated outputs are ignored by Git, so a fresh clone does not include another machine's AOI data or viewer exports.

The viewer displays an export; it does not select or fetch an area of interest itself.

## Known issues and open findings

Carried forward from the 2026-12-01 audit and the 2026-12-02 demo preparation. Kept
deliberately: these are the caveats a reader needs before trusting a score.

- **Surface water has no coverage column.** A parcel that no FHD feature reaches records 0,
  which reads as a measured "no water" rather than "not measured". Every preset weights it 0,
  but the viewer offers it as a slider, so the caveat applies if a user turns it on.
- **`score_weight_coverage` counts only the indicators that survived the run.** An indicator
  dropped whole -- connectivity, say, when no conservation land lies within 20 km -- still
  leaves every parcel at 100% coverage.
- **A failed fetch leaves the previous extract in place**, and the pipeline then uses it.
- **Preflight approximates.** It estimates requests at `maxRecordCount` though the fetch
  batches at 500, and counts features by envelope (1,654 counted, 1,538 kept; the extra 116
  lie 0.7-84 m outside the AOI).
- **The viewer has one basemap.** A light theme over OpenStreetMap tiles was removed on
  2026-12-15 after OSM returned `403 Access blocked` for every tile: a page served from a file
  or from localhost does not satisfy their tile usage policy, and a browser cannot set the
  identifying User-Agent it asks for. Esri's dark canvas is the only basemap, and it has no
  tiles past zoom 16, so the source is capped there and MapLibre stretches them beyond it.
- **Two implementations of the scoring rules exist** -- `scoring.py` and the viewer's
  `app.js`. They are held together by tests that require exact agreement, not by construction.
  Those tests need Node and skip without it.

### Verification record

- Both Node scripts were run for the first time on 2026-12-14. `verify_scoring.mjs` on Upper
  Myakka: 318 scored on both sides, max score difference 0, zero class mismatches,
  32 / 64 / 222. `render_check.mjs` boots the standalone page, switches all three presets, and
  selects and clears a parcel.
- With Node and `jsdom` installed the suite is 84 passed, 0 skipped. Without Node it is
  82 passed, 2 skipped, which is how it runs on the development machine.
- Running them found a real defect: `render_check.mjs` loaded `jsdom` with a bare ESM import,
  which ignores `NODE_PATH`, while the test's probe used CommonJS `require`, which honours it.
  The probe reported jsdom present and the script then failed, so the test failed instead of
  skipping. It now loads jsdom through `createRequire`, matching `verify_scoring.mjs`.

### Decisions for the subject-matter lead

- Eligibility currently requires at least 5 acres and 10% combined natural cover and wetland.
  Validated on four AOIs; checked against local knowledge on none.
- `surface_water`: its direction, which FHD layer (5, 6 or 4), and a missing-data rule before
  it is weighted. `MapServer/5` returns 1 feature in the test AOI where layer 6 returns 377.
- Developed parcels can outscore agricultural ones; `lc_developed_ratio` with
  `direction = "lower"` is a candidate penalty.
- `natural_cover` and `wetland` overlap, so two weights partly measure the same ground.

## limitations

Parcel boundaries, conservation status, and environmental layers may have different dates, scales, and definitions. The overlap workflow flags parcels for review; it does not infer ownership, acquisition feasibility, or landowner willingness. Partial overlaps are retained for review. Confirm conservation status, parcel identifiers, and eligibility rules before using the results for any decision. Project serves as an preliminary prototype to guide parcel acquistion analysis. The pipeline was not completed to be performed on a statewide scale.
