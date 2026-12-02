"""Export a scored parcel layer as GeoJSON for the static viewer.

The viewer re-weights indicators in the browser. That is only possible because the
standardised values are computed once, when the pipeline runs, and do not depend on the
weights -- so they are carried into the export and re-weighted client side. The pipeline
standardises every measurable indicator, including those at weight 0, and the export
carries every weight preset, so the viewer can switch presets without a re-run. Raw
measurements travel with each parcel so the viewer can explain a score without a server.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd

from .indicators import ELIGIBILITY_COLUMN
from .paths import project_path
from .score import METHOD_COLUMN
from .scoring import SCORE_COLUMN, load_indicator_config, load_weight_presets

DEFAULT_CONFIG = project_path("config", "indicators.toml")
DEFAULT_OUTPUT_DIR = project_path("viewer", "data")

STD_PREFIX = "std_"
# Kept small on purpose: every property is shipped once per parcel.
DETAIL_COLUMNS = (
    "parcel_area_acres",
    "lc_natural_ratio",
    "lc_wetland_ratio",
    "distance_to_protected_m",
    "protected_overlap_ratio",
    "land_value_per_acre",
)
INDICATOR_LABELS = {
    "natural_cover": "Natural cover",
    "wetland": "Wetland",
    "connectivity": "Near protected land",
    "size": "Parcel size",
    "land_cost": "Land cost",
    "surface_water": "Surface water",
}


def _clean(value: Any) -> Any:
    """Drop NaN so the GeoJSON carries null rather than a float that will not parse."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (pd.Timestamp,)):
        return str(value)
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, AttributeError):
            return None
    if isinstance(value, float) and pd.isna(value):
        return None
    return value


def load_indicator_metadata(
    config_path: Path, *, preset: str | None = None
) -> tuple[list[dict], tuple[float, float]]:
    """Read indicator names, weights and descriptions from the pipeline's own config."""
    specs, options, _ = load_indicator_config(config_path, preset=preset)
    indicators = [
        {
            "name": spec.name,
            "label": INDICATOR_LABELS.get(spec.name, spec.name),
            "weight": float(spec.weight),
            "direction": spec.direction,
            "description": spec.description,
        }
        for spec in specs
    ]
    breaks = options.get("class_breaks", [0.2, 0.5])
    return indicators, (float(breaks[0]), float(breaks[1]))


def _stored(parcels: pd.DataFrame, column: str) -> str | None:
    """A run-level value the pipeline wrote on every row, such as the preset name."""
    values = parcels.get(column, pd.Series(dtype=object)).dropna()
    return str(values.iloc[0]) if not values.empty else None


def build_payload(
    parcels: gpd.GeoDataFrame,
    *,
    indicators: list[dict],
    class_breaks: tuple[float, float],
    region: str,
    method: str | None = None,
    presets: list[dict] | None = None,
    eligibility_rules: dict[str, Any] | None = None,
    simplify_m: float = 4.0,
    precision: int = 6,
) -> dict:
    """Turn a scored layer into the GeoJSON the viewer reads.

    ``indicators`` carries the run's own weights; ``presets`` every weight set the viewer may
    switch to. ``method`` defaults to the one the pipeline recorded on the layer. An indicator
    that is configured but has no standardised column -- it had no values in this run -- is
    listed under ``unavailable`` and offered as no slider.
    """
    available = [c[len(STD_PREFIX) :] for c in parcels.columns if c.startswith(STD_PREFIX)]
    if not available:
        raise ValueError(
            "This layer carries no standardised columns, so the viewer could not "
            "re-weight it. Export a *_parcel_scored.gpkg, not a review layer."
        )
    scorable = [i for i in indicators if i["name"] in available]
    if not scorable:
        raise ValueError("No configured indicator matches the layer's standardised columns.")

    if ELIGIBILITY_COLUMN in parcels.columns:
        eligible = parcels[ELIGIBILITY_COLUMN].fillna(False).astype(bool)
    else:
        eligible = pd.Series(True, index=parcels.index)

    working = parcels.copy()
    if simplify_m > 0:
        metric = working.to_crs("EPSG:6439")
        metric["geometry"] = metric.geometry.simplify(simplify_m, preserve_topology=True)
        working = metric.to_crs("EPSG:4326")
    else:
        working = working.to_crs("EPSG:4326")

    features = []
    for _, row in working.iterrows():
        if row.geometry is None or row.geometry.is_empty:
            continue
        # analysis_row_id is unique within a run; PARCEL_ID is not (the pipeline flags
        # repeated ones), so identity and label have to be different fields.
        properties: dict[str, Any] = {
            "rid": _clean(row.get("analysis_row_id")),
            "id": _clean(row.get("PARCEL_ID")),
            # Eligibility is not implied by the standardised values: an eligible parcel can
            # lack every measurement the current weights use, and must not then read as
            # having failed the gate.
            "el": 1 if eligible.loc[row.name] else 0,
            "area_ok": 1 if bool(row.get("meets_area_floor", True)) else 0,
            "habitat_ok": 1 if bool(row.get("meets_habitat_floor", True)) else 0,
        }
        for indicator in scorable:
            properties[indicator["name"]] = _clean(row.get(f"{STD_PREFIX}{indicator['name']}"))
        for column in DETAIL_COLUMNS:
            if column in working.columns:
                properties[column] = _clean(row.get(column))
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(gpd.GeoSeries([row.geometry]).to_json())["features"][0][
                    "geometry"
                ],
                "properties": properties,
            }
        )

    minx, miny, maxx, maxy = working.total_bounds
    scored_rows = int(parcels[SCORE_COLUMN].notna().sum()) if SCORE_COLUMN in parcels else 0
    return {
        "type": "FeatureCollection",
        "metadata": {
            "region": region,
            "scoring_preset": _stored(parcels, "scoring_preset"),
            "method": method or _stored(parcels, METHOD_COLUMN),
            "parcels": len(working),
            "eligible": int(eligible.sum()),
            "excluded_by_area": int(parcels.get("excluded_by_area_requirement", pd.Series(False, index=parcels.index)).fillna(False).astype(bool).sum()),
            "excluded_by_habitat": int(parcels.get("excluded_by_habitat_requirement", pd.Series(False, index=parcels.index)).fillna(False).astype(bool).sum()),
            "eligibility_rules": {
                "min_acres": float((eligibility_rules or {}).get("min_acres", 0.0)),
                "min_natural_habitat_ratio": float((eligibility_rules or {}).get("min_natural_habitat_ratio", 0.0)),
            },
            "scorable": scored_rows,
            "indicators": scorable,
            "unavailable": [i for i in indicators if i["name"] not in available],
            "presets": presets or [],
            "class_breaks": list(class_breaks),
            "bounds": [round(float(v), precision) for v in (minx, miny, maxx, maxy)],
        },
        "features": features,
    }



