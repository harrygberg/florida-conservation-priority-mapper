# Project overview

## Purpose and current status

The Florida Conservation Priority Mapper is a screening prototype for comparing parcels with potential conservation value. For one user-defined area of interest (AOI), it fetches public spatial data, measures parcel indicators, applies eligibility and scoring rules, and exports an interactive browser map. A score is a planning aid; it is not a purchase recommendation, a legal determination, or evidence of owner willingness to sell.

The end-to-end workflow is implemented for one AOI per run. County-by-county statewide automation, source freshness checks, a statewide comparison scale, and validation across multiple AOIs are not implemented yet.

## Current workflow

1. **Define one AOI.** Use a WGS84 bounding box or a polygon file. When a file is used, the loader reads every usable geometry in the selected layer and treats them together as the AOI; it does not select a county by name.
2. **Fetch sources.** The pipeline queries the statewide parcel, DEP land-cover, and DEP FHD 24K Area services. It obtains FNAI Florida Managed Areas from a versioned statewide ZIP and subsets the conservation features to a 20 km buffer around the AOI. Parcel selection remains on the original AOI.
3. **Prepare parcels.** Geometries are repaired, reprojected to a projected CRS, and measured against the union of nearby conservation features. Fully protected parcels are excluded; partial overlaps are retained.
4. **Measure indicators and screen candidates.** The pipeline measures land-cover shares, surface-water share, distance to conservation lands, parcel area, and assessed land value per acre when those fields are present. Eligibility is applied before standardisation and scoring.
5. **Score and export.** The pipeline standardises measurable indicators, calculates a weighted score and class, writes GeoPackages, and exports a GeoJSON plus a standalone HTML viewer.

ArcGIS queries use the AOI envelope to find candidate features, then filter returned features locally against the exact AOI geometry. Features are retained whole when they intersect the AOI; they are not clipped to the boundary. Fetch outputs use EPSG:4326. Area and distance calculations require a projected analysis CRS.

## Current eligibility and scoring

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

## Current limitations and next steps

1. **Validate the rules and weights.** Compare threshold combinations and preset rankings across AOIs with different land-cover and parcel patterns; review top candidates with conservation expertise and, where suitable, an independent priority dataset. There is no ground-truth accuracy measure yet.
2. **Create statewide operations.** Choose and document a county-boundary source, add a county-by-county runner with resumable failures, and define a common statewide scoring reference. Current AOI percentiles cannot be combined as statewide ranks.
3. **Add source freshness checks.** ArcGIS layers are fetched again on ordinary runs. `--skip-fetch` can reuse existing extracts, and the versioned FNAI ZIP is cached, but there is no general freshness policy or force-refresh command.
4. **Improve the indicator set.** The current FHD Area polygon layer is a limited surface-water measure and is not weighted. Flowline measures, a deeper FLUCCS crosswalk, and independently sourced habitat or resilience indicators remain possible additions.
5. **Review spatial edge cases.** Partial conservation overlaps are scored using the whole parcel; parcel-to-parcel overlaps are not resolved.

No code or repository components are removed as part of this documentation update. Potentially optional or overlapping components are listed separately in the change summary for review.
