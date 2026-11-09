"""Fetch public Florida environmental and parcel layers for one study area."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from .aoi import load_aoi
from .sources.conservation import fetch_fnai_flma
from .sources.hydrography import fetch_fhd_areas
from .sources.landcover import fetch_landcover
from .sources.parcels import fetch_parcels

FETCHERS = {
    "parcels": (fetch_parcels, "parcels.gpkg"),
    "landcover": (fetch_landcover, "statewide_landcover.gpkg"),
    "hydrography": (fetch_fhd_areas, "fhd_24k_areas.gpkg"),
}
ALL_SOURCES = ("parcels", "landcover", "hydrography", "conservation")


def _safe_region_name(value: str) -> str:
    result = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip()).strip("._")
    if not result:
        raise ValueError("The region name must include letters or numbers.")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    area = parser.add_mutually_exclusive_group(required=True)
    area.add_argument("--aoi-file", type=Path, help="AOI polygon file; independent of parcel data.")
    area.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="Small test region in longitude/latitude (EPSG:4326).",
    )
    parser.add_argument("--aoi-layer", help="Layer name when --aoi-file is a multi-layer file.")
    parser.add_argument("--region", default="study_area", help="Name used in output paths.")
    parser.add_argument(
        "--sources",
        nargs="+",
        choices=(*ALL_SOURCES, "all"),
        default=["all"],
        help="Sources to fetch. Defaults to all four.",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path("data/raw/fetched"),
        help="Root for AOI-specific extracts and source metadata.",
    )
    args = parser.parse_args()

    try:
        aoi = load_aoi(
            path=args.aoi_file,
            layer=args.aoi_layer,
            bbox=tuple(args.bbox) if args.bbox else None,
        )
        region = _safe_region_name(args.region)
    except Exception as exc:  # noqa: BLE001 - report input/data-source errors via argparse.
        parser.error(str(exc))

    output_dir = args.output_root / region
    output_dir.mkdir(parents=True, exist_ok=True)
    selected_sources = ALL_SOURCES if "all" in args.sources else args.sources
    failures: list[tuple[str, str]] = []

    for source in selected_sources:
        try:
            if source == "conservation":
                count, output = fetch_fnai_flma(
                    aoi,
                    output_dir / "fnai_flma.gpkg",
                    args.output_root / "_source_cache",
                )
            else:
                fetcher, filename = FETCHERS[source]
                count, output = fetcher(aoi, output_dir / filename)
            print(f"{source}: saved {count:,} features to {output}")
        except Exception as exc:  # noqa: BLE001 - let remaining independent sources finish.
            failures.append((source, str(exc)))
            print(f"{source} fetch failed: {exc}")

    if failures:
        parser.exit(1, "One or more sources did not complete; successful outputs were retained.\n")


if __name__ == "__main__":
    main()
