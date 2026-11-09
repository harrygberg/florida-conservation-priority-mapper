"""Florida statewide parcel source adapter."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd

from .arcgis import fetch_arcgis_layer

PARCEL_LAYER_URL = (
    "https://services9.arcgis.com/Gh9awoU677aKree0/arcgis/rest/services/"
    "Florida_Statewide_Cadastral/FeatureServer/0"
)
PARCEL_FIELDS = ("PARCEL_ID", "PARCELNO", "CO_NO")


def fetch_parcels(aoi: gpd.GeoDataFrame, output_path: Path) -> tuple[int, Path]:
    """Fetch only parcel IDs, parcel numbers, county code, and geometry for an AOI."""
    return fetch_arcgis_layer(
        layer_url=PARCEL_LAYER_URL,
        aoi=aoi,
        output_path=output_path,
        output_layer="parcels",
        out_fields=PARCEL_FIELDS,
        source_name="Florida Statewide Parcels (FGIO/FDOR)",
    )
