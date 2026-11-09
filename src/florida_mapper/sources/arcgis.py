"""Shared helpers for querying public ArcGIS REST feature layers."""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import requests
from shapely.geometry import MultiPolygon, Polygon

REQUEST_TIMEOUT = (15, 120)
MAX_FEATURE_BATCH = 500


def _request_json(
    url: str, params: dict[str, Any], *, method: str = "GET"
) -> dict[str, Any]:
    """Request ArcGIS JSON with a small retry budget for temporary failures."""
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            if method == "POST":
                response = requests.post(url, data=params, timeout=REQUEST_TIMEOUT)
            else:
                response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
            if response.status_code == 429 or response.status_code >= 500:
                response.raise_for_status()
            response.raise_for_status()
            payload = response.json()
            if "error" in payload:
                error = payload["error"]
                raise RuntimeError(
                    f"ArcGIS error {error.get('code')}: {error.get('message')}"
                )
            return payload
        except requests.RequestException as exc:
            last_error = exc
            if attempt == 2:
                break
            time.sleep(2**attempt)
    raise RuntimeError(f"ArcGIS request failed after retries: {last_error}")


def _write_metadata(path: Path, metadata: dict[str, Any]) -> None:
    """Write provenance JSON atomically beside a fetched layer."""
    metadata_path = path.with_suffix(".metadata.json")
    temporary = metadata_path.with_suffix(".metadata.json.tmp")
    temporary.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, metadata_path)


def fetch_arcgis_layer(
    *,
    layer_url: str,
    aoi: gpd.GeoDataFrame,
    output_path: Path,
    output_layer: str,
    out_fields: str | Sequence[str] = "*",
    source_name: str,
) -> tuple[int, Path]:
    """Fetch complete features intersecting an AOI, in bounded ID batches.

    The service is queried using the AOI envelope for an initial candidate
    search. Each returned feature is then checked against the exact AOI
    geometry locally. Feature geometry is preserved whole for later analysis.
    """
    if aoi.empty or aoi.crs is None:
        raise ValueError("The AOI must contain geometry and declare its CRS.")
    if not output_path.parent.exists():
        output_path.parent.mkdir(parents=True, exist_ok=True)

    aoi_wgs84 = aoi.to_crs("EPSG:4326")
    aoi_geometry = aoi_wgs84.geometry.make_valid().union_all()
    if aoi_geometry.is_empty:
        raise ValueError("The AOI has no usable geometry.")
    min_x, min_y, max_x, max_y = aoi_wgs84.total_bounds
    if min_x >= max_x or min_y >= max_y:
        raise ValueError("The AOI must have non-zero width and height.")

    layer_info = _request_json(layer_url, {"f": "json"})
    query_url = f"{layer_url.rstrip('/')}/query"
    id_payload = _request_json(
        query_url,
        {
            "where": "1=1",
            "geometry": json.dumps(
                {"xmin": min_x, "ymin": min_y, "xmax": max_x, "ymax": max_y}
            ),
            "geometryType": "esriGeometryEnvelope",
            "inSR": 4326,
            "spatialRel": "esriSpatialRelIntersects",
            "returnIdsOnly": "true",
            "f": "json",
        },
    )
    object_ids = id_payload.get("objectIds") or []
    maximum_records = int(layer_info.get("maxRecordCount", MAX_FEATURE_BATCH))
    batch_size = max(1, min(MAX_FEATURE_BATCH, maximum_records))

    if isinstance(out_fields, str):
        field_list = out_fields
    else:
        available = {field["name"] for field in layer_info.get("fields", [])}
        missing = set(out_fields) - available
        if missing:
            raise ValueError(f"Fields missing from {source_name}: {sorted(missing)}")
        field_list = ",".join(out_fields)

    temporary_path: Path | None = None
    written = 0
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{output_path.stem}_", suffix=".gpkg", dir=output_path.parent, delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
        temporary_path.unlink()

        for start in range(0, len(object_ids), batch_size):
            batch_ids = object_ids[start : start + batch_size]
            payload = _request_json(
                query_url,
                {
                    "objectIds": ",".join(map(str, batch_ids)),
                    "outFields": field_list,
                    "returnGeometry": "true",
                    "outSR": 4326,
                    "f": "geojson",
                },
                method="POST",
            )
            if payload.get("exceededTransferLimit"):
                raise RuntimeError(
                    f"ArcGIS truncated a {source_name} batch; refusing an incomplete output."
                )
            features = payload.get("features", [])
            if not features:
                continue

            batch = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
            valid_for_test = batch.geometry.make_valid()
            batch = batch.loc[valid_for_test.intersects(aoi_geometry)].copy()
            batch = batch.loc[batch.geometry.notna() & ~batch.geometry.is_empty]
            if batch.empty:
                continue
            batch.geometry = batch.geometry.map(
                lambda geometry: MultiPolygon([geometry])
                if isinstance(geometry, Polygon)
                else geometry
            )

            batch.to_file(
                temporary_path,
                layer=output_layer,
                driver="GPKG",
                index=False,
                mode="a" if written else "w",
            )
            written += len(batch)

        if not written:
            raise ValueError(f"No {source_name} features intersect the selected AOI.")
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

    metadata = {
        "source_name": source_name,
        "source_url": layer_url,
        "source_layer": layer_info.get("name"),
        "retrieved_utc": datetime.now(UTC).isoformat(),
        "feature_count": written,
        "query_extent_wgs84": [float(min_x), float(min_y), float(max_x), float(max_y)],
        "query_geometry": "AOI envelope sent to service; exact AOI intersection checked locally",
        "output_crs": "EPSG:4326",
        "fields_requested": field_list,
    }
    _write_metadata(output_path, metadata)
    return written, output_path
