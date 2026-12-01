"""The dashboard must load whatever the pipeline actually produced.

Regression: ``app.py`` hardcoded ``tampa_parcel_review.gpkg`` and the layer name
``tampa_parcel_review``. No pipeline run has ever written that name -- regions are
written as ``<region>_parcel_review`` and ``<region>_parcel_scored`` -- so the app
stopped at "GeoPackage not found" before any data could be read, and the message
pointed at the path rather than at the missing default.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"
PROCESSED_DIR = APP_PATH.parent / "data" / "processed"


def _app_namespace() -> dict:
    """Execute app.py's definitions without Streamlit's script runner.

    Only functions, imports and upper-case constants are executed, so the
    Streamlit page body (which needs a live script run context) is skipped.
    """
    tree = ast.parse(APP_PATH.read_text(encoding="utf-8"))

    def wanted(node: ast.stmt) -> bool:
        if isinstance(node, (ast.FunctionDef, ast.Import, ast.ImportFrom)):
            return True
        if isinstance(node, ast.Assign):
            return all(isinstance(t, ast.Name) and t.id.isupper() for t in node.targets)
        return False

    module = ast.Module(body=[n for n in tree.body if wanted(n)], type_ignores=[])
    namespace = {"__name__": "app_under_test", "__file__": str(APP_PATH)}
    exec(compile(module, str(APP_PATH), "exec"), namespace)  # noqa: S102
    return namespace


@pytest.fixture(scope="module")
def app() -> dict:
    return _app_namespace()


def test_display_labels_cover_every_column_the_table_shows(app):
    """A reader should never meet a raw storage name in the record table."""
    import pandas as pd

    frame = pd.DataFrame(
        {
            c: [0]
            for c in [
                *app["IDENTITY_COLUMNS"],
                "priority_score",
                "priority_class",
                "parcel_area_acres",
                "contrib_natural_cover",
                "indicators_scored",
                "score_weight_coverage",
                "eligible_for_scoring",
                *app["REVIEW_COLUMNS"],
            ]
        }
    )
    for column in app["table_columns_for"](frame):
        label = app["display_label"](column)
        assert label != column or column in app["DISPLAY_LABELS"], column
        assert "_" not in label, (column, label)


def test_app_has_no_hardcoded_default_geopackage():
    source = APP_PATH.read_text(encoding="utf-8")
    assert "DEFAULT_GPKG" not in source
    assert "DEFAULT_LAYER" not in source
    assert "tampa_parcel_review" not in source


def test_discovery_prefers_scored_outputs(app, tmp_path, monkeypatch):
    monkeypatch.setitem(app, "PROCESSED_DIR", tmp_path)
    for name in ("b_parcel_review.gpkg", "a_parcel_scored.gpkg", "notes.txt"):
        (tmp_path / name).write_bytes(b"")
    found = [path.name for path in app["discover_processed_layers"]()]
    assert found == ["a_parcel_scored.gpkg", "b_parcel_review.gpkg"]


def test_discovery_is_empty_when_nothing_has_been_produced(app, tmp_path, monkeypatch):
    monkeypatch.setitem(app, "PROCESSED_DIR", tmp_path / "absent")
    assert app["discover_processed_layers"]() == []


@pytest.mark.parametrize(
    ("stem", "region"),
    [
        ("hillsborough_river_parcel_scored", "hillsborough_river"),
        ("hillsborough_river_parcel_review", "hillsborough_river"),
        ("tampa_test_parcel_scored", "tampa_test"),
    ],
)
def test_hydrography_path_follows_the_selected_region(app, stem, region):
    guessed = app["guess_hydro_path"](Path(f"data/processed/{stem}.gpkg"))
    assert guessed.parent.name == region
    assert guessed.name == "fhd_24k_areas.gpkg"


def test_review_layers_degrade_instead_of_failing(app):
    """A review layer carries no score, so score-only columns must simply be absent."""
    import pandas as pd

    review = pd.DataFrame(
        {
            "analysis_row_id": [1],
            "PARCEL_ID": ["x"],
            "protected_overlap": [False],
            "fully_protected": [False],
            "eligible_for_review": [True],
        }
    )
    assert app["has_scores"](review) is False
    assert app["SCORE_COLUMN"] not in app["table_columns_for"](review)
    assert app["contribution_columns"](review) == []


def test_scored_layers_lead_with_the_score(app):
    import pandas as pd

    scored = pd.DataFrame(
        {
            "analysis_row_id": [1],
            "PARCEL_ID": ["x"],
            "priority_score": [0.5],
            "priority_class": ["high"],
            "contrib_size": [0.2],
            "contrib_wetland": [0.3],
            "protected_overlap": [False],
        }
    )
    columns = app["table_columns_for"](scored)
    assert app["has_scores"](scored) is True
    assert columns.index("priority_score") < columns.index("protected_overlap")
    assert app["contribution_columns"](scored) == ["contrib_size", "contrib_wetland"]


def test_unscored_parcels_are_shaded_apart_from_scored_ones(app):
    """Ineligible parcels carry a null score; they must not read as low priority."""
    high = app["priority_style"]({"properties": {"priority_class": "high", "priority_score": 0.9}})
    low = app["priority_style"]({"properties": {"priority_class": "low", "priority_score": 0.2}})
    unscored = app["priority_style"]({"properties": {"priority_class": None, "priority_score": None}})
    assert high["fillColor"] != low["fillColor"]
    assert unscored["fillColor"] == app["NOT_SCORED_FILL"]
    assert unscored["fillOpacity"] < low["fillOpacity"]


def test_priority_map_draws_the_highest_scoring_parcels(app):
    """Regression: row selection led with the overlap flag, so a priority-coloured map
    filled up with already-protected parcels instead of the model's top candidates."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    rows = 40
    frame = gpd.GeoDataFrame(
        {
            "priority_score": [i / rows for i in range(rows)],
            "protected_overlap": [i < 30 for i in range(rows)],
            "protected_overlap_ratio": [0.5 if i < 30 else 0.0 for i in range(rows)],
        },
        geometry=[Point(i, i) for i in range(rows)],
        crs="EPSG:4326",
    )
    frame.loc[frame.index[:5], "priority_score"] = pd.NA

    picked = app["choose_map_rows"](frame, 10, "priority")
    assert len(picked) == 10
    assert picked["priority_score"].notna().all()
    assert picked["priority_score"].min() >= frame["priority_score"].nlargest(10).min()

    overlap_picked = app["choose_map_rows"](frame, 10, "overlap")
    assert overlap_picked["protected_overlap"].all()


