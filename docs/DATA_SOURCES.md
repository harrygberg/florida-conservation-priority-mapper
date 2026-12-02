# Data sources and fetch outputs

The fetch command writes AOI-specific GeoPackages and JSON metadata sidecars under `data/raw/fetched/<region>/`. Raw downloads and generated outputs are excluded from Git.

| Dataset | Publisher/access | Selection | Output |
|---|---|---|---|
| Statewide parcels | Florida statewide cadastral ArcGIS FeatureServer | Spatially queried by AOI. `--parcel-fields identifiers` requests `PARCEL_ID`, `PARCELNO` and `CO_NO` only; `scoring`, which the pipeline uses by default, adds the valuation and use-code fields listed below | `parcels.gpkg`, layer `parcels` |
| Statewide land use / land cover | FDEP/WMD statewide FLUCCS ArcGIS FeatureServer | Spatially queried by AOI; thematic source attributes retained | `statewide_landcover.gpkg`, layer `statewide_landcover` |
| Florida Hydrography Dataset (FHD) 24K areas | FDEP ArcGIS MapServer area polygon layer (`MapServer/5`) | Spatially queried by AOI; does not yet fetch FHD line/flowline layers | `fhd_24k_areas.gpkg`, layer `fhd_24k_areas` |
| Florida Conservation Lands / Florida Managed Areas (FLMA) | Florida Natural Areas Inventory versioned ZIP | Download statewide ZIP if that version is not cached, then locally subset complete features intersecting an AOI buffered by 20 km | `fnai_flma.gpkg`, layer `fnai_flma` |

### Known issue: the FHD layer in use is too narrow

`MapServer/5` is **FHD 24K Area**, which holds wide river-reach polygons only, not waterbodies in general. Measured in the Hillsborough River test AOI on 2026-11-18, the service's layers returned:

| Layer | Features in AOI |
|---|---|
| 5: FHD 24K Area (currently fetched) | **1** |
| 6: FHD 24K Waterbody | **377** |
| 4: FHD 24K Flowline | **139** |
| 3: FHD 24K Line | 0 |

The single Area feature covered 78.7 acres and intersected 2 of 1,074 eligible parcels, giving `hydro_surface_water_ratio` three distinct values across the dataset. The indicator cannot separate parcels and is held at weight zero.

`MapServer/6` (Waterbody) is the general polygon layer: 377 features and 12,943 acres in the same AOI. Note its composition before adopting it - 306 of those 377 are FTYPE 466 (swamp/marsh), which overlaps FLUCCS 6000 wetlands (19,290 acres in the same AOI), so it would partly re-measure the existing wetland indicator.

`MapServer/4` (Flowline) is the stream network as polylines with a `LENGTHKM` field. Nothing else in the pipeline measures streams, so it is the addition that would contribute new information, but it needs a length- or distance-based indicator rather than an area share.
## AOI and data handling

- AOIs are supplied independently from parcel data, as a polygon file with a declared CRS or as a WGS84 bbox.
- Bbox order is west, south, east, north, in decimal degrees.
- ArcGIS calls first use an AOI envelope to obtain candidate object IDs, retrieve features in batches, then filter candidates locally against the exact AOI geometry.
- FNAI's full archive is stored under `data/raw/fetched/_source_cache/` and reused by version. FNAI features are subset locally because this FLMA download is not requested through the shared ArcGIS query helper.
- Parcel, land-cover and hydrography queries use the exact AOI. Only FNAI conservation search uses a 20 km buffer around the AOI, created in a projected CRS; parcel selection and scoring boundaries are unchanged.
- Features are retained whole when they intersect their search geometry; they are not cut to county, bbox, or buffer edges.
- Fetch extracts use EPSG:4326. Reproject to a suitable projected CRS before area or distance analysis.
- If a source has no features intersecting an AOI, it reports a failure and does not create that source's GeoPackage. Successful outputs from other requested sources are retained. So is an extract from an earlier run of the same `--region`: a failed fetch leaves it in place, and the pipeline then uses it, reporting only that the fetch failed.
- If no conservation features intersect the buffered AOI, the fetch writes a valid empty conservation GeoPackage. This is a successful zero-feature result; fetch errors still report failure and do not produce a valid extract.
- ArcGIS source outputs are currently fetched again each time the command runs. FNAI's versioned ZIP is reused when already cached, but the AOI-specific extract is rebuilt.

## Analysis status

Processing computes parcel overlap with conservation lands. Parcel-level indicators, standardization and weighted scoring are implemented in `src/florida_mapper/indicators.py` and `src/florida_mapper/scoring.py`, configured by `config/indicators.toml` and documented in [SCORING.md](SCORING.md).

Measured per parcel: share of area in each grouped FLUCCS level-1 class, share under mapped surface water, distance to the nearest conservation land, area in acres, and assessed land value per acre when the parcel fetch requested the valuation fields. The land-cover shares carry a coverage column, and below the coverage threshold they are recorded as missing rather than zero. The surface-water share has no coverage column: a parcel that no FHD feature reaches records 0, which reads as measured "no water" even though the FHD layer in use maps very little water (see the known issue above).

The pipeline's last stage exports the scored layer to `viewer/data/<region>.geojson` for the browser viewer. Only the standardised values and a few raw measurements travel; see [SCORING.md](SCORING.md).

Not yet implemented: a FLUCCS level-2/level-3 crosswalk (only level 1 is grouped today), FHD line/flowline measures, and weight-sensitivity validation.

## Parcel attribute fields

`--parcel-fields identifiers` requests `PARCEL_ID`, `PARCELNO` and `CO_NO` only. `--parcel-fields scoring` adds `DOR_UC`, `PA_UC`, `JV`, `LND_VAL`, `LND_SQFOOT`, `NO_BULDNG`, `OWN_STATE_` and `ASMNT_YR`. The standalone fetch command defaults to `identifiers`; the pipeline defaults to `scoring`, because eligibility needs `DOR_UC`.

`DOR_UC` is the statewide 3-character use code and is comparable across all 67 counties; it drives eligibility. `PA_UC` is county-defined, often blank, and must not be scored on. Blank string fields in this source are returned as a single space rather than NULL.

Field population varies by county property appraiser. In a Hillsborough test AOI, `DOR_UC`, `JV`, `LND_VAL`, `LND_SQFOOT` and `ASMNT_YR` were fully populated while `OWN_STATE_` was empty on every record. Check population for the chosen county before weighting an indicator on a field.

