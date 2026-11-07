"""Fetch local-extent FHD 24K area features from Florida DEP's public service."""

from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import requests


LAYER_URL = "https://ca.dep.state.fl.us/arcgis/rest/services/OpenData/FHD/MapServer/5"
TARGET_CRS = "EPSG:6439"
REQUEST_TIMEOUT = 90


def _arcgis_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    if "error" in payload:
        error = payload["error"]
        raise RuntimeError(f"DEP ArcGIS service error {error.get('code')}: {error.get('message')}")
    return payload


def fetch_fhd_areas(parcel_data: gpd.GeoDataFrame, output_path: Path) -> tuple[int, Path]:
    """Fetch FHD 24K area polygons intersecting the parcel layer's bounding box."""
    if parcel_data.empty:
        raise ValueError("The selected parcel layer is empty.")
    if parcel_data.crs is None:
        raise ValueError("The selected parcel layer has no CRS; cannot query DEP safely.")

    bounds = parcel_data.to_crs(TARGET_CRS).total_bounds
    if not all(math.isfinite(float(value)) for value in bounds):
        raise ValueError("Could not determine valid parcel bounds for the DEP query.")

    query_url = f"{LAYER_URL}/query"
    ids_payload = _arcgis_json(
        query_url,
        {
            "where": "1=1",
            "geometry": json.dumps(
                {"xmin": bounds[0], "ymin": bounds[1], "xmax": bounds[2], "ymax": bounds[3]}
            ),
            "geometryType": "esriGeometryEnvelope",
            "inSR": 6439,
            "spatialRel": "esriSpatialRelIntersects",
            "returnIdsOnly": "true",
            "f": "json",
        },
    )
    object_ids = ids_payload.get("objectIds") or []
    layer_info = _arcgis_json(LAYER_URL, {"f": "json"})
    batch_size = min(500, int(layer_info.get("maxRecordCount", 500)))

    feature_rows: list[dict[str, Any]] = []
    for start in range(0, len(object_ids), batch_size):
        batch_ids = object_ids[start : start + batch_size]
        payload = _arcgis_json(
            query_url,
            {
                "objectIds": ",".join(map(str, batch_ids)),
                "outFields": "*",
                "returnGeometry": "true",
                "outSR": 4326,
                "f": "geojson",
            },
        )
        if payload.get("exceededTransferLimit"):
            raise RuntimeError("DEP returned a truncated batch; refusing to save incomplete data.")
        feature_rows.extend(payload.get("features", []))

    if feature_rows:
        water_areas = gpd.GeoDataFrame.from_features(feature_rows, crs="EPSG:4326")
    else:
        water_areas = gpd.GeoDataFrame({"geometry": gpd.GeoSeries([], crs="EPSG:4326")})

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{output_path.stem}_", suffix=".gpkg", dir=output_path.parent, delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
        temporary_path.unlink()
        water_areas.to_file(temporary_path, layer="fhd_24k_areas", driver="GPKG", index=False)
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()

    metadata_path = output_path.with_suffix(".metadata.json")
    metadata = {
        "source": LAYER_URL,
        "layer_name": layer_info.get("name", "FHD 24K Area"),
        "retrieved_utc": datetime.now(UTC).isoformat(),
        "features": len(water_areas),
        "query_crs": TARGET_CRS,
        "query_extent": [float(value) for value in bounds],
        "output_crs": "EPSG:4326",
        "note": "Public DEP FHD area features intersecting the selected parcel layer extent.",
    }
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return len(water_areas), output_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parcels", type=Path, required=True, help="Parcel GeoPackage to set query extent.")
    parser.add_argument("--parcel-layer", help="Parcel layer name; defaults to the first vector layer.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/processed/fhd_24k_areas.gpkg"),
        help="Output GeoPackage path.",
    )
    args = parser.parse_args()
    parcel_data = gpd.read_file(args.parcels, layer=args.parcel_layer)
    count, saved_path = fetch_fhd_areas(parcel_data, args.output)
    print(f"Saved {count:,} FHD 24K area features to {saved_path}")


if __name__ == "__main__":
    main()
