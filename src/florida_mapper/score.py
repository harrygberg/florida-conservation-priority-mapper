"""Command-line entry point for parcel indicators and composite scoring.

Takes the GeoPackage written by ``python -m florida_mapper`` (parcels already repaired,
projected and flagged for conservation overlap), adds environmental indicators from the
fetched source layers, and writes a scored review layer.

Example
-------
```bash
uv run python -m florida_mapper.score \
  --parcels data/processed/tampa_parcel_review.gpkg \
  --landcover data/raw/fetched/tampa_test/statewide_landcover.gpkg \
  --hydrography data/raw/fetched/tampa_test/fhd_24k_areas.gpkg \
  --protected data/raw/fetched/tampa_test/fnai_flma.gpkg \
  --protected-layer fnai_flma \
  --output data/processed/tampa_parcel_scored.gpkg
```
"""

from __future__ import annotations

import argparse
from pathlib import Path

import geopandas as gpd
import pandas as pd

from . import indicators as ind
from .aoi import CONNECTIVITY_SEARCH_RADIUS_M
from .indicators import ELIGIBILITY_COLUMN, apply_eligibility
from .paths import project_path
from .scoring import available_specs, load_indicator_config, score_parcels

ELIGIBILITY_HELP = (
    "No parcel passed the eligibility filter. Check the use-code rules in the config, or "
    "pick an AOI with agricultural, timber or vacant land - a built-up area has none."
)

DEFAULT_CONFIG = project_path("config", "indicators.toml")


