"""One command that runs the whole workflow for a region.

Stages: preflight, fetch, prepare, score, export. Each stage runs only if the one before it produced
what it needs, so a failure stops with a message naming the stage rather than surfacing later
as a missing file.

```bash
uv run python -m florida_mapper.pipeline \
  --bbox -82.38 28.07 -82.36 28.08 \
  --region tampa_test \
  --target-crs EPSG:6439
```

Re-running is cheap to control: ``--skip-fetch`` reuses whatever is already under
``data/raw/fetched/<region>/``, which is useful while iterating on weights, since fetching is
the slow stage and scoring is the one being changed. There is no freshness check yet, so
without that flag every run re-queries the services.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pyogrio

from .aoi import load_aoi
from .fetch import ALL_SOURCES, fetch_sources
from .indicators import ELIGIBILITY_COLUMN, apply_eligibility
from .paths import project_path
from .preflight import report, run_preflight
from .processing import prepare_parcels
from .score import METHOD_COLUMN, build_indicators, flat_indicator_warnings
from .scoring import (
    load_indicator_config,
    load_weight_presets,
    score_parcels,
    scoring_specs,
)
from .sources.parcels import FIELD_SETS, PARCEL_FIELDS

DEFAULT_CONFIG = project_path("config", "indicators.toml")
# Fetch writes these filenames; prepare and score read them back.
SOURCE_FILES = {
    "parcels": ("parcels.gpkg", "parcels"),
    "landcover": ("statewide_landcover.gpkg", "statewide_landcover"),
    "hydrography": ("fhd_24k_areas.gpkg", "fhd_24k_areas"),
    "conservation": ("fnai_flma.gpkg", "fnai_flma"),
}


def _stage(number: int, total: int, title: str) -> None:
    print(f"\n[{number}/{total}] {title}", flush=True)


def _existing(raw_dir: Path, source: str) -> Path | None:
    filename, _ = SOURCE_FILES[source]
    path = raw_dir / filename
    return path if path.exists() else None


def run(args: argparse.Namespace) -> int:
    # Validate the requested model before fetching large source layers.
    specs, options, rules = load_indicator_config(args.config, preset=args.preset)
    aoi = load_aoi(
        path=args.aoi_file, layer=args.aoi_layer, bbox=tuple(args.bbox) if args.bbox else None
    )
    raw_dir = args.output_root / args.region
    processed_dir = args.processed_root
    total = (4 if not args.skip_preflight else 3) + (0 if args.skip_export else 1)
    step = 0

    # ---------------------------------------------------------------- preflight
    if not args.skip_preflight:
        step += 1
        _stage(step, total, "Preflight")
        results = run_preflight(
            aoi,
            sources=ALL_SOURCES,
            parcel_fields=FIELD_SETS[args.parcel_fields],
            output_root=args.output_root,
        )
        if not report(results):
            print("\nPreflight failed. Nothing was fetched.", file=sys.stderr)
            return 1

    # ---------------------------------------------------------------- fetch
    step += 1
    _stage(step, total, "Fetch sources")
    if args.skip_fetch:
        print("  --skip-fetch: reusing existing extracts")
        failures: list[tuple[str, str]] = []
    else:
        _, failures = fetch_sources(
            aoi,
            region=args.region,
            sources=ALL_SOURCES,
            parcel_fields=FIELD_SETS[args.parcel_fields],
            output_root=args.output_root,
        )
        for source, message in failures:
            print(f"  {source} failed: {message}")

    parcels_path = _existing(raw_dir, "parcels")
    protected_path = _existing(raw_dir, "conservation")
    if parcels_path is None:
        print(f"\nNo parcels extract at {raw_dir}; cannot continue.", file=sys.stderr)
        return 1
    if protected_path is None:
        print(
            f"\nNo conservation extract at {raw_dir}. The prepare stage needs it to flag "
            "protected parcels. Fetch conservation data successfully, or rerun fetch for this AOI.",
            file=sys.stderr,
        )
        return 1

    # ---------------------------------------------------------------- prepare
    step += 1
    _stage(step, total, "Prepare parcels")
    # prepare_parcels reads a small attribute allowlist by default, so the extra attributes the
    # fetch retrieved have to be named here or they are dropped on read. Anything the fetch did
    # not request is filtered out below rather than raising.
    available = set(pyogrio.read_info(parcels_path, layer=SOURCE_FILES["parcels"][1])["fields"])
    carry = [
        column
        for column in (*FIELD_SETS[args.parcel_fields], *args.parcel_columns)
        if column in available and column not in PARCEL_FIELDS
    ]
    if carry:
        print(f"  carrying parcel attributes: {', '.join(carry)}")

    prepared = prepare_parcels(
        parcels_path,
        protected_path,
        parcel_id_column=args.parcel_id_column,
        target_crs=args.target_crs,
        parcel_layer=SOURCE_FILES["parcels"][1],
        protected_layer=SOURCE_FILES["conservation"][1],
        parcel_columns=carry,
    )
    processed_dir.mkdir(parents=True, exist_ok=True)
    review_path = processed_dir / f"{args.region}_parcel_review.gpkg"
    prepared.to_file(review_path, driver="GPKG")
    print(f"  {len(prepared):,} parcels -> {review_path}")
    print(f"  overlapping conserved land: {int(prepared['protected_overlap'].sum()):,}")
    print(f"  eligible for review: {int(prepared['eligible_for_review'].sum()):,}")

    # ---------------------------------------------------------------- score
    step += 1
    _stage(step, total, "Indicators and score")
    landcover = _existing(raw_dir, "landcover")
    hydrography = _existing(raw_dir, "hydrography")
    enriched, notes = build_indicators(
        prepared,
        landcover=landcover,
        landcover_layer=SOURCE_FILES["landcover"][1] if landcover else None,
        hydrography=hydrography,
        hydrography_layer=SOURCE_FILES["hydrography"][1] if hydrography else None,
        protected=protected_path,
        protected_layer=SOURCE_FILES["conservation"][1],
        min_coverage=args.min_coverage,
    )
    for note in notes:
        print(f"  {note}")

    enriched, counts = apply_eligibility(
        enriched,
        include=rules.get("dor_uc_include") or None,
        exclude=rules.get("dor_uc_exclude") or None,
        min_acres=float(rules.get("min_acres", 0.0)),
        min_natural_habitat_ratio=float(rules.get("min_natural_habitat_ratio", 0.0)),
    )
    print(
        f"  eligibility: {counts['total']:,} parcels -> "
        f"{counts['after_protection']:,} not fully protected -> "
        f"{counts['after_use_code']:,} eligible use code -> "
        f"{counts['after_area_floor']:,} after acreage floor -> "
        f"{counts['eligible']:,} after habitat floor"
    )
    if counts["eligible"] == 0:
        print(
            "\nNo parcel passed the eligibility filter. This AOI has no agricultural, timber "
            "or vacant land under the configured use codes - a built-up area will produce this. "
            "Widen the AOI, or relax dor_uc_include in the config.",
            file=sys.stderr,
        )
        return 1
    # Every measurable indicator is standardised, whatever its weight in this run. The
    # standardised values do not depend on weights, so carrying all of them lets the viewer
    # switch presets live; an indicator at weight 0 leaves the score unchanged.
    try:
        usable, unusable = scoring_specs(specs, enriched)
    except ValueError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1
    for spec in unusable:
        print(f"  not measured: {spec.name!r} (column {spec.column!r} has no values)")
    for warning in flat_indicator_warnings(usable, enriched):
        print(f"  {warning}")

    method = args.method or options.get("method", "percentile")
    breaks = tuple(options.get("class_breaks", (0.2, 0.5)))
    scored = score_parcels(
        enriched, usable, method=method, class_breaks=breaks,
        eligible_column=ELIGIBILITY_COLUMN,
    )
    scored[METHOD_COLUMN] = method
    if args.preset:
        scored["scoring_preset"] = args.preset
    scored_path = processed_dir / f"{args.region}_parcel_scored.gpkg"
    scored.to_file(scored_path, driver="GPKG")

    ranked = int(scored["priority_score"].notna().sum())
    print(f"  standardisation: {method}")
    if args.preset:
        print(f"  weight preset: {args.preset}")
    print("  indicators: " + ", ".join(f"{s.name}(w={s.weight:g})" for s in usable))
    unweighted = [s.name for s in usable if s.weight == 0]
    if unweighted:
        print(f"  standardised for the viewer only (weight 0): {', '.join(unweighted)}")
    print(f"  {ranked:,} scored of {len(scored):,} -> {scored_path}")
    for label in ("high", "medium", "low"):
        print(f"    {label}: {int((scored['priority_class'] == label).sum()):,}")

    # Stage 5: hand the scored layer to the viewer, so the browser can re-weight it.
    if not args.skip_export:
        step += 1
        _stage(step, total, "Export for the viewer")
        from .export_viewer import (
            DEFAULT_OUTPUT_DIR,
            build_payload,
            load_indicator_metadata,
            write_viewer_files,
        )

        indicators, breaks = load_indicator_metadata(args.config, preset=args.preset)
        payload = build_payload(
            scored,
            indicators=indicators,
            class_breaks=breaks,
            region=args.region,
            method=method,
            presets=load_weight_presets(args.config),
            eligibility_rules=rules,
        )
        # The standalone page carries its own copy of the data, so it is rebuilt here too;
        # otherwise a re-run would leave it showing the previous scores.
        export_path, standalone = write_viewer_files(
            payload, args.viewer_data or (DEFAULT_OUTPUT_DIR / f"{args.region}.geojson")
        )
        print(f"  {payload['metadata']['parcels']:,} parcels -> {export_path}")
        print(f"  ({export_path.stat().st_size / 1_048_576:.1f} MB)")
        print(f"  standalone page -> {standalone}")

    print("\nDone.")
    print(f"  scored layer: {scored_path}")
    if not args.skip_export:
        print("  viewer: uv run python -m florida_mapper.server")
        print(f"          opens http://127.0.0.1:8000/?region={args.region}")
        print(f"          or open {standalone} directly, with no server")
    if failures:
        print(f"Note: {len(failures)} source(s) failed to fetch; results use what succeeded.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    area = parser.add_mutually_exclusive_group(required=True)
    area.add_argument("--aoi-file", type=Path)
    area.add_argument("--bbox", nargs=4, type=float, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    parser.add_argument("--aoi-layer")
    parser.add_argument("--region", required=True, help="Name used in output paths.")
    parser.add_argument(
        "--target-crs",
        required=True,
        help="Projected CRS for area calculations, e.g. EPSG:6439. Must be projected.",
    )
    parser.add_argument("--parcel-id-column", default="PARCEL_ID")
    parser.add_argument("--parcel-columns", nargs="*", default=[])
    parser.add_argument("--parcel-fields", choices=tuple(FIELD_SETS), default="scoring")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--preset",
        help="Named weight preset from config/presets.toml (for example: low_assessed_value_connectivity).",
    )
    parser.add_argument("--method", choices=("percentile", "minmax", "robust_minmax"))
    parser.add_argument("--min-coverage", type=float, default=0.5)
    parser.add_argument(
        "--output-root", type=Path, default=project_path("data", "raw", "fetched")
    )
    parser.add_argument(
        "--processed-root", type=Path, default=project_path("data", "processed")
    )
    parser.add_argument("--skip-preflight", action="store_true")
    parser.add_argument(
        "--skip-fetch", action="store_true", help="Reuse existing extracts for this region."
    )
    parser.add_argument(
        "--skip-export", action="store_true", help="Do not write the viewer's GeoJSON."
    )
    parser.add_argument(
        "--viewer-data",
        type=Path,
        default=None,
        help=(
            "Where to write the viewer's GeoJSON; defaults to viewer/data/<region>.geojson. "
            "The standalone <region>.html is written beside the viewer's index.html."
        ),
    )
    args = parser.parse_args()

    try:
        raise SystemExit(run(args))
    except SystemExit:
        raise
    except Exception as exc:
        print(f"\nPipeline failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
