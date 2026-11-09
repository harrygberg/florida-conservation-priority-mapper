"""DEP statewide FLUCCS land-use/land-cover source adapter."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd

from .arcgis import fetch_arcgis_layer

LANDCOVER_LAYER_URL = (
    "https://services.arcgis.com/rD2ylXRs80UroD90/arcgis/rest/services/"
    "Statewide_Land_Use_FLUCCS/FeatureServer/24"
)


def fetch_landcover(aoi: gpd.GeoDataFrame, output_path: Path) -> tuple[int, Path]:
    """Fetch current statewide land-cover polygons that intersect an AOI."""
    return fetch_arcgis_layer(
        layer_url=LANDCOVER_LAYER_URL,
        aoi=aoi,
        output_path=output_path,
        output_layer="statewide_landcover",
        out_fields="*",
        source_name="Statewide Land Use Land Cover (FDEP/WMD compilation)",
    )
