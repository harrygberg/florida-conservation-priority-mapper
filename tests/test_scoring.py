"""Unit tests for standardisation and the weighted linear combination."""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np
import pandas as pd
import pytest

from florida_mapper.scoring import (
    IndicatorSpec,
    available_specs,
    load_indicator_config,
    load_weight_presets,
    score_parcels,
    scoring_specs,
    standardise,
)

# ----------------------------------------------------------------- standardisation


def test_percentile_spans_zero_to_one_and_preserves_order():
    values = pd.Series([10.0, 20.0, 30.0, 40.0])
    scaled = standardise(values, method="percentile")
    assert scaled.tolist() == [0.0, pytest.approx(1 / 3), pytest.approx(2 / 3), 1.0]


def test_direction_lower_inverts_the_scale():
    values = pd.Series([1.0, 2.0, 3.0])
    higher = standardise(values, method="percentile", direction="higher")
    lower = standardise(values, method="percentile", direction="lower")
    assert lower.tolist() == [1.0, 0.5, 0.0]
    assert (higher + lower).eq(1.0).all()


def test_constant_column_scores_mid_scale_not_zero():
    """A column with no spread carries no information; it must not push every parcel to 0."""
    for method in ("percentile", "minmax", "robust_minmax"):
        scaled = standardise(pd.Series([5.0, 5.0, 5.0]), method=method)
        assert scaled.tolist() == [0.5, 0.5, 0.5], method


def test_missing_values_stay_missing():
    scaled = standardise(pd.Series([1.0, np.nan, 3.0]), method="percentile")
    assert math.isnan(scaled.iloc[1])
    assert scaled.iloc[0] == 0.0 and scaled.iloc[2] == 1.0


def test_infinities_are_treated_as_missing():
    scaled = standardise(pd.Series([1.0, np.inf, 3.0]), method="minmax")
    assert math.isnan(scaled.iloc[1])


def test_ties_share_a_rank():
    scaled = standardise(pd.Series([1.0, 2.0, 2.0, 3.0]), method="percentile")
    assert scaled.iloc[1] == scaled.iloc[2]


def test_percentile_survives_a_spike_distribution_that_breaks_minmax():
    """Florida parcels cluster at 640 acres (whole PLSS sections) with a few large outliers.

    Min-max anchors the top of the scale to the outlier and crushes the cluster against zero,
    so the indicator stops separating parcels. This is why percentile is the default.
    """
    acres = pd.Series([640.0] * 84 + [1033.0, 1208.0, 1273.0, 1347.0, 1574.0, 3489.0])
    minmax = standardise(acres, method="minmax")
    percentile = standardise(acres, method="percentile")

    # Min-max pins the scale to the 3,489-acre outlier and flattens the 640-acre cluster.
    assert minmax.iloc[:84].max() < 0.01

    # Percentile places the tied cluster at its shared mid-rank instead, two orders of
    # magnitude away from zero, so the indicator still separates parcels.
    cluster = percentile.iloc[:84]
    assert cluster.nunique() == 1, "tied acreages must share one rank"
    assert 0.4 < cluster.iloc[0] < 0.5
    assert cluster.iloc[0] > minmax.iloc[:84].max() * 100

    # The genuinely larger parcels still rank above the cluster.
    assert (percentile.iloc[84:] > cluster.iloc[0]).all()
    assert percentile.max() == 1.0


def test_robust_minmax_clips_the_outlier_tail():
    values = pd.Series([1.0] * 20 + [1000.0])
    plain = standardise(values, method="minmax")
    robust = standardise(values, method="robust_minmax")
    assert plain.iloc[0] == 0.0
    assert robust.iloc[-1] == 1.0
    assert robust.iloc[0] < robust.iloc[-1]


def test_unknown_method_is_rejected():
    with pytest.raises(ValueError, match="Unknown standardisation method"):
        standardise(pd.Series([1.0]), method="bogus")


# ----------------------------------------------------------------- the composite score


def frame(**columns) -> pd.DataFrame:
    data = {"eligible_for_review": True, **columns}
    return pd.DataFrame(data)


