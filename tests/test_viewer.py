"""The static viewer must agree with the pipeline it displays.

The viewer re-weights indicators in the browser. That is a second implementation of the
scoring rules, so it can drift from ``scoring.py`` silently. These tests pin the export
format and, where Node is available, run the viewer's own scoring against a real pipeline
output and require exact agreement.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
VIEWER = REPO / "viewer"
SCORED = REPO / "data" / "processed" / "hillsborough_river_parcel_scored.gpkg"

needs_output = pytest.mark.skipif(
    not SCORED.is_file(), reason="needs a pipeline run in data/processed"
)


def test_the_viewer_ships_its_own_map_library():
    """A CDN that is unreachable during a demo should not be able to break the page."""
    assert (VIEWER / "vendor" / "maplibre-gl.js").is_file()
    assert (VIEWER / "vendor" / "maplibre-gl.css").is_file()
    page = (VIEWER / "index.html").read_text(encoding="utf-8")
    assert 'src="vendor/maplibre-gl.js"' in page
    assert "unpkg.com" not in page and "jsdelivr" not in page


def test_the_page_references_only_files_that_exist():
    page = (VIEWER / "index.html").read_text(encoding="utf-8")
    for asset in ("style.css", "app.js", "vendor/maplibre-gl.css", "vendor/maplibre-gl.js"):
        assert asset in page, asset
        assert (VIEWER / asset).is_file(), asset


@needs_output
def test_export_builds_a_payload_the_viewer_can_read():
    import geopandas as gpd

    from florida_mapper.export_viewer import build_payload, load_indicator_metadata

    parcels = gpd.read_file(SCORED, layer=SCORED.stem)
    indicators, breaks = load_indicator_metadata(REPO / "config" / "indicators.toml")
    payload = build_payload(
        parcels, indicators=indicators, class_breaks=breaks, region="t", simplify_m=4.0
    )

    meta = payload["metadata"]
    assert meta["scorable"] == int(parcels["priority_score"].notna().sum())
    assert [i["name"] for i in meta["indicators"]] == [
        "natural_cover",
        "wetland",
        "connectivity",
        "size",
    ]
    assert [i["name"] for i in meta["measured_only"]] == ["land_cost", "surface_water"]

    # Identity must be unique, which PARCEL_ID is not.
    ids = [f["properties"]["rid"] for f in payload["features"]]
    assert len(ids) == len(set(ids)), "analysis_row_id is not unique in the export"
    assert len({f["properties"]["id"] for f in payload["features"]}) < len(ids)


@needs_output
def test_export_refuses_a_layer_it_cannot_re_weight():
    import geopandas as gpd

    from florida_mapper.export_viewer import build_payload, load_indicator_metadata

    parcels = gpd.read_file(SCORED, layer=SCORED.stem)
    stripped = parcels.drop(columns=[c for c in parcels.columns if c.startswith("std_")])
    indicators, breaks = load_indicator_metadata(REPO / "config" / "indicators.toml")
    with pytest.raises(ValueError, match="standardised"):
        build_payload(stripped, indicators=indicators, class_breaks=breaks, region="t")


def _inlined_payload(page: Path) -> dict:
    """The data a standalone page carries, as the browser would read it."""
    import re

    text = page.read_text(encoding="utf-8")
    match = re.search(r"window\.FCPM_DATA=(.*?);</script>", text, re.DOTALL)
    assert match, f"{page.name} carries no inlined data"
    return json.loads(match.group(1).replace("<\\/", "</"))


def _scratch_viewer(root: Path) -> Path:
    """A viewer folder with the real index.html, so a standalone page can be built in it."""
    viewer = root / "viewer"
    (viewer / "data").mkdir(parents=True)
    shutil.copy(VIEWER / "index.html", viewer / "index.html")
    return viewer


def test_geojson_and_standalone_page_are_written_from_one_payload(tmp_path):
    from florida_mapper.export_viewer import write_viewer_files

    viewer = _scratch_viewer(tmp_path)
    payload = {
        "type": "FeatureCollection",
        "metadata": {"region": "t", "note": "</script> must not end the inline block"},
        "features": [],
    }
    geojson, page = write_viewer_files(payload, viewer / "data" / "t.geojson")

    assert geojson == viewer / "data" / "t.geojson"
    assert page == viewer / "t.html"
    assert json.loads(geojson.read_text(encoding="utf-8")) == payload
    assert _inlined_payload(page) == payload


RAW = REPO / "data" / "raw" / "fetched" / "hillsborough_river"


@pytest.mark.skipif(
    not (RAW / "parcels.gpkg").is_file() or not (RAW / "fnai_flma.gpkg").is_file(),
    reason="needs fetched extracts in data/raw/fetched/hillsborough_river",
)
def test_a_pipeline_run_refreshes_the_standalone_page(tmp_path):
    """Regression: only export_viewer wrote <region>.html, so after a pipeline re-run the
    double-click page kept showing the previous scores while the served viewer moved on."""
    import sys

    viewer = _scratch_viewer(tmp_path)
    geojson = viewer / "data" / "hillsborough_river.geojson"
    result = subprocess.run(
        [
            sys.executable, "-m", "florida_mapper.pipeline",
            "--bbox", "-82.26", "28.11", "-82.19", "28.18",
            "--region", "hillsborough_river", "--target-crs", "EPSG:6439",
            "--skip-fetch", "--skip-preflight",
            "--processed-root", str(tmp_path / "processed"),
            "--viewer-data", str(geojson),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    page = viewer / "hillsborough_river.html"
    assert page.is_file(), result.stdout
    assert _inlined_payload(page) == json.loads(geojson.read_text(encoding="utf-8"))


@needs_output
@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the viewer's code")
def test_viewer_scoring_agrees_with_the_pipeline(tmp_path):
    """Run app.js's own scoring and require it to reproduce the written output exactly."""
    import geopandas as gpd

    from florida_mapper.export_viewer import build_payload, load_indicator_metadata

    parcels = gpd.read_file(SCORED, layer=SCORED.stem)
    indicators, breaks = load_indicator_metadata(REPO / "config" / "indicators.toml")
    payload = build_payload(
        parcels, indicators=indicators, class_breaks=breaks, region="t", simplify_m=4.0
    )
    geojson = tmp_path / "t.geojson"
    geojson.write_text(json.dumps(payload), encoding="utf-8")

    scored = parcels.loc[parcels["priority_score"].notna()]
    expected = {
        str(int(row["analysis_row_id"])): {
            "score": float(row["priority_score"]),
            "cls": str(row["priority_class"]),
        }
        for _, row in scored.iterrows()
    }
    expected_path = tmp_path / "expected.json"
    expected_path.write_text(json.dumps(expected), encoding="utf-8")

    result = subprocess.run(
        ["node", "verify_scoring.mjs", str(geojson), str(expected_path)],
        cwd=VIEWER,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "AGREES with the pipeline" in result.stdout


def _has_jsdom() -> bool:
    if shutil.which("node") is None:
        return False
    probe = subprocess.run(
        ["node", "-e", "require('jsdom')"],
        capture_output=True,
        text=True,
        check=False,
    )
    return probe.returncode == 0


@needs_output
@pytest.mark.skipif(not _has_jsdom(), reason="needs Node with jsdom to boot the page")
def test_the_standalone_page_boots_and_renders():
    """Boot the real page in a headless DOM: data in, panels out, weights live.

    MapLibre is stubbed because it needs WebGL, so this proves the page works, not that
    the map looks right.
    """
    page = REPO / "viewer" / "hillsborough_river.html"
    if not page.is_file():
        pytest.skip("run the exporter first to build the standalone page")
    result = subprocess.run(
        ["node", "render_check.mjs", str(page)],
        cwd=VIEWER,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PAGE RENDERS" in result.stdout
    assert "ranked rows    : 10" in result.stdout
    assert "weight sliders : 4" in result.stdout