def build_indicators(
    parcels: gpd.GeoDataFrame,
    *,
    landcover: Path | None,
    landcover_layer: str | None,
    hydrography: Path | None,
    hydrography_layer: str | None,
    protected: Path | None,
    protected_layer: str | None,
    min_coverage: float,
) -> tuple[gpd.GeoDataFrame, list[str]]:
    """Add every indicator whose source layer was supplied. Returns the frame and a log."""
    notes: list[str] = []
    result = ind.add_size_indicator(parcels)
    notes.append("size: parcel_area_acres from the projected area")

    if landcover is not None:
        result = ind.add_landcover_indicators(
            result, landcover, layer=landcover_layer, min_coverage=min_coverage
        )
        usable = int(result["lc_natural_ratio"].notna().sum())
        notes.append(
            f"land cover: {usable:,} of {len(result):,} parcels met the "
            f"{min_coverage:.0%} coverage threshold"
        )
    else:
        notes.append("land cover: skipped, no --landcover supplied")

    if hydrography is not None:
        result = ind.add_hydrography_indicators(result, hydrography, layer=hydrography_layer)
        notes.append("hydrography: hydro_surface_water_ratio added")
    else:
        notes.append("hydrography: skipped, no --hydrography supplied")

    if protected is not None:
        result = ind.add_conservation_adjacency(result, protected, layer=protected_layer)
        measured = int(result["distance_to_protected_m"].notna().sum())
        if measured:
            notes.append(
                f"connectivity: distance measured for {measured:,} of {len(result):,} parcels "
                f"within {CONNECTIVITY_SEARCH_RADIUS_M / 1000:g} km"
            )
        else:
            notes.append(
                "connectivity: no mapped conservation lands within "
                f"{CONNECTIVITY_SEARCH_RADIUS_M / 1000:g} km; indicator is unmeasured"
            )
    else:
        notes.append("connectivity: skipped, no --protected supplied")

    result = ind.add_value_indicators(result)
    if "land_value_per_acre" in result.columns:
        notes.append("value: land_value_per_acre added from LND_VAL")
    else:
        notes.append("value: skipped, parcels carry no LND_VAL column")
    return result, notes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parcels", required=True, type=Path, help="Processed parcel GeoPackage.")
    parser.add_argument("--parcel-layer")
    parser.add_argument("--landcover", type=Path)
    parser.add_argument("--landcover-layer")
    parser.add_argument("--hydrography", type=Path)
    parser.add_argument("--hydrography-layer")
    parser.add_argument("--protected", type=Path)
    parser.add_argument("--protected-layer")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--preset",
        help="Named weight preset from config/presets.toml (for example: expand_and_connect).",
    )
    parser.add_argument(
        "--method",
        choices=("percentile", "minmax", "robust_minmax"),
        help="Override the standardisation method from the config file.",
    )
    parser.add_argument(
        "--min-coverage",
        type=float,
        default=ind.DEFAULT_MIN_COVERAGE,
        help="Minimum share of a parcel the land-cover layer must cover to use its indicators.",
    )
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    parcels = gpd.read_file(args.parcels, layer=args.parcel_layer)
    if parcels.crs is None or not parcels.crs.is_projected:
        raise SystemExit("The processed parcel layer must be in a projected CRS.")

    enriched, notes = build_indicators(
        parcels,
        landcover=args.landcover,
        landcover_layer=args.landcover_layer,
        hydrography=args.hydrography,
        hydrography_layer=args.hydrography_layer,
        protected=args.protected,
        protected_layer=args.protected_layer,
        min_coverage=args.min_coverage,
    )
    for note in notes:
        print(f"  {note}")

    specs, options, rules = load_indicator_config(args.config, preset=args.preset)
    enriched, counts = apply_eligibility(
        enriched,
        include=rules.get("dor_uc_include") or None,
        exclude=rules.get("dor_uc_exclude") or None,
        min_acres=float(rules.get("min_acres", 0.0)),
    )
    print(
        f"  eligibility: {counts['total']:,} -> {counts['after_protection']:,} not fully "
        f"protected -> {counts['after_use_code']:,} eligible use code -> "
        f"{counts['eligible']:,} after area floor"
    )
    if counts["eligible"] == 0:
        raise SystemExit(ELIGIBILITY_HELP)
    weighted = [spec for spec in specs if spec.weight > 0]
    if not weighted:
        raise SystemExit(f"{args.config} gives every indicator zero weight.")
    usable, unusable = available_specs(weighted, enriched)
    for spec in unusable:
        print(f"  dropped indicator {spec.name!r}: column {spec.column!r} has no values")
    if not usable:
        raise SystemExit("No configured indicator could be measured for these parcels.")

    # An indicator with no spread standardises to a flat 0.5 for every parcel: it changes no
    # ranking but still consumes its share of the weight, diluting the indicators that do
    # discriminate. That is easy to miss in the output, so say it plainly.
    eligible = enriched.get("eligible_for_review")
    pool = enriched if eligible is None else enriched.loc[eligible.fillna(False).astype(bool)]
    for spec in usable:
        values = pd.to_numeric(pool[spec.column], errors="coerce").dropna()
        if len(values) > 1 and values.nunique() == 1:
            print(
                f"  warning: {spec.name!r} has one value across all eligible parcels; "
                f"it cannot separate them and only dilutes the other weights"
            )

    method = args.method or options.get("method", "percentile")
    breaks = tuple(options.get("class_breaks", (0.2, 0.5)))
    scored = score_parcels(
        enriched, usable, method=method, class_breaks=breaks,
        eligible_column=ELIGIBILITY_COLUMN,
    )
    if args.preset:
        scored["scoring_preset"] = args.preset

    args.output.parent.mkdir(parents=True, exist_ok=True)
    scored.to_file(args.output, driver="GPKG")

    total = len(scored)
    ranked = int(scored["priority_score"].notna().sum())
    print(f"\nStandardisation: {method}")
    if args.preset:
        print(f"Weight preset: {args.preset}")
    print("Indicators: " + ", ".join(f"{s.name}(w={s.weight:g},{s.direction})" for s in usable))
    print(f"Wrote {total:,} parcels to {args.output}")
    print(f"Scored: {ranked:,}; unscored (ineligible or unmeasured): {total - ranked:,}")
    if ranked:
        for label in ("high", "medium", "low"):
            print(f"  {label}: {int((scored['priority_class'] == label).sum()):,}")
        partial = int((scored["score_weight_coverage"] < 1).sum())
        print(f"  scored on partial indicator coverage: {partial:,}")


if __name__ == "__main__":
    main()
