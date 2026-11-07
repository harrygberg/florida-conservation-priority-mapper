"""Command-line entry point for the parcel preprocessing workflow."""

from __future__ import annotations

import argparse
from pathlib import Path

from .processing import prepare_parcels


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parcels", required=True, type=Path)
    parser.add_argument("--parcel-layer")
    parser.add_argument("--protected", required=True, type=Path)
    parser.add_argument("--protected-layer")
    parser.add_argument("--parcel-id-column", default="PARCEL_ID")
    parser.add_argument(
        "--parcel-columns",
        help="Optional comma-separated parcel fields to retain in addition to the ID, PARCELNO, and CO_NO.",
    )
    parser.add_argument("--county-column", help="County field for filtering a statewide parcel source.")
    parser.add_argument("--county-value", help="County code or name; use with --county-column.")
    parser.add_argument(
        "--target-crs",
        required=True,
        help="Projected CRS for area calculations, e.g. EPSG:6439 for the supplied Tampa parcels.",
    )
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    extra_columns = (
        [column.strip() for column in args.parcel_columns.split(",") if column.strip()]
        if args.parcel_columns
        else []
    )
    result = prepare_parcels(
        args.parcels,
        args.protected,
        parcel_id_column=args.parcel_id_column,
        target_crs=args.target_crs,
        parcel_layer=args.parcel_layer,
        protected_layer=args.protected_layer,
        parcel_columns=extra_columns,
        county_column=args.county_column,
        county_value=args.county_value,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.to_file(args.output, driver="GPKG")
    print(f"Wrote {len(result):,} parcels to {args.output}")
    print(f"Missing parcel IDs: {int(result['parcel_id_missing'].sum()):,}")
    print(f"Rows with repeated parcel IDs: {int(result['parcel_id_duplicate'].sum()):,}")
    print(f"Overlapping conserved lands: {int(result['protected_overlap'].sum()):,}")
    print(f"Fully conserved: {int(result['fully_protected'].sum()):,}")
    print(f"Eligible for review: {int(result['eligible_for_review'].sum()):,}")


if __name__ == "__main__":
    main()
