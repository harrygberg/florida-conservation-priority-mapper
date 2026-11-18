"""Florida statewide parcel source adapter."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import geopandas as gpd

from .arcgis import fetch_arcgis_layer

PARCEL_LAYER_URL = (
    "https://services9.arcgis.com/Gh9awoU677aKree0/arcgis/rest/services/"
    "Florida_Statewide_Cadastral/FeatureServer/0"
)
PARCEL_FIELDS = ("PARCEL_ID", "PARCELNO", "CO_NO")

# Attributes the scoring step can use, beyond the identifiers above. The cadastral service
# publishes 122 NAL fields; these are the ones the composite score and the eligibility filter
# read. Requesting them is opt-in because it widens every parcel request.
#
#   DOR_UC      statewide 3-character use code; comparable across all 67 counties and the
#               basis of any use-based eligibility filter. PA_UC is county-defined and is
#               NOT comparable statewide, so it is carried for reference only.
#   LND_VAL     land-only assessed value, for cost per acre
#   JV          just value (the appraiser's market-value opinion)
#   LND_SQFOOT  source acreage, as a cross-check on the geometric area
#   NO_BULDNG   building count; zero means undeveloped
#   OWN_STATE_  owner's state; out-of-state ownership is a common willing-seller proxy
#   ASMNT_YR    assessment roll year, so a run records which roll it used
PARCEL_SCORING_FIELDS = (
    *PARCEL_FIELDS,
    "DOR_UC",
    "PA_UC",
    "JV",
    "LND_VAL",
    "LND_SQFOOT",
    "NO_BULDNG",
    "OWN_STATE_",
    "ASMNT_YR",
)

FIELD_SETS = {"identifiers": PARCEL_FIELDS, "scoring": PARCEL_SCORING_FIELDS}


def fetch_parcels(
    aoi: gpd.GeoDataFrame,
    output_path: Path,
    fields: Sequence[str] = PARCEL_FIELDS,
) -> tuple[int, Path]:
    """Fetch parcels intersecting an AOI with the requested attribute set.

    Defaults to identifiers and geometry only, which is what the preprocessing step needs.
    Pass ``PARCEL_SCORING_FIELDS`` to also retrieve the valuation and use-code attributes the
    scoring step reads.
    """
    return fetch_arcgis_layer(
        layer_url=PARCEL_LAYER_URL,
        aoi=aoi,
        output_path=output_path,
        output_layer="parcels",
        out_fields=tuple(fields),
        source_name="Florida Statewide Parcels (FGIO/FDOR)",
    )
