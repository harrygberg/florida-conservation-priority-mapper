"""The server only serves; it must not become a second place where scoring happens."""

from __future__ import annotations

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from florida_mapper import server


@pytest.fixture(scope="module")
def client():
    return fastapi_testclient.TestClient(server.create_app())


def test_health_reports_what_it_can_serve(client):
    body = client.get("/api/health").json()
    assert body["ok"] is True
    assert body["viewer"] is True


def test_regions_lists_exports_with_their_shape(client):
    body = client.get("/api/regions").json()
    if not body["regions"]:
        assert "export_viewer" in body["hint"]
        pytest.skip("no exports on disk")
    entry = body["regions"][0]
    assert entry["parcels"] >= entry["scorable"] >= 0
    assert entry["indicators"]


def test_a_missing_region_is_a_clean_404(client):
    response = client.get("/api/data/not_a_region")
    assert response.status_code == 404
    assert "not_a_region" in response.json()["detail"]


@pytest.mark.parametrize(
    "region", ["../secrets", "..%2Fsecrets", "../../pyproject", "a/../../b"]
)
def test_region_names_cannot_escape_the_data_folder(client, region):
    """A region name is a filename, not a path; it must not reach outside viewer/data."""
    response = client.get(f"/api/data/{region}")
    assert response.status_code in (404, 307, 400), response.status_code
    assert "pyproject" not in response.text


def test_the_page_and_its_assets_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Florida Conservation Priority Mapper" in page.text
    for asset in ("/style.css", "/app.js"):
        assert client.get(asset).status_code == 200, asset


def test_the_server_does_not_score():
    """Scoring lives in the pipeline and the browser; a third copy would drift.

    Checked against the parsed module rather than its text, so prose in the docstring
    about what the server deliberately does not do cannot fail the test.
    """
    import ast
    from pathlib import Path

    tree = ast.parse(Path(server.__file__).read_text(encoding="utf-8"))

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert not {m for m in imported if m.endswith(("scoring", "indicators", "processing"))}

    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for forbidden in ("rescore", "standardise", "score_parcels", "classify_scores"):
        assert forbidden not in names, forbidden


def test_the_viewer_serves_without_fastapi(tmp_path):
    """FastAPI is an optional extra. A machine that cannot install it must still serve.

    Regression: FastAPI was a required dependency, so `uv run` tried to reach PyPI before
    anything could start, and a blocked network stopped the viewer entirely.
    """
    import importlib
    import socket
    import sys
    import threading
    import urllib.request

    saved = {m: sys.modules[m] for m in list(sys.modules) if m.split(".")[0] in {"fastapi", "starlette"}}
    for name in saved:
        del sys.modules[name]
    sys.modules["fastapi"] = None
    try:
        offline = importlib.reload(importlib.import_module("florida_mapper.server"))
        assert offline.HAVE_FASTAPI is False
        assert offline.app is None

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        thread = threading.Thread(
            target=offline.serve_with_stdlib, args=("127.0.0.1", port), daemon=True
        )
        thread.start()

        last = None
        for _ in range(40):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
                    body = response.read().decode("utf-8", "replace")
                    assert response.status == 200
                    assert "Florida Conservation Priority Mapper" in body
                    break
            except Exception as error:  # noqa: BLE001 - retrying while the server binds
                last = error
                import time

                time.sleep(0.1)
        else:
            pytest.fail(f"stdlib server never answered: {last}")
    finally:
        sys.modules.pop("fastapi", None)
        sys.modules.update(saved)
        importlib.reload(importlib.import_module("florida_mapper.server"))
