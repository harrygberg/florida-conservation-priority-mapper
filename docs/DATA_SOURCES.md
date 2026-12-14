# Data sources and fetch behavior

The fetch command writes AOI-specific GeoPackages and JSON metadata sidecars under `data/raw/fetched/<region>/`. Raw downloads and generated outputs are excluded from Git.

| Dataset | Publisher and access method | Current use | Output |
|---|---|---|---|
| Florida statewide parcels | Florida statewide cadastral ArcGIS FeatureServer | Spatial query by AOI. The standalone fetch defaults to identifier fields; the full pipeline requests the `scoring` field set, including `DOR_UC`, `LND_VAL`, and `LND_SQFOOT` | `parcels.gpkg`, layer `parcels` |
| Statewide land use / land cover | FDEP/WMD FLUCCS ArcGIS FeatureServer | Spatial query by AOI; used for parcel-level FLUCCS area shares | `statewide_landcover.gpkg`, layer `statewide_landcover` |
| Florida Hydrography Dataset 24K Area | FDEP ArcGIS MapServer layer 5 | Spatial query by AOI; provides polygon features for the current surface-water share. FHD flowlines and other area layers are not fetched | `fhd_24k_areas.gpkg`, layer `fhd_24k_areas` |
| Florida Conservation Lands / Florida Managed Areas (FLMA) | Florida Natural Areas Inventory versioned ZIP | Download statewide archive if that version is not cached; locally subset whole features intersecting an AOI buffered by 20 km | `fnai_flma.gpkg`, layer `fnai_flma` |

## AOI and data handling

- An AOI is supplied as a WGS84 bbox or a polygon file. The file loader reads all valid geometries in the chosen layer as one AOI; county-by-county selection and orchestration are not built in.
- ArcGIS requests use the AOI envelope to retrieve candidate object IDs, then fetch features in batches and retain only features intersecting the exact AOI locally.
- Parcel, land-cover, and hydrography queries use the exact AOI. Only FNAI conservation data use the 20 km buffered AOI. Parcel selection and scoring remain bounded by the original AOI.
- Features are retained whole when they intersect their search geometry; they are not clipped to AOI or buffer boundaries. Fetch outputs use EPSG:4326; area and distance calculations later use a suitable projected CRS.
- The versioned FNAI ZIP is reused when it is already cached. ArcGIS sources are fetched again on a normal fetch run. `--skip-fetch` reuses the local extracts, but there is no automatic freshness check.
- A failed source fetch can leave an earlier extract for that region on disk. The pipeline reports source failures but may use an existing extract if one is present, so check the sidecar metadata and retrieval date when reusing data.
- If no conservation features intersect the buffered AOI, the fetcher writes a valid empty conservation GeoPackage. This is a successful zero-feature result; an actual request or archive failure is not.

## Analysis status

The pipeline measures parcel overlap with conservation lands, FLUCCS area shares, an FHD surface-water share, distance to nearby conservation lands, parcel area, and assessed land value per acre when scoring fields are available. Eligibility, standardisation, weighted scoring, and browser export are implemented. The active 5-acre and 10% combined natural-cover/wetland thresholds and preset weights are documented in [SCORING.md](SCORING.md).

The currently fetched FHD source is **MapServer/5, FHD 24K Area**. It is a narrower hydrography area class, not a general inventory of all waterbodies and streams. The resulting surface-water share is configured at weight zero. Changing to MapServer/6 Waterbody requires checking its overlap with FLUCCS wetlands to avoid duplicating the wetland signal. Flowline measures from MapServer/4 are not implemented.

A level-2/level-3 FLUCCS crosswalk, flowline indicators, automated county runs, source freshness checks for ArcGIS data, and weight/threshold sensitivity analysis remain future work.

## Parcel attribute fields

`--parcel-fields identifiers` requests `PARCEL_ID`, `PARCELNO`, and `CO_NO`. `--parcel-fields scoring` adds `DOR_UC`, `PA_UC`, `JV`, `LND_VAL`, `LND_SQFOOT`, `NO_BULDNG`, `OWN_STATE_`, and `ASMNT_YR`. The standalone fetch command defaults to `identifiers`; the pipeline defaults to `scoring` because eligibility uses `DOR_UC` and valuation is available for the cost preset.

`DOR_UC` is the statewide three-character use code and is comparable across Florida counties. `PA_UC` is county-defined and must not be treated as a statewide classification. Optional field completeness can vary among county property appraisers; check fields before relying on them in a new AOI.
