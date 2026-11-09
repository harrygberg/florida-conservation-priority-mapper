"""DEP Florida Hydrography Dataset source adapters."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd

from .arcgis import fetch_arcgis_layer

FHD_24K_AREA_URL = "https://ca.dep.state.fl.us/arcgis/rest/services/OpenData/FHD/MapServer/5"


def fetch_fhd_areas(aoi: gpd.GeoDataFrame, output_path: Path) -> tuple[int, Path]:
    """Fetch FHD 24K area features by independent AOI."""
    return fetch_arcgis_layer(
        layer_url=FHD_24K_AREA_URL,
        aoi=aoi,
        output_path=output_path,
        output_layer="fhd_24k_areas",
        out_fields="*",
        source_name="Florida Hydrography Dataset 24K Area (FDEP)",
    )