def test_equal_weights_average_the_standardised_values():
    df = frame(a=[1.0, 2.0, 3.0], b=[3.0, 2.0, 1.0])
    specs = [IndicatorSpec("a", "a"), IndicatorSpec("b", "b")]
    scored = score_parcels(df, specs, method="percentile")
    # a and b are exact opposites, so every parcel lands at the midpoint.
    assert scored["priority_score"].tolist() == [0.5, 0.5, 0.5]


def test_weights_are_ratios_not_absolutes():
    df = frame(a=[1.0, 2.0, 3.0], b=[3.0, 2.0, 1.0])
    small = score_parcels(df, [IndicatorSpec("a", "a", weight=3), IndicatorSpec("b", "b", weight=1)])
    large = score_parcels(
        df, [IndicatorSpec("a", "a", weight=300), IndicatorSpec("b", "b", weight=100)]
    )
    assert small["priority_score"].tolist() == large["priority_score"].tolist()


def test_contributions_sum_to_the_score():
    df = frame(a=[1.0, 5.0, 9.0], b=[2.0, 1.0, 7.0], c=[4.0, 4.0, 1.0])
    specs = [
        IndicatorSpec("a", "a", weight=2),
        IndicatorSpec("b", "b", weight=1),
        IndicatorSpec("c", "c", weight=1, direction="lower"),
    ]
    scored = score_parcels(df, specs)
    total = scored[["contrib_a", "contrib_b", "contrib_c"]].sum(axis=1)
    assert np.allclose(total, scored["priority_score"])


def test_missing_indicator_renormalises_weights_instead_of_scoring_zero():
    """A parcel missing one indicator is scored on the rest, not penalised for the gap."""
    df = frame(a=[1.0, 2.0, 3.0], b=[np.nan, np.nan, np.nan])
    df.loc[0, "b"] = 1.0
    df.loc[1, "b"] = 2.0
    df.loc[2, "b"] = np.nan  # row 2 has no b
    specs = [IndicatorSpec("a", "a"), IndicatorSpec("b", "b")]
    scored = score_parcels(df, specs)

    # Row 2 is scored only on a, where it ranks top, so it must score 1.0 - not 0.5.
    assert scored.loc[2, "priority_score"] == 1.0
    assert scored.loc[2, "indicators_scored"] == 1
    assert scored.loc[2, "score_weight_coverage"] == 0.5
    assert scored.loc[0, "score_weight_coverage"] == 1.0


def test_parcel_with_no_measurable_indicator_is_unscored_not_zero():
    df = frame(a=[np.nan, 2.0, 3.0], b=[np.nan, 2.0, 1.0])
    scored = score_parcels(df, [IndicatorSpec("a", "a"), IndicatorSpec("b", "b")])
    assert pd.isna(scored.loc[0, "priority_score"])
    assert pd.isna(scored.loc[0, "priority_class"])


def test_ineligible_parcels_are_excluded_and_do_not_stretch_the_scale():
    df = pd.DataFrame(
        {
            "a": [1.0, 2.0, 3.0, 1000.0],
            "eligible_for_review": [True, True, True, False],
        }
    )
    scored = score_parcels(df, [IndicatorSpec("a", "a")], method="minmax")
    assert pd.isna(scored.loc[3, "priority_score"])
    # Without the ineligible outlier the eligible rows still span the full range.
    assert scored.loc[0, "priority_score"] == 0.0
    assert scored.loc[2, "priority_score"] == 1.0


def test_unscored_parcels_are_written_with_a_null_class_not_the_text_na(tmp_path):
    """Regression: the GeoPackage held the string '<NA>' for every ineligible parcel.

    The class column mixed strings with pd.NA in an object column, which the writer
    stringified, so ``priority_class IS NULL`` matched nothing in a GIS.
    """
    import sqlite3

    import geopandas as gpd
    from shapely.geometry import Point

    parcels = gpd.GeoDataFrame(
        {"a": [1.0, 2.0, 3.0, 4.0], "eligible_for_review": [True, False, True, True]},
        geometry=[Point(i, i) for i in range(4)],
        crs="EPSG:4326",
    )
    scored = score_parcels(parcels, [IndicatorSpec("a", "a")])
    path = tmp_path / "scored.gpkg"
    scored.to_file(path, layer="scored", driver="GPKG")

    with sqlite3.connect(path) as db:
        stored = dict(db.execute("select fid, priority_class from scored").fetchall())
    # fid is 1-based in write order, so the ineligible second parcel is fid 2.
    assert stored[2] is None, stored
    assert sorted(v for v in stored.values() if v is not None) == ["high", "low", "medium"]


