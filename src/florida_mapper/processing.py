"""Initial parcel and conservation-land preprocessing."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd


def prepare_parcels(
    parcels_path: str | Path,
    protected_path: str | Path,
    *,
    parcel_id_column: str,
    target_crs: str,
) -> gpd.GeoDataFrame:
    """Repair, project, and flag parcels overlapping conservation lands.

    Parcels with partial protected-land overlap remain in the output and are
    explicitly flagged for review. This avoids silently dropping potentially
    eligible land before project eligibility rules have been decided.
    """
    parcels = gpd.read_file(parcels_path)
    protected = gpd.read_file(protected_path)

    if parcels.crs is None or protected.crs is None:
        raise ValueError("Both input layers must declare a coordinate reference system.")
    if parcel_id_column not in parcels.columns:
        raise ValueError(f"Parcel ID column {parcel_id_column!r} was not found.")

    parcels = parcels.loc[parcels.geometry.notna()].copy()
    protected = protected.loc[protected.geometry.notna()].copy()
    parcels.geometry = parcels.geometry.make_valid()
    protected.geometry = protected.geometry.make_valid()
    parcels = parcels.loc[~parcels.geometry.is_empty].to_crs(target_crs)
    protected = protected.loc[~protected.geometry.is_empty].to_crs(target_crs)

    protected_union = protected.geometry.union_all()
    parcels["parcel_area_sq_m"] = parcels.geometry.area
    parcels["protected_overlap_area_sq_m"] = parcels.geometry.intersection(protected_union).area
    parcels["protected_overlap_ratio"] = (
        parcels["protected_overlap_area_sq_m"] / parcels["parcel_area_sq_m"]
    ).fillna(0).clip(0, 1)
    parcels["protected_overlap"] = parcels["protected_overlap_ratio"] > 0
    # Small tolerance accounts for floating-point geometry operations.
    parcels["fully_protected"] = parcels["protected_overlap_ratio"] >= 1 - 1e-6
    parcels["eligible_for_review"] = ~parcels["fully_protected"]
    return parcels

