"""Create a one-time, geometry-only conservation-land cache."""

from __future__ import annotations

import argparse
from pathlib import Path

import geopandas as gpd
import pyogrio
from pyproj import CRS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--source-layer")
    parser.add_argument("--target-crs", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    info = pyogrio.read_info(args.source, layer=args.source_layer)
    if not info["crs"]:
        parser.error("The source layer must declare a coordinate reference system.")

    target_crs = CRS.from_user_input(args.target_crs)
    if not target_crs.is_projected:
        parser.error("--target-crs must be a projected CRS.")
    if not target_crs.axis_info or not target_crs.axis_info[0].unit_conversion_factor:
        parser.error("--target-crs must use a linear unit convertible to metres.")

    conserved = gpd.read_file(
        args.source,
        layer=args.source_layer,
        columns=[],
    )
    if conserved.crs is None:
        parser.error("The source layer must declare a coordinate reference system.")
    conserved = conserved.loc[conserved.geometry.notna()].copy()
    conserved.geometry = conserved.geometry.make_valid()
    conserved = conserved.loc[~conserved.geometry.is_empty].to_crs(target_crs)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    conserved.to_file(
        args.output,
        layer="conservation_lands",
        driver="GPKG",
    )
    print(f"Cached {len(conserved):,} conservation features in {args.output}")


if __name__ == "__main__":
    main()