def test_classes_split_by_position_in_the_scored_set():
    df = frame(a=list(range(100, 0, -1)))
    scored = score_parcels(df, [IndicatorSpec("a", "a")], class_breaks=(0.2, 0.5))
    counts = scored["priority_class"].value_counts()
    assert counts["high"] == 20
    assert counts["medium"] == 30
    assert counts["low"] == 50


def test_rejects_unknown_column():
    with pytest.raises(ValueError, match="were not found"):
        score_parcels(frame(a=[1.0]), [IndicatorSpec("x", "missing_column")])


def test_rejects_all_zero_weights():
    with pytest.raises(ValueError, match="positive weight"):
        score_parcels(frame(a=[1.0, 2.0]), [IndicatorSpec("a", "a", weight=0)])


def test_rejects_bad_class_breaks():
    with pytest.raises(ValueError, match="class_breaks"):
        score_parcels(frame(a=[1.0, 2.0]), [IndicatorSpec("a", "a")], class_breaks=(0.7, 0.3))


def test_rejects_bad_direction():
    with pytest.raises(ValueError, match="direction"):
        IndicatorSpec("a", "a", direction="sideways")


# ----------------------------------------------------------------- configuration


def test_shipped_config_loads_and_matches_the_indicator_columns():
    specs, options, rules = load_indicator_config("config/indicators.toml")
    names = {spec.name for spec in specs}
    assert {"natural_cover", "wetland", "connectivity", "size"} <= names
    assert options["method"] == "percentile"
    # Connectivity is a distance, so it must count downward.
    connectivity = next(spec for spec in specs if spec.name == "connectivity")
    assert connectivity.direction == "lower"
    # Indicators needing fields the default fetch omits ship disabled rather than guessed.
    land_cost = next(spec for spec in specs if spec.name == "land_cost")
    assert land_cost.weight == 0.0
    # Eligibility rules ship present but empty, falling back to the documented defaults.
    assert set(rules) == {"dor_uc_include", "dor_uc_exclude", "min_acres", "min_natural_habitat_ratio"}


def test_duplicate_indicator_names_are_rejected(tmp_path):
    path = tmp_path / "dupe.toml"
    path.write_text(
        '[[indicator]]\nname="a"\ncolumn="x"\n[[indicator]]\nname="a"\ncolumn="y"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate indicator name"):
        load_indicator_config(path)


def test_available_specs_splits_measurable_from_empty_columns():
    df = pd.DataFrame({"a": [1.0, 2.0], "b": [np.nan, np.nan]})
    specs = [IndicatorSpec("a", "a"), IndicatorSpec("b", "b"), IndicatorSpec("c", "missing")]
    usable, unusable = available_specs(specs, df)
    assert [s.name for s in usable] == ["a"]
    assert {s.name for s in unusable} == {"b", "c"}


def test_a_zero_weight_indicator_is_standardised_but_changes_nothing():
    """The pipeline passes weight-0 indicators so the viewer can re-weight them. That must
    leave the score, class, coverage and indicator count exactly as if it were absent."""
    df = frame(a=[1.0, 2.0, 3.0, 4.0], b=[4.0, 1.0, 3.0, 2.0], c=[9.0, 7.0, np.nan, 8.0])
    without = score_parcels(df, [IndicatorSpec("a", "a"), IndicatorSpec("b", "b", weight=2)])
    with_c = score_parcels(
        df, [IndicatorSpec("a", "a"), IndicatorSpec("b", "b", weight=2), IndicatorSpec("c", "c", weight=0)]
    )
    for column in ("priority_score", "score_weight_coverage", "indicators_scored"):
        pd.testing.assert_series_equal(with_c[column], without[column])
    pd.testing.assert_series_equal(with_c["priority_class"], without["priority_class"])
    assert with_c["std_c"].notna().sum() == 3
    assert (with_c["contrib_c"] == 0).all()


def test_scoring_specs_keeps_measurable_zero_weight_indicators():
    df = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 1.0], "c": [np.nan, np.nan]})
    specs = [
        IndicatorSpec("a", "a", weight=1),
        IndicatorSpec("b", "b", weight=0),
        IndicatorSpec("c", "c", weight=1),
    ]
    usable, unusable = scoring_specs(specs, df)
    assert [s.name for s in usable] == ["a", "b"]
    assert [s.name for s in unusable] == ["c"]


