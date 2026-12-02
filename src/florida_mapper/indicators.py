"""Parcel-level environmental indicators.

Each function takes parcels already prepared by :func:`florida_mapper.processing.prepare_parcels`
(repaired, projected, carrying ``analysis_row_id`` and ``parcel_area_sq_m``) and returns a copy
with indicator columns added. Source layers are read with a bounding-box filter in their own CRS
and reprojected to the parcel CRS, matching the approach in ``processing.py``.

Every area-share indicator is paired with a coverage column. Coverage matters because an absent
source polygon and a measured zero are not the same thing: a parcel the land-cover layer simply
does not reach would otherwise record ``natural_ratio = 0`` and read as fully developed. Where
coverage falls below a threshold the indicators are set to NaN so the scoring step can exclude
them for that parcel rather than scoring a guess.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
from pyproj import CRS, Transformer

from .aoi import CONNECTIVITY_SEARCH_RADIUS_M

ROW_ID = "analysis_row_id"
AREA_COLUMN = "parcel_area_sq_m"

# FLUCCS level 1 -> indicator group. Confirmed against the live service on 2026-11-18:
# the layer publishes exactly these nine level-1 codes, plus nulls.
FLUCCS_LEVEL1_GROUPS: dict[int, str] = {
    1000: "developed",    # URBAN AND BUILT-UP
    2000: "working",      # AGRICULTURE
    3000: "natural",      # RANGELAND
    4000: "natural",      # UPLAND FORESTS
    5000: "water",        # WATER
    6000: "wetland",      # WETLANDS
    7000: "other",        # BARREN LAND
    8000: "developed",    # TRANSPORTATION, COMMUNICATION AND UTILITIES
    9000: "other",        # SPECIAL CLASSIFICATIONS
}

# Keep natural cover and wetland measures mutually exclusive.
NATURAL_GROUPS = ("natural",)

LANDCOVER_RATIO_COLUMNS = (
    "lc_natural_ratio",
    "lc_wetland_ratio",
    "lc_working_ratio",
    "lc_developed_ratio",
    "lc_water_ratio",
)

DEFAULT_MIN_COVERAGE = 0.5


def _read_clipped(
    source_path: str | Path,
    layer: str | None,
    target: gpd.GeoDataFrame,
    columns: list[str] | None = None,
    buffer_m: float = 0.0,
) -> gpd.GeoDataFrame:
    """Read a source layer limited to the target extent, optionally expanded in metres."""
    info = pyogrio.read_info(source_path, layer=layer)
    if not info["crs"]:
        raise ValueError(f"{Path(source_path).name} must declare a coordinate reference system.")
    source_crs = CRS.from_user_input(info["crs"])
    target_bounds = target.total_bounds
    if buffer_m:
        if buffer_m < 0:
            raise ValueError("buffer_m must be non-negative.")
        metres_per_unit = _require_measurable(target)
        delta = buffer_m / metres_per_unit
        target_bounds = (
            target_bounds[0] - delta,
            target_bounds[1] - delta,
            target_bounds[2] + delta,
            target_bounds[3] + delta,
        )
    bounds = Transformer.from_crs(target.crs, source_crs, always_xy=True).transform_bounds(
        *target_bounds, densify_pts=21
    )

    read_kwargs: dict[str, object] = {"layer": layer, "bbox": bounds}
    if columns is not None:
        available = set(info["fields"])
        missing = set(columns) - available
        if missing:
            raise ValueError(
                f"{Path(source_path).name} is missing expected columns: {sorted(missing)}"
            )
        read_kwargs["columns"] = columns

    frame = gpd.read_file(source_path, **read_kwargs)
    frame = frame.loc[frame.geometry.notna()].copy()
    if frame.empty:
        return frame.to_crs(target.crs) if frame.crs else frame
    frame.geometry = frame.geometry.make_valid()
    frame = frame.loc[~frame.geometry.is_empty].copy()
    if frame.empty:
        return frame
    return frame.to_crs(target.crs)


def _area_share_by_group(
    parcels: gpd.GeoDataFrame,
    pieces: gpd.GeoDataFrame,
    group_column: str,
    metres_per_unit: float,
) -> pd.DataFrame:
    """Intersect parcels with grouped polygons and return area shares per parcel."""
    dissolved = pieces.dissolve(by=group_column, as_index=False)[[group_column, "geometry"]]
    overlay = gpd.overlay(
        parcels[[ROW_ID, "geometry"]], dissolved, how="intersection", keep_geom_type=True
    )
    if overlay.empty:
        return pd.DataFrame(index=parcels[ROW_ID], dtype="float64")
    overlay["piece_area"] = overlay.geometry.area * metres_per_unit**2
    wide = (
        overlay.pivot_table(
            index=ROW_ID, columns=group_column, values="piece_area", aggfunc="sum", fill_value=0.0
        )
        .reindex(parcels[ROW_ID])
        .fillna(0.0)
    )
    return wide


def _metres_per_unit(frame: gpd.GeoDataFrame) -> float:
    """Return metres per CRS unit, rejecting anything that cannot measure area."""
    if frame.crs is None:
        raise ValueError("Indicators require parcels with a declared CRS.")
    crs = CRS.from_user_input(frame.crs)
    if not crs.is_projected:
        raise ValueError("Indicators require parcels in a projected CRS.")
    factor = crs.axis_info[0].unit_conversion_factor if crs.axis_info else None
    if not factor:
        raise ValueError("Indicators require a CRS with a linear unit convertible to metres.")
    return factor


def _require_measurable(parcels: gpd.GeoDataFrame) -> float:
    """Validate the parcel frame before any source layer is read.

    Checked up front rather than lazily: a geographic CRS only trips the area maths when a
    source layer happens to overlap, so a late check passes silently on the runs where no
    features are returned and produces square-degree areas on the runs where some are.
    """
    for column in (ROW_ID, AREA_COLUMN):
        if column not in parcels.columns:
            raise ValueError(
                f"Parcels must carry {column!r}; run florida_mapper.processing.prepare_parcels first."
            )
    return _metres_per_unit(parcels)


def add_landcover_indicators(
    parcels: gpd.GeoDataFrame,
    landcover_path: str | Path,
    *,
    layer: str | None = None,
    level1_column: str = "FLUCCS_L1",
    min_coverage: float = DEFAULT_MIN_COVERAGE,
) -> gpd.GeoDataFrame:
    """Add the share of each parcel covered by grouped FLUCCS level-1 classes.

    Adds ``lc_*_ratio`` columns, ``lc_coverage_ratio`` (how much of the parcel the land-cover
    layer accounts for) and ``lc_unclassified_ratio`` (covered, but with a null or unmapped
    FLUCCS code). Where coverage is below ``min_coverage`` the ratio columns are set to NaN.
    """
    result = parcels.copy()
    metres_per_unit = _require_measurable(result)
    cover = _read_clipped(landcover_path, layer, result, columns=[level1_column])

    for column in (*LANDCOVER_RATIO_COLUMNS, "lc_unclassified_ratio"):
        result[column] = np.nan
    result["lc_coverage_ratio"] = 0.0

    if cover.empty:
        return result

    codes = pd.to_numeric(cover[level1_column], errors="coerce")
    cover["indicator_group"] = codes.map(FLUCCS_LEVEL1_GROUPS).fillna("unclassified")

    shares = _area_share_by_group(result, cover, "indicator_group", metres_per_unit)
    if shares.empty:
        return result

    area = result.set_index(ROW_ID)[AREA_COLUMN]
    fractions = shares.div(area, axis=0).clip(lower=0.0)

    def share(*groups: str) -> pd.Series:
        present = [g for g in groups if g in fractions.columns]
        if not present:
            return pd.Series(0.0, index=fractions.index)
        return fractions[present].sum(axis=1)

    coverage = fractions.sum(axis=1).clip(upper=1.0)
    computed = {
        "lc_natural_ratio": share(*NATURAL_GROUPS),
        "lc_wetland_ratio": share("wetland"),
        "lc_working_ratio": share("working"),
        "lc_developed_ratio": share("developed"),
        "lc_water_ratio": share("water"),
        "lc_unclassified_ratio": share("unclassified"),
    }

    usable = coverage >= min_coverage
    row_index = result[ROW_ID]
    for column, values in computed.items():
        aligned = values.reindex(row_index).to_numpy()
        mask = usable.reindex(row_index).fillna(False).to_numpy()
        result[column] = np.where(mask, np.clip(aligned, 0.0, 1.0), np.nan)
    result["lc_coverage_ratio"] = coverage.reindex(row_index).fillna(0.0).to_numpy()
    return result


def add_hydrography_indicators(
    parcels: gpd.GeoDataFrame,
    hydrography_path: str | Path,
    *,
    layer: str | None = None,
) -> gpd.GeoDataFrame:
    """Add ``hydro_surface_water_ratio``: the share of each parcel under mapped surface water."""
    result = parcels.copy()
    metres_per_unit = _require_measurable(result)
    water = _read_clipped(hydrography_path, layer, result, columns=[])
    result["hydro_surface_water_ratio"] = 0.0
    if water.empty:
        return result

    union = water.geometry.union_all()
    overlap = result.geometry.intersection(union).area * metres_per_unit**2
    result["hydro_surface_water_ratio"] = (
        (overlap / result[AREA_COLUMN]).fillna(0.0).clip(0.0, 1.0).to_numpy()
    )
    return result


def add_conservation_adjacency(
    parcels: gpd.GeoDataFrame,
    protected_path: str | Path,
    *,
    layer: str | None = None,
    search_radius_m: float = CONNECTIVITY_SEARCH_RADIUS_M,
) -> gpd.GeoDataFrame:
    """Add distance from each parcel to the nearest conservation land.

    Adds ``distance_to_protected_m`` (0 where the parcel already touches or overlaps conserved
    land) and ``adjacent_to_protected`` for parcels that share a boundary within one metre.
    Parcels with nothing inside ``search_radius_m`` get NaN rather than an invented large number,
    so the scoring step treats them as unmeasured instead of merely distant.
    """
    result = parcels.copy()
    metres_per_unit = _require_measurable(result)
    result["distance_to_protected_m"] = np.nan
    result["adjacent_to_protected"] = False

    protected = _read_clipped(
        protected_path, layer, result, columns=[], buffer_m=search_radius_m
    )
    if protected.empty:
        return result

    nearest = gpd.sjoin_nearest(
        result[[ROW_ID, "geometry"]],
        protected[["geometry"]],
        how="left",
        max_distance=search_radius_m / metres_per_unit,
        distance_col="_distance",
    )
    # sjoin_nearest can return several ties per parcel; keep the first per row id.
    distances = nearest.groupby(ROW_ID)["_distance"].min()
    aligned = distances.reindex(result[ROW_ID]).to_numpy(dtype="float64") * metres_per_unit
    result["distance_to_protected_m"] = aligned
    result["adjacent_to_protected"] = np.where(np.isnan(aligned), False, aligned <= 1.0)
    return result


def add_size_indicator(parcels: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Add ``parcel_area_acres`` derived from the projected area."""
    result = parcels.copy()
    _require_measurable(result)
    result["parcel_area_acres"] = result[AREA_COLUMN] / 4046.8564224
    return result