@pytest.mark.skipif(
    not (PROCESSED_DIR / "hillsborough_river_parcel_review.gpkg").is_file(),
    reason="needs a pipeline run in data/processed",
)
def test_no_metric_is_shown_twice_on_either_layer():
    """Regression: the review layer briefly showed the same three counts in two places."""
    from streamlit.testing.v1 import AppTest

    for suffix in ("_parcel_scored.gpkg", "_parcel_review.gpkg"):
        harness = AppTest.from_file(str(APP_PATH), default_timeout=180)
        harness.run()
        picker = next(sb for sb in harness.selectbox if sb.label == "Processed output")
        picker.set_value(next(o for o in picker.options if o.endswith(suffix)))
        harness.run()
        assert not harness.exception, [e.value for e in harness.exception]
        labels = [metric.label for metric in harness.metric]
        assert len(labels) == len(set(labels)), (suffix, labels)


@pytest.mark.skipif(
    not (PROCESSED_DIR / "hillsborough_river_parcel_scored.gpkg").is_file(),
    reason="needs a pipeline run in data/processed",
)
def test_the_app_runs_against_a_real_scored_output():
    """End-to-end: the page body must execute and default to a file that exists."""
    from streamlit.testing.v1 import AppTest

    harness = AppTest.from_file(str(APP_PATH), default_timeout=180)
    harness.run()

    assert not harness.exception, [e.value for e in harness.exception]
    assert not harness.error, [e.value for e in harness.error]

    picked = next(sb for sb in harness.selectbox if sb.label == "Processed output")
    assert picked.value.endswith("_parcel_scored.gpkg")

    labels = [metric.label for metric in harness.metric]
    assert "High priority" in labels

    # The record table is shown with readable labels, not storage names.
    tables = [frame.value for frame in harness.dataframe]
    assert tables, "no dataframe rendered"
    records = [frame for frame in tables if "Score" in frame.columns]
    assert records, [list(frame.columns) for frame in tables]
    assert "Class" in records[0].columns
    assert "priority_score" not in records[0].columns

    # The weights the pipeline used are stated on the page.
    weights = [frame for frame in tables if "Indicator" in frame.columns]
    assert weights, [list(frame.columns) for frame in tables]
    assert set(weights[0]["Indicator"]) >= {"natural_cover", "wetland", "size"}


