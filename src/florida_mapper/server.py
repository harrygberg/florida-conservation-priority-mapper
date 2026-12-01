"""Serve the viewer and its data over http.

The viewer is plain HTML, CSS and JavaScript; this only serves it and the exported
GeoJSON. No scoring happens here -- the pipeline fits the standardised values and the
browser re-weights them -- so the server stays a file server with a small index on top.

```bash
uv run python -m florida_mapper.server          # http://127.0.0.1:8000
uv run python -m florida_mapper.server --port 9000 --no-open
```
"""

from __future__ import annotations

import argparse
import json
import threading
import webbrowser

from .paths import project_path

try:  # FastAPI is an optional extra; the standard library serves the viewer without it.
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles

    HAVE_FASTAPI = True
except ImportError:  # pragma: no cover - exercised on machines without the extra
    HAVE_FASTAPI = False

VIEWER_DIR = project_path("viewer")
DATA_DIR = VIEWER_DIR / "data"


def available_regions() -> list[dict]:
    """List the exports the viewer can open, newest first."""
    if not DATA_DIR.is_dir():
        return []
    regions = []
    for path in sorted(DATA_DIR.glob("*.geojson")):
        entry = {"region": path.stem, "bytes": path.stat().st_size}
        try:
            # Only the metadata is needed; reading it costs one parse of the file.
            payload = json.loads(path.read_text(encoding="utf-8"))
            meta = payload.get("metadata", {})
            entry.update(
                {
                    "parcels": meta.get("parcels"),
                    "scorable": meta.get("scorable"),
                    "indicators": [i["name"] for i in meta.get("indicators", [])],
                }
            )
        except (OSError, ValueError) as error:
            entry["error"] = f"could not read: {error}"
        regions.append(entry)
    regions.sort(key=lambda r: r["region"])
    return regions


def create_app():
    """Build the FastAPI app. Only called when the optional extra is installed."""
    if not HAVE_FASTAPI:
        raise RuntimeError("FastAPI is not installed; install the 'api' extra.")
    app = FastAPI(
        title="Florida Conservation Priority Mapper",
        description="Serves the parcel viewer and the exports the pipeline produces.",
        version="0.1.0",
    )

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "viewer": VIEWER_DIR.is_dir(), "regions": len(available_regions())}

    @app.get("/api/regions")
    def regions() -> JSONResponse:
        found = available_regions()
        if not found:
            return JSONResponse(
                {
                    "regions": [],
                    "hint": (
                        "No exports yet. Run: uv run python -m florida_mapper.export_viewer "
                        "--parcels data/processed/<region>_parcel_scored.gpkg"
                    ),
                },
                status_code=200,
            )
        return JSONResponse({"regions": found})

    @app.get("/api/data/{region}")
    def region_data(region: str) -> FileResponse:
        # Resolve inside DATA_DIR so a crafted region cannot escape the folder.
        candidate = (DATA_DIR / f"{region}.geojson").resolve()
        if DATA_DIR.resolve() not in candidate.parents or not candidate.is_file():
            raise HTTPException(status_code=404, detail=f"No export for region {region!r}.")
        return FileResponse(candidate, media_type="application/geo+json")

    if VIEWER_DIR.is_dir():
        # Mounted last so the API routes above win on a path clash.
        app.mount("/", StaticFiles(directory=VIEWER_DIR, html=True), name="viewer")

    return app


app = create_app() if HAVE_FASTAPI else None


def serve_with_stdlib(host: str, port: int) -> None:
    """Serve the viewer folder with http.server.

    The page fetches its data as a plain file, so static serving is all it needs. This
    path has no third-party dependencies at all, which matters on a machine that cannot
    install anything.
    """
    import functools
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(VIEWER_DIR))
    with ThreadingHTTPServer((host, port), handler) as httpd:
        httpd.serve_forever()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--region", default=None, help="Region to open in the browser.")
    parser.add_argument("--no-open", action="store_true", help="Do not open a browser.")
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args(argv)

    regions = available_regions()
    if not regions:
        print("No exports found in viewer/data/.")
        print("Run the pipeline, or: uv run python -m florida_mapper.export_viewer \\")
        print("  --parcels data/processed/<region>_parcel_scored.gpkg")
    else:
        print(f"Serving {len(regions)} region(s): " + ", ".join(r["region"] for r in regions))

    region = args.region or (regions[0]["region"] if regions else None)
    url = f"http://{args.host}:{args.port}/" + (f"?region={region}" if region else "")
    print(f"\n  {url}\n")

    if not args.no_open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    if HAVE_FASTAPI:
        import uvicorn

        uvicorn.run(
            "florida_mapper.server:app" if args.reload else app,
            host=args.host,
            port=args.port,
            reload=args.reload,
            log_level="warning",
        )
    else:
        print("Serving with the standard library (install the 'api' extra for the JSON API).")
        try:
            serve_with_stdlib(args.host, args.port)
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