def add_value_indicators(parcels: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Add assessed-value indicators when the parcel fetch carried the valuation fields.

    The default parcel fetch requests only identifiers, so these columns are often absent.
    They are added when ``LND_VAL`` is present and skipped quietly otherwise, which lets the
    same scoring run work before and after the fetch field list is widened.
    """
    result = parcels.copy()
    if "LND_VAL" not in result.columns:
        return result
    acres = result.get("parcel_area_acres")
    if acres is None:
        acres = result[AREA_COLUMN] / 4046.8564224
    land_value = pd.to_numeric(result["LND_VAL"], errors="coerce")
    per_acre = land_value / acres.replace(0, np.nan)
    result["land_value_per_acre"] = per_acre.replace([np.inf, -np.inf], np.nan)
    return result


# ---------------------------------------------------------------------------- eligibility
# Statewide DOR use codes that can plausibly be a conservation acquisition target. DOR_UC is
# the 3-character statewide code and is comparable across all 67 counties; PA_UC is
# county-defined and must not be used for this. Codes are from the FDOR NAL user guide.
DEFAULT_ELIGIBLE_USE_CODES: tuple[str, ...] = (
    "000",                                                    # vacant residential
    "050", "051", "052", "053",                               # improved ag, cropland I-III
    "054", "055", "056", "057", "058", "059",                 # timberland
    "060", "061", "062", "063", "064", "065",                 # grazing land
    "066", "067", "068", "069",                               # groves, poultry/fish, dairies
    "097",                                                    # outdoor rec / high-water recharge
    "099",                                                    # acreage not zoned agricultural
)

# Excluded even if listed above: already public, or physically unavailable.
DEFAULT_EXCLUDED_USE_CODES: tuple[str, ...] = (
    "080", "081", "082", "083", "084",                        # governmental
    "085", "086", "087", "088", "089",
    "091", "092", "093", "094",                               # utility, mining, subsurface, ROW
    "095", "096", "098",                                      # submerged, waste, centrally assessed
)

ELIGIBILITY_COLUMN = "eligible_for_scoring"


def normalise_use_code(values: pd.Series) -> pd.Series:
    """Normalise DOR_UC to a 3-character string.

    Blank fields in this source come back as a single space rather than NULL, so strip before
    testing. Numeric-looking codes are zero-padded, since some exports drop a leading zero.
    """
    text = values.astype("string").str.strip()
    padded = text.where(~text.str.fullmatch(r"\d{1,3}", na=False), text.str.zfill(3))
    return padded.replace("", pd.NA)


def apply_eligibility(
    parcels: gpd.GeoDataFrame,
    *,
    use_code_column: str = "DOR_UC",
    include: Sequence[str] | None = None,
    exclude: Sequence[str] | None = None,
    min_acres: float = 0.0,
    min_natural_habitat_ratio: float = 0.0,
    base_column: str = "eligible_for_review",
) -> tuple[gpd.GeoDataFrame, dict[str, int]]:
    """Narrow the candidate set before scoring, and report what each rule removed.

    Eligibility decides what can be ranked at all, so it shapes the output more than the
    weights do. Each rule's effect is counted and returned rather than applied silently.

    Adds ``use_code_eligible``, ``meets_area_floor``, ``meets_habitat_floor`` and
    ``eligible_for_scoring``. Habitat is the combined natural-cover and wetland share. When the
    parcel frame carries no use-code column the use-code rule is skipped rather than failing,
    so a run on the identifier-only fetch still works.
    """
    result = parcels.copy()
    counts: dict[str, int] = {"total": len(result)}

    if base_column in result.columns:
        base = result[base_column].fillna(False).astype(bool)
    else:
        base = pd.Series(True, index=result.index)
    counts["after_protection"] = int(base.sum())

    if use_code_column in result.columns:
        codes = normalise_use_code(result[use_code_column])
        allowed = set(include if include is not None else DEFAULT_ELIGIBLE_USE_CODES)
        blocked = set(exclude if exclude is not None else DEFAULT_EXCLUDED_USE_CODES)
        use_ok = codes.isin(allowed) & ~codes.isin(blocked)
        # An unreadable code is not silently treated as eligible.
        use_ok = use_ok.fillna(False)
        result["use_code_eligible"] = use_ok
        counts["after_use_code"] = int((base & use_ok).sum())
    else:
        result["use_code_eligible"] = pd.NA
        use_ok = pd.Series(True, index=result.index)
        counts["after_use_code"] = counts["after_protection"]

    if min_acres and min_acres > 0:
        acres = result.get("parcel_area_acres")
        if acres is None:
            acres = result[AREA_COLUMN] / 4046.8564224
        area_ok = pd.to_numeric(acres, errors="coerce").fillna(0.0) >= min_acres
    else:
        area_ok = pd.Series(True, index=result.index)
    result["meets_area_floor"] = area_ok

    if min_natural_habitat_ratio > 0:
        required = {"lc_natural_ratio", "lc_wetland_ratio"}
        missing = required.difference(result.columns)
        if missing:
            raise ValueError(
                "Natural-habitat eligibility needs land-cover ratio columns: "
                + ", ".join(sorted(missing))
            )
        natural = pd.to_numeric(result["lc_natural_ratio"], errors="coerce").fillna(0.0)
        wetland = pd.to_numeric(result["lc_wetland_ratio"], errors="coerce").fillna(0.0)
        habitat_ok = (natural + wetland) >= min_natural_habitat_ratio
    else:
        habitat_ok = pd.Series(True, index=result.index)
    result["meets_habitat_floor"] = habitat_ok

    # Sequential exclusions keep area and habitat counts distinct rather than overlapping.
    result["excluded_by_area_requirement"] = base & use_ok & ~area_ok
    result["excluded_by_habitat_requirement"] = base & use_ok & area_ok & ~habitat_ok
    counts["after_area_floor"] = int((base & use_ok & area_ok).sum())
    counts["after_habitat_floor"] = int((base & use_ok & area_ok & habitat_ok).sum())
    result[ELIGIBILITY_COLUMN] = base & use_ok & area_ok & habitat_ok
    counts["excluded_by_area"] = int(result["excluded_by_area_requirement"].sum())
    counts["excluded_by_habitat"] = int(result["excluded_by_habitat_requirement"].sum())
    counts["eligible"] = int(result[ELIGIBILITY_COLUMN].sum())
    return result, counts