# --- live re-weighting -------------------------------------------------------
#
# The dashboard recomputes the score from the stored ``std_*`` columns rather than
# re-running the pipeline. That is only legitimate while it reproduces the pipeline
# bit for bit, so these tests compare against a real pipeline output.

SCORED_GPKG = PROCESSED_DIR / "hillsborough_river_parcel_scored.gpkg"
needs_output = pytest.mark.skipif(
    not SCORED_GPKG.is_file(), reason="needs a pipeline run in data/processed"
)


def _configured_weights() -> tuple[dict[str, float], tuple[float, float]]:
    import tomllib

    config = tomllib.loads(
        (APP_PATH.parent / "config" / "indicators.toml").read_text(encoding="utf-8")
    )
    weights = {i["name"]: float(i.get("weight", 1.0)) for i in config["indicator"]}
    breaks = tuple(float(b) for b in config["scoring"]["class_breaks"])
    return weights, breaks


@needs_output
def test_rescore_reproduces_the_pipeline_exactly(app):
    """At the configured weights the dashboard must agree with the written output."""
    import geopandas as gpd

    stored = gpd.read_file(SCORED_GPKG, layer=SCORED_GPKG.stem)
    weights, breaks = _configured_weights()
    again = app["rescore"](stored, weights, class_breaks=breaks)

    scored = stored["priority_score"].notna()
    assert (again["priority_score"].notna() == scored).all()

    for column in (
        "priority_score",
        "score_weight_coverage",
        "contrib_natural_cover",
        "contrib_wetland",
        "contrib_connectivity",
        "contrib_size",
    ):
        difference = (
            again.loc[scored, column].astype(float) - stored.loc[scored, column].astype(float)
        ).abs().max()
        assert difference == 0.0, (column, difference)

    assert (
        again.loc[scored, "priority_class"].astype(str)
        == stored.loc[scored, "priority_class"].astype(str)
    ).all()


@needs_output
def test_contributions_sum_to_the_score_at_any_weighting(app):
    import geopandas as gpd
    import numpy as np

    stored = gpd.read_file(SCORED_GPKG, layer=SCORED_GPKG.stem)
    weights, breaks = _configured_weights()
    weights = {**weights, "natural_cover": 2.5, "size": 0.25}
    again = app["rescore"](stored, weights, class_breaks=breaks)

    scored = again["priority_score"].notna()
    parts = again.loc[scored, app["contribution_columns"](again)].sum(axis=1)
    assert np.allclose(parts, again.loc[scored, "priority_score"], atol=1e-12)


@needs_output
def test_reweighting_moves_the_ranking_but_not_the_class_sizes(app):
    """Percentile breaks mean the counts hold while the membership churns."""
    import geopandas as gpd

    stored = gpd.read_file(SCORED_GPKG, layer=SCORED_GPKG.stem)
    weights, breaks = _configured_weights()
    base = app["rescore"](stored, weights, class_breaks=breaks)
    alt = app["rescore"](
        stored, {**weights, "natural_cover": 3.0}, class_breaks=breaks
    )

    assert set(base.nlargest(100, "priority_score").index) != set(
        alt.nlargest(100, "priority_score").index
    )
    def counts(frame):
        return frame["priority_class"].astype("string").value_counts().to_dict()

    assert counts(base) == counts(alt)


def test_rescore_leaves_a_layer_without_standardised_columns_alone(app):
    """A review layer carries no std_ columns, so re-weighting must be a no-op."""
    import pandas as pd

    review = pd.DataFrame({"PARCEL_ID": ["a"], "protected_overlap": [False]})
    assert app["rescore"](review, {"natural_cover": 1.0}).equals(review)


@needs_output
def test_weight_sliders_rerank_the_running_app():
    from streamlit.testing.v1 import AppTest

    harness = AppTest.from_file(str(APP_PATH), default_timeout=300)
    harness.run()
    assert not harness.exception, [e.value for e in harness.exception]

    table = next(f.value for f in harness.dataframe if "Score" in f.value.columns)
    before = table["Parcel ID"].head(5).tolist()

    slider = next(s for s in harness.sidebar.slider if s.label == "Natural cover")
    slider.set_value(3.0)
    harness.run()
    assert not harness.exception, [e.value for e in harness.exception]

    after_table = next(f.value for f in harness.dataframe if "Score" in f.value.columns)
    assert after_table["Parcel ID"].head(5).tolist() != before

    labels = [m.label for m in harness.metric]
    assert "High priority" in labels
