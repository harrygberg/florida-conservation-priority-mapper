"""Spatial indicator tests on synthetic geometry.

Shapes are axis-aligned squares in EPSG:6439 (metres), so every expected ratio is arithmetic
that can be checked by hand rather than read off a real dataset.
"""

from __future__ import annotations

import math

import geopandas as gpd
import pytest
from shapely.geometry import box

from florida_mapper.indicators import (
    add_conservation_adjacency,
    add_hydrography_indicators,
    add_landcover_indicators,
    add_size_indicator,
    add_value_indicators,
    apply_eligibility,
)

CRS = "EPSG:6439"


def parcels_frame() -> gpd.GeoDataFrame:
    """Two 100 m squares: parcel 1 at x 0-100, parcel 2 at x 200-300."""
    frame = gpd.GeoDataFrame(
        {
            "analysis_row_id": [1, 2],
            "PARCEL_ID": ["A", "B"],
            "eligible_for_review": [True, True],
            "geometry": [box(0, 0, 100, 100), box(200, 0, 300, 100)],
        },
        crs=CRS,
    )
    frame["parcel_area_sq_m"] = frame.geometry.area
    return frame


def write(frame: gpd.GeoDataFrame, path, layer: str):
    frame.to_file(path, layer=layer, driver="GPKG")
    return path


# ----------------------------------------------------------------- land cover


def test_landcover_ratios_match_the_covered_area(tmp_path):
    cover = gpd.GeoDataFrame(
        {
            # Parcel 1: left half upland forest (natural), right half urban (developed).
            # Parcel 2: a strip covering 30% of it, wetland.
            "FLUCCS_L1": [4000, 1000, 6000],
            "geometry": [box(0, 0, 50, 100), box(50, 0, 100, 100), box(200, 0, 230, 100)],
        },
        crs=CRS,
    )
    path = write(cover, tmp_path / "lc.gpkg", "landcover")

    result = add_landcover_indicators(parcels_frame(), path, layer="landcover", min_coverage=0.5)

    assert result.loc[0, "lc_natural_ratio"] == pytest.approx(0.5)
    assert result.loc[0, "lc_developed_ratio"] == pytest.approx(0.5)
    assert result.loc[0, "lc_coverage_ratio"] == pytest.approx(1.0)

    # Parcel 2 is only 30% covered, below the threshold, so its ratios are unmeasured.
    assert result.loc[1, "lc_coverage_ratio"] == pytest.approx(0.3)
    assert math.isnan(result.loc[1, "lc_natural_ratio"])


def test_partial_coverage_is_used_when_the_threshold_allows_it(tmp_path):
    cover = gpd.GeoDataFrame(
        {"FLUCCS_L1": [6000], "geometry": [box(200, 0, 230, 100)]}, crs=CRS
    )
    path = write(cover, tmp_path / "lc.gpkg", "landcover")

    result = add_landcover_indicators(parcels_frame(), path, layer="landcover", min_coverage=0.25)
    # Wetland is its own indicator and no longer counts as natural cover, so a parcel that is
    # partly wetland and otherwise unmapped has no natural cover at all.
    assert result.loc[1, "lc_wetland_ratio"] == pytest.approx(0.3)
    assert result.loc[1, "lc_natural_ratio"] == pytest.approx(0.0)


def test_uncovered_parcel_is_nan_rather_than_zero(tmp_path):
    """The distinction that matters: 'not measured' must not read as 'fully developed'."""
    cover = gpd.GeoDataFrame({"FLUCCS_L1": [4000], "geometry": [box(0, 0, 100, 100)]}, crs=CRS)
    path = write(cover, tmp_path / "lc.gpkg", "landcover")

    result = add_landcover_indicators(parcels_frame(), path, layer="landcover")
    assert result.loc[0, "lc_natural_ratio"] == pytest.approx(1.0)
    assert math.isnan(result.loc[1, "lc_natural_ratio"])
    assert result.loc[1, "lc_coverage_ratio"] == 0.0


