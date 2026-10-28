"""Command-line entry point for the initial preprocessing workflow."""

from __future__ import annotations

import argparse
from pathlib import Path

from .processing import prepare_parcels


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parcels", required=True, type=Path)
    parser.add_argument("--protected", required=True, type=Path)
    parser.add_argument("--parcel-id-column", default="PARCEL_ID")
    parser.add_argument("--target-crs", required=True, help="Projected CRS for the study area, e.g. EPSG:32119.")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    result = prepare_parcels(
        args.parcels,
        args.protected,
        parcel_id_column=args.parcel_id_column,
        target_crs=args.target_crs,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.to_file(args.output, driver="GPKG")
    print(f"Wrote {len(result):,} parcels to {args.output}")
    print(f"Overlapping protected lands: {int(result['protected_overlap'].sum()):,}")
    print(f"Eligible for review: {int(result['eligible_for_review'].sum()):,}")


if __name__ == "__main__":
    main()
