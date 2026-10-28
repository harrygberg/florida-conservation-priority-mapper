# Florida Conservation Priority Mapper

A reproducible GIS workflow for exploring unprotected Florida parcels with potential conservation value. The first milestone is intentionally small: load one county's parcels and Florida conservation lands, validate and align the layers, identify parcels that overlap protected lands, and export an eligible parcel layer for later scoring.

This project is a planning aid and screening tool. A score is not a recommendation or decision to acquire a conservation easement.

## Getting started

Requirements: Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
```

Put source datasets under `data/raw/` (kept out of Git), then run:

```bash
uv run python -m florida_mapper --parcels data/raw/parcels.gpkg --protected data/raw/conservation_lands.gpkg --target-crs EPSG:YOUR_METRIC_PROJECTED_CRS --output data/processed/eligible_parcels.gpkg
```

The input files should each contain a polygon layer with a parcel identifier in the parcel dataset. Replace the CRS placeholder with an appropriate projected CRS in metres for your study county. The command repairs invalid geometries, projects both layers, calculates protected-land overlap area and ratio, and writes the parcel layer with overlap and review fields. Fully covered parcels are flagged using a small geometry tolerance; partially overlapping parcels remain eligible for review. Confirm that this matches your study's eligibility rules before scoring.

## Data sources to investigate

- Florida statewide parcels: Florida Geospatial Open Data Portal. Begin with one county extract rather than the statewide file.
- Florida conservation lands: Florida Natural Areas Inventory (FNAI) managed-area boundaries.
- Later additions: Florida Cooperative Land Cover (FWC), Florida Ecological Greenways Network, wetlands/floodplains, and a documented development-pressure layer.

Before using or redistributing data, record the source URL, retrieval date, version/date, license or terms, and any processing notes in `data/README.md`. Do not commit raw or restricted datasets.

## First milestones

1. Obtain parcel and FNAI layers for one county and record their provenance.
2. Run the preprocessing command and inspect the output and data-quality counts.
3. Add land-cover, connectivity, and hydrology indicators.
4. Standardize indicators and implement configurable, documented weights.
5. Add scenario comparisons, maps, exports, and source-update detection.

## Layout

```text
src/florida_mapper/   reusable processing code and command line entry point
data/raw/             downloaded source data (ignored by Git)
data/processed/       derived data (ignored by Git)
docs/                 methods and data provenance notes
```

## Limitations

Parcel boundaries, conservation status, and environmental layers may have different dates, scales, and definitions. The first workflow reports overlaps for review; it does not infer ownership, acquisition feasibility, or landowner willingness. Use an appropriate projected CRS for the county before calculating area or distance.