def test_null_and_unmapped_fluccs_codes_report_as_unclassified(tmp_path):
    cover = gpd.GeoDataFrame(
        {"FLUCCS_L1": [None, 9999], "geometry": [box(0, 0, 50, 100), box(50, 0, 100, 100)]},
        crs=CRS,
    )
    path = write(cover, tmp_path / "lc.gpkg", "landcover")

    result = add_landcover_indicators(parcels_frame(), path, layer="landcover")
    assert result.loc[0, "lc_unclassified_ratio"] == pytest.approx(1.0)
    assert result.loc[0, "lc_natural_ratio"] == pytest.approx(0.0)


def test_landcover_source_in_another_crs_is_reprojected(tmp_path):
    cover = gpd.GeoDataFrame(
        {"FLUCCS_L1": [4000], "geometry": [box(0, 0, 100, 100)]}, crs=CRS
    ).to_crs("EPSG:4326")
    path = write(cover, tmp_path / "lc4326.gpkg", "landcover")

    result = add_landcover_indicators(parcels_frame(), path, layer="landcover")
    assert result.loc[0, "lc_natural_ratio"] == pytest.approx(1.0, abs=1e-3)


# ----------------------------------------------------------------- hydrography


def test_surface_water_ratio(tmp_path):
    water = gpd.GeoDataFrame({"geometry": [box(0, 0, 25, 100)]}, crs=CRS)
    path = write(water, tmp_path / "fhd.gpkg", "fhd")

    result = add_hydrography_indicators(parcels_frame(), path, layer="fhd")
    assert result.loc[0, "hydro_surface_water_ratio"] == pytest.approx(0.25)
    assert result.loc[1, "hydro_surface_water_ratio"] == pytest.approx(0.0)


# ----------------------------------------------------------------- adjacency


def test_distance_to_nearest_conservation_land(tmp_path):
    protected = gpd.GeoDataFrame({"geometry": [box(150, 0, 160, 100)]}, crs=CRS)
    path = write(protected, tmp_path / "flma.gpkg", "flma")

    result = add_conservation_adjacency(parcels_frame(), path, layer="flma")
    assert result.loc[0, "distance_to_protected_m"] == pytest.approx(50.0)
    assert result.loc[1, "distance_to_protected_m"] == pytest.approx(40.0)
    assert not result["adjacent_to_protected"].any()


def test_touching_parcel_is_flagged_adjacent_at_zero_distance(tmp_path):
    protected = gpd.GeoDataFrame({"geometry": [box(100, 0, 150, 100)]}, crs=CRS)
    path = write(protected, tmp_path / "flma.gpkg", "flma")

    result = add_conservation_adjacency(parcels_frame(), path, layer="flma")
    assert result.loc[0, "distance_to_protected_m"] == pytest.approx(0.0)
    assert bool(result.loc[0, "adjacent_to_protected"]) is True


def test_parcels_beyond_the_search_radius_are_unmeasured_not_distant(tmp_path):
    protected = gpd.GeoDataFrame({"geometry": [box(50_000, 0, 50_100, 100)]}, crs=CRS)
    path = write(protected, tmp_path / "flma.gpkg", "flma")

    result = add_conservation_adjacency(
        parcels_frame(), path, layer="flma", search_radius_m=1_000.0
    )
    assert math.isnan(result.loc[0, "distance_to_protected_m"])
    assert not bool(result.loc[0, "adjacent_to_protected"])


# ----------------------------------------------------------------- derived columns


def test_area_converts_to_acres():
    result = add_size_indicator(parcels_frame())
    assert result.loc[0, "parcel_area_acres"] == pytest.approx(10_000 / 4046.8564224)


def test_value_indicator_is_skipped_when_the_fetch_omitted_the_field():
    result = add_value_indicators(add_size_indicator(parcels_frame()))
    assert "land_value_per_acre" not in result.columns