def test_scoring_specs_refuses_when_every_measurable_weight_is_zero():
    df = pd.DataFrame({"a": [1.0, 2.0], "b": [np.nan, np.nan]})
    specs = [IndicatorSpec("a", "a", weight=0), IndicatorSpec("b", "b", weight=1)]
    with pytest.raises(ValueError, match="weight 0"):
        scoring_specs(specs, df)
    with pytest.raises(ValueError, match="could be measured"):
        scoring_specs([IndicatorSpec("b", "b")], df)


def test_weight_presets_list_the_defaults_then_every_named_preset(tmp_path):
    config = tmp_path / "indicators.toml"
    config.write_text(
        """
[[indicator]]
name = "a"
column = "a"
weight = 1.0

[[indicator]]
name = "b"
column = "b"
weight = 0.0
""",
        encoding="utf-8",
    )
    presets = tmp_path / "presets.toml"
    presets.write_text(
        """
[presets.lean]
label = "Lean"
description = "Mostly b."

[presets.lean.weights]
a = 0.5
b = 2
""",
        encoding="utf-8",
    )
    entries = load_weight_presets(config, presets)
    assert [(e["name"], e["label"]) for e in entries] == [(None, "Default"), ("lean", "Lean")]
    assert entries[0]["weights"] == {"a": 1.0, "b": 0.0}
    assert entries[1]["weights"] == {"a": 0.5, "b": 2.0}
    assert entries[1]["description"] == "Mostly b."
    # No presets file: the defaults alone.
    assert len(load_weight_presets(config, tmp_path / "absent.toml")) == 1


def test_shipped_presets_load():
    from florida_mapper.paths import project_path

    entries = load_weight_presets(project_path("config", "indicators.toml"))
    assert entries[0]["name"] is None
    assert {"habitat_wetland_focus", "low_assessed_value_connectivity"} == {e["name"] for e in entries[1:]}
    names = set(entries[0]["weights"])
    assert all(set(e["weights"]) == names for e in entries)


# ----------------------------------------------------------------- preflight


def test_brief_extracts_the_innermost_cause():
    from florida_mapper.preflight import _brief

    nested = (
        "HTTPSConnectionPool(host='services9.arcgis.com', port=443): Max retries exceeded "
        "(Caused by ProxyError('Unable to connect to proxy', "
        "OSError('Tunnel connection failed: 403 host is not on the allow list')))"
    )
    assert _brief(nested) == "Tunnel connection failed: 403 host is not on the allow list"


def test_brief_does_not_stop_at_a_quoted_hostname():
    """requests quotes the hostname inside the cause; the reason around it must survive."""
    from florida_mapper.preflight import _brief

    nested = (
        "ArcGIS request failed after retries: HTTPSConnectionPool(host='example.invalid', "
        "port=443): Max retries exceeded with url: /q (Caused by NameResolutionError("
        "\"HTTPSConnection(host='example.invalid', port=443): Failed to resolve "
        "'example.invalid' ([Errno 11001] getaddrinfo failed)\"))"
    )
    assert _brief(nested) == (
        "Failed to resolve 'example.invalid' ([Errno 11001] getaddrinfo failed)"
    )


def test_brief_reports_an_arcgis_error_body():
    import requests

    from florida_mapper.preflight import _brief

    response = requests.Response()
    response.status_code = 400
    response.reason = "Bad Request"
    response._content = b'{"error": {"message": "Invalid query", "details": ["bad where"]}}'
    assert _brief(requests.HTTPError(response=response)) == "HTTP 400: Invalid query (bad where)"


def test_brief_truncates_and_collapses_whitespace():
    from florida_mapper.preflight import MAX_ERROR_CHARS, _brief

    assert _brief("a\n   b") == "a b"
    assert len(_brief("x" * 500)) == MAX_ERROR_CHARS


