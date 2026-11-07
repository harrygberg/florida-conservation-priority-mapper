"""Spatially filtered parcel and conservation-land preprocessing."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Sequence

import geopandas as gpd
import pyogrio
from pyproj import CRS, Transformer


DEFAULT_PARCEL_COLUMNS = ("PARCELNO", "CO_NO")


def _county_where(column: str, value: str) -> str:
    """Build a safely quoted OGR SQL equality filter for a county field."""
    field = '"' + column.replace('"', '""') + '"'
    text = str(value).strip()
    try:
        number = float(text)
        if not math.isfinite(number):
            raise ValueError
        sql_value = text
    except ValueError:
        sql_value = "'" + text.replace("'", "''") + "'"
    return f"{field} = {sql_value}"


def prepare_parcels(
    parcels_path: str | Path,
    protected_path: str | Path,
    *,
    parcel_id_column: str,
    target_crs: str,
    parcel_layer: str | None = None,
    protected_layer: str | None = None,
    parcel_columns: Sequence[str] = (),
    county_column: str | None = None,
    county_value: str | None = None,
) -> gpd.GeoDataFrame:
    """Repair, project, and flag parcels overlapping nearby conservation lands.

    The parcel source is read with a small attribute allowlist by default.
    Conservation features are filtered by the parcel extent in their source
    CRS before their geometries are read, repaired, projected, and combined.
    For statewide inputs, pass a county field and value to load one county per
    run and keep memory use bounded.
    """
    if (county_column is None) != (county_value is None):
        raise ValueError("Provide both county_column and county_value, or neither.")

    parcel_info = pyogrio.read_info(parcels_path, layer=parcel_layer)
    available_fields = set(parcel_info["fields"])
    if parcel_id_column not in available_fields:
        raise ValueError(f"Parcel ID column {parcel_id_column!r} was not found.")
    if county_column and county_column not in available_fields:
        raise ValueError(f"County column {county_column!r} was not found.")

    requested_fields = list(dict.fromkeys(
        [parcel_id_column, *DEFAULT_PARCEL_COLUMNS, *parcel_columns]
        + ([county_column] if county_column else [])
    ))
    unknown_fields = set(parcel_columns) - available_fields
    if unknown_fields:
        raise ValueError(f"Requested parcel columns were not found: {sorted(unknown_fields)}")
    selected_fields = [name for name in requested_fields if name in available_fields]

    read_options: dict[str, object] = {
        "layer": parcel_layer,
        "columns": selected_fields,
    }
    if county_column is not None and county_value is not None:
        read_options["where"] = _county_where(county_column, county_value)

    parcels = gpd.read_file(parcels_path, **read_options)
    if parcels.empty:
        raise ValueError("No parcel features matched the requested input and county filter.")
    if parcels.crs is None:
        raise ValueError("The parcel layer must declare a coordinate reference system.")

    parcels = parcels.loc[parcels.geometry.notna()].copy()
    parcels.geometry = parcels.geometry.make_valid()
    parcels = parcels.loc[~parcels.geometry.is_empty].copy()
    if parcels.empty:
        raise ValueError("The parcel layer contains no usable polygon geometries.")

    parcel_ids = parcels[parcel_id_column].astype("string").str.strip()
    missing_ids = parcel_ids.isna() | parcel_ids.eq("")
    parcels["parcel_id_missing"] = missing_ids
    parcels["parcel_id_duplicate"] = parcel_ids.duplicated(keep=False) & ~missing_ids
    # Unique within this processing batch, including rows with missing or
    # repeated source IDs. This is not a persistent ID across source releases.
    parcels["analysis_row_id"] = range(1, len(parcels) + 1)

    output_crs = CRS.from_user_input(target_crs)
    if not output_crs.is_projected:
        raise ValueError("target_crs must be a projected CRS for area calculations.")
    if not output_crs.axis_info or not output_crs.axis_info[0].unit_conversion_factor:
        raise ValueError("target_crs must use a linear unit convertible to metres.")
    metres_per_unit = output_crs.axis_info[0].unit_conversion_factor
    parcels = parcels.to_crs(output_crs)

    protected_info = pyogrio.read_info(protected_path, layer=protected_layer)
    if not protected_info["crs"]:
        raise ValueError("The conservation-land layer must declare a coordinate reference system.")
    protected_source_crs = CRS.from_user_input(protected_info["crs"])
    source_bounds = Transformer.from_crs(
        parcels.crs, protected_source_crs, always_xy=True
    ).transform_bounds(*parcels.total_bounds, densify_pts=21)

    protected = gpd.read_file(
        protected_path,
        layer=protected_layer,
        bbox=source_bounds,
        columns=[],
    )
    if protected.crs is None:
        raise ValueError("The conservation-land layer must declare a coordinate reference system.")
    protected = protected.loc[protected.geometry.notna()].copy()
    if not protected.empty:
        protected.geometry = protected.geometry.make_valid()
        protected = protected.loc[~protected.geometry.is_empty].to_crs(output_crs)

    parcels["parcel_area_sq_m"] = parcels.geometry.area * metres_per_unit**2
    if protected.empty:
        parcels["protected_overlap_area_sq_m"] = 0.0
    else:
        # The source read is spatially filtered, so this union is limited to
        # conservation features near the current county/locality.
        protected_union = protected.geometry.union_all()
        parcels["protected_overlap_area_sq_m"] = (
            parcels.geometry.intersection(protected_union).area * metres_per_unit**2
        )

    parcels["protected_overlap_ratio"] = (
        parcels["protected_overlap_area_sq_m"] / parcels["parcel_area_sq_m"]
    ).fillna(0).clip(0, 1)
    parcels["protected_overlap"] = parcels["protected_overlap_ratio"] > 0
    # Small tolerance accounts for floating-point geometry operations.
    parcels["fully_protected"] = parcels["protected_overlap_ratio"] >= 1 - 1e-6
    parcels["eligible_for_review"] = ~parcels["fully_protected"]
    return parcels

