# Data sources and fetch outputs

The fetch command writes AOI-specific GeoPackages and JSON metadata sidecars under `data/raw/fetched/<region>/`. Raw downloads and generated outputs are excluded from Git.

| Dataset | Publisher/access | Selection | Output |
|---|---|---|---|
| Statewide parcels | Florida statewide cadastral ArcGIS FeatureServer | Spatially queried by AOI; only `PARCEL_ID`, `PARCELNO`, and `CO_NO` plus geometry are requested | `parcels.gpkg`, layer `parcels` |
| Statewide land use / land cover | FDEP/WMD statewide FLUCCS ArcGIS FeatureServer | Spatially queried by AOI; thematic source attributes retained | `statewide_landcover.gpkg`, layer `statewide_landcover` |
| Florida Hydrography Dataset (FHD) 24K areas | FDEP ArcGIS MapServer area polygon layer | Spatially queried by AOI; does not yet fetch FHD line/flowline layers | `fhd_24k_areas.gpkg`, layer `fhd_24k_areas` |
| Florida Conservation Lands / Florida Managed Areas (FLMA) | Florida Natural Areas Inventory versioned ZIP | Download statewide ZIP if that version is not cached, then locally subset complete features intersecting AOI | `fnai_flma.gpkg`, layer `fnai_flma` |

## AOI and data handling

- AOIs are supplied independently from parcel data, as a polygon file with a declared CRS or as a WGS84 bbox.
- Bbox order is west, south, east, north, in decimal degrees.
- ArcGIS calls first use an AOI envelope to obtain candidate object IDs, retrieve features in batches, then filter candidates locally against the exact AOI geometry.
- FNAI's full archive is stored under `data/raw/fetched/_source_cache/` and reused by version. FNAI features are subset locally because this FLMA download is not requested through the shared ArcGIS query helper.
- Features are retained whole when they intersect the AOI; they are not cut to county or bbox edges.
- Fetch extracts use EPSG:4326. Reproject to a suitable projected CRS before area or distance analysis.
- If a source has no features intersecting an AOI, it reports a failure and does not create that source's GeoPackage. Successful outputs from other requested sources are retained.
- ArcGIS source outputs are currently fetched again each time the command runs. FNAI's versioned ZIP is reused when already cached, but the AOI-specific extract is rebuilt.

## Analysis status

The current processing step only computes parcel overlap with conservation lands. Parcel-level land-cover and hydrology measures, FLUCCS classification crosswalks, score standardization, and environmental weights remain to be designed and implemented.