def test_report_fails_when_any_check_failed():
    import io

    from florida_mapper.preflight import CheckResult, report

    ok = [CheckResult("a", "pass", "fine"), CheckResult("b", "warn", "slow")]
    bad = [*ok, CheckResult("c", "fail", "gone")]
    assert report(ok, stream=io.StringIO()) is True
    assert report(bad, stream=io.StringIO()) is False


def test_report_lists_every_check():
    import io

    from florida_mapper.preflight import CheckResult, report

    stream = io.StringIO()
    report([CheckResult("parcels: AOI", "fail", "no features intersect")], stream=stream)
    text = stream.getvalue()
    assert "parcels: AOI" in text and "no features intersect" in text
    assert "1 failure(s)" in text


def test_flma_pattern_is_anchored_to_a_single_href():
    """Regression: FLMA_LINK must be matched per-href, never against whole page text.

    The pattern ends with ``$``. Running it over a page body finds nothing and produces a
    false "FNAI changed its naming" failure, which is what an earlier preflight did.
    """
    from florida_mapper.sources.conservation import FLMA_LINK

    href = "/shapefiles/flma_202609.zip"
    page = f'<html><body><a href="{href}">Download</a></body></html>'

    assert FLMA_LINK.search(href) is not None
    assert FLMA_LINK.search(page) is None, "whole-page matching must not be relied on"


def test_preflight_fnai_check_uses_the_fetcher_resolver(monkeypatch):
    """The check must fail only when the real resolver fails."""
    from florida_mapper import preflight

    monkeypatch.setattr(preflight, "_latest_flma_url", lambda: "https://x/flma_202609.zip")

    class _Head:
        headers: ClassVar[dict[str, str]] = {"Content-Length": "26214400"}

        def raise_for_status(self):
            return None

    monkeypatch.setattr(preflight.requests, "head", lambda *a, **k: _Head())
    results = preflight.check_fnai()
    assert [r.status for r in results] == ["pass", "pass"]
    assert "flma_202609.zip" in results[0].detail
    assert "25 MB" in results[1].detail


def test_preflight_fnai_check_fails_when_resolution_fails(monkeypatch):
    from florida_mapper import preflight

    def _boom():
        raise RuntimeError("Could not find the current FLMA ZIP link on FNAI's GIS data page.")

    monkeypatch.setattr(preflight, "_latest_flma_url", _boom)
    results = preflight.check_fnai()
    assert results[0].failed
    assert "Could not find" in results[0].detail


# ----------------------------------------------------------------- scope of a score


def test_scores_are_relative_to_the_run_not_absolute():
    """A score means "position within this AOI", so the same parcel scores differently
    depending on what it was scored alongside.

    This is a property of fitting standardisation per run, not a defect, but it means scores
    from separate runs are not comparable and must not be concatenated. Making them
    comparable requires fitting the scale once over a fixed reference population and
    persisting the breakpoints.
    """
    target = {"a": 50.0}
    weak_pool = pd.DataFrame({"a": [10.0, 20.0, 30.0, target["a"]], "eligible_for_review": True})
    strong_pool = pd.DataFrame(
        {"a": [target["a"], 100.0, 200.0, 300.0], "eligible_for_review": True}
    )
    specs = [IndicatorSpec("a", "a")]

    best_of_weak = score_parcels(weak_pool, specs).loc[3, "priority_score"]
    worst_of_strong = score_parcels(strong_pool, specs).loc[0, "priority_score"]

    assert best_of_weak == 1.0
    assert worst_of_strong == 0.0
    # Identical parcel, opposite ends of the scale.
    assert best_of_weak != worst_of_strong


def test_priority_class_is_always_populated_even_when_nothing_scores_well():
    """"High" means top 20% of this run. It does not mean the parcel is objectively good."""
    poor = pd.DataFrame({"a": [0.0] * 5 + [0.001] * 5, "eligible_for_review": True})
    scored = score_parcels(poor, [IndicatorSpec("a", "a")], class_breaks=(0.2, 0.5))
    assert (scored["priority_class"] == "high").sum() == 2