def test_value_indicator_is_added_when_the_field_is_present():
    frame = add_size_indicator(parcels_frame())
    frame["LND_VAL"] = [20_000.0, 0.0]
    result = add_value_indicators(frame)
    acres = 10_000 / 4046.8564224
    assert result.loc[0, "land_value_per_acre"] == pytest.approx(20_000 / acres)
    assert result.loc[1, "land_value_per_acre"] == pytest.approx(0.0)


def test_indicators_require_a_projected_crs(tmp_path):
    cover = gpd.GeoDataFrame({"FLUCCS_L1": [4000], "geometry": [box(0, 0, 1, 1)]}, crs="EPSG:4326")
    path = write(cover, tmp_path / "lc.gpkg", "landcover")
    geographic = parcels_frame().to_crs("EPSG:4326")
    with pytest.raises(ValueError, match="projected CRS"):
        add_landcover_indicators(geographic, path, layer="landcover")


# ----------------------------------------------------------------- eligibility


def eligibility_frame(codes, acres=None) -> gpd.GeoDataFrame:
    n = len(codes)
    frame = gpd.GeoDataFrame(
        {
            "analysis_row_id": range(1, n + 1),
            "DOR_UC": codes,
            "eligible_for_review": [True] * n,
            "geometry": [box(i * 10, 0, i * 10 + 5, 5) for i in range(n)],
        },
        crs=CRS,
    )
    frame["parcel_area_sq_m"] = frame.geometry.area
    if acres is not None:
        frame["parcel_area_acres"] = acres
    return frame


def test_residential_and_commercial_codes_are_not_eligible():
    """The Tampa smoke AOI was 66% single-family homes; none may reach the ranking."""
    frame = eligibility_frame(["001", "009", "010", "003", "017", "039"])
    result, counts = apply_eligibility(frame)
    assert counts["after_use_code"] == 0
    assert not result["eligible_for_scoring"].any()


def test_agricultural_and_vacant_codes_are_eligible():
    frame = eligibility_frame(["000", "051", "055", "060", "066", "097", "099"])
    result, counts = apply_eligibility(frame)
    assert counts["eligible"] == 7
    assert result["eligible_for_scoring"].all()


def test_government_codes_are_excluded_even_though_land_may_be_natural():
    frame = eligibility_frame(["082", "086", "087", "088"])
    _, counts = apply_eligibility(frame)
    assert counts["after_use_code"] == 0


def test_use_codes_are_zero_padded_and_stripped():
    """Blank fields in this source are a single space, and exports can drop a leading zero."""
    frame = eligibility_frame([" 55 ", "55", "055", " ", None])
    result, _ = apply_eligibility(frame)
    assert result["eligible_for_scoring"].tolist() == [True, True, True, False, False]


def test_area_floor_removes_small_lots():
    frame = eligibility_frame(["000"] * 4, acres=[2.0, 9.0, 25.0, 400.0])
    result, counts = apply_eligibility(frame, min_acres=20.0)
    assert counts["after_use_code"] == 4
    assert counts["eligible"] == 2
    assert result["eligible_for_scoring"].tolist() == [False, False, True, True]


def test_fully_protected_parcels_stay_excluded():
    frame = eligibility_frame(["055", "055"])
    frame["eligible_for_review"] = [True, False]
    _, counts = apply_eligibility(frame)
    assert counts["after_protection"] == 1
    assert counts["eligible"] == 1


def test_missing_use_code_column_skips_that_rule_instead_of_failing():
    """A run on the identifier-only fetch must still work, just without use-code filtering."""
    frame = eligibility_frame(["055"]).drop(columns=["DOR_UC"])
    result, counts = apply_eligibility(frame)
    assert counts["eligible"] == 1
    assert result["use_code_eligible"].isna().all()


def test_custom_include_list_overrides_the_default():
    frame = eligibility_frame(["001", "055"])
    result, _ = apply_eligibility(frame, include=["001"])
    assert result["eligible_for_scoring"].tolist() == [True, False]