def build_standalone(payload: dict, viewer_dir: Path) -> str:
    """Inline the data into the page so it opens from disk with no server.

    Browsers block ``fetch`` on ``file://``, which is the one thing that stops the viewer
    being a file you double-click. Embedding the payload removes that fetch entirely;
    MapLibre still loads from the sibling ``vendor/`` folder, which a file:// page may do.
    """
    page = (viewer_dir / "index.html").read_text(encoding="utf-8")
    blob = json.dumps(payload, separators=(",", ":"))
    inlined = (
        "<script>window.FCPM_DATA="
        + blob.replace("</", "<\\/")
        + ";</script>\n<script src=\"app.js\"></script>"
    )
    if '<script src="app.js"></script>' not in page:
        raise ValueError("index.html no longer loads app.js the expected way.")
    return page.replace('<script src="app.js"></script>', inlined, 1)


def _viewer_dir_for(output: Path) -> Path:
    """The folder holding index.html that the standalone page is built from and sits in.

    The page loads app.js and vendor/ as siblings, so it has to live beside them: next to a
    ``data/`` folder when that folder belongs to a viewer, otherwise in the repository's own.
    """
    candidate = output.parent.parent
    if output.parent.name == "data" and (candidate / "index.html").is_file():
        return candidate
    return project_path("viewer")


def write_viewer_files(payload: dict, output: Path) -> tuple[Path, Path]:
    """Write the GeoJSON and the standalone page from one payload, so they cannot disagree.

    Both the exporter and the pipeline's export stage call this. The page is built before
    either file is written, so a page that cannot be built leaves the old pair untouched.
    """
    viewer_dir = _viewer_dir_for(output)
    standalone = viewer_dir / f"{payload['metadata']['region']}.html"
    page = build_standalone(payload, viewer_dir)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    standalone.write_text(page, encoding="utf-8")
    return output, standalone


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parcels", type=Path, required=True, help="A *_parcel_scored.gpkg")
    parser.add_argument("--layer", default=None, help="Layer name; defaults to the file stem")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--preset", help="Named weight preset from config/presets.toml.")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--simplify-m", type=float, default=4.0)
    args = parser.parse_args(argv)

    layer = args.layer or args.parcels.stem
    region = layer
    for suffix in ("_parcel_scored", "_parcel_review"):
        if region.endswith(suffix):
            region = region[: -len(suffix)]
            break

    parcels = gpd.read_file(args.parcels, layer=layer)
    preset = args.preset or _stored(parcels, "scoring_preset")
    indicators, class_breaks = load_indicator_metadata(args.config, preset=preset)
    # A layer scored before the method was recorded falls back to the config's own setting.
    _, options, eligibility_rules = load_indicator_config(args.config)
    method = _stored(parcels, METHOD_COLUMN) or str(options.get("method", "percentile"))
    payload = build_payload(
        parcels,
        indicators=indicators,
        class_breaks=class_breaks,
        region=region,
        method=method,
        presets=load_weight_presets(args.config),
        eligibility_rules=eligibility_rules,
        simplify_m=args.simplify_m,
    )

    output, standalone = write_viewer_files(
        payload, args.output or (DEFAULT_OUTPUT_DIR / f"{region}.geojson")
    )

    size_mb = output.stat().st_size / 1_048_576
    print(f"Wrote {output} ({size_mb:.1f} MB)")
    print(f"Wrote {standalone} ({standalone.stat().st_size / 1_048_576:.1f} MB) -- open this directly")
    print(f"  {payload['metadata']['parcels']:,} parcels, {payload['metadata']['scorable']:,} scorable")
    print(f"  indicators: {', '.join(i['name'] for i in payload['metadata']['indicators'])}")
    if payload["metadata"]["unavailable"]:
        names = ", ".join(i["name"] for i in payload["metadata"]["unavailable"])
        print(f"  no values in this layer, so not offered as weights: {names}")
    print(f"  presets: {', '.join(p['label'] for p in payload['metadata']['presets'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
