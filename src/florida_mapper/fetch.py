"""Fetch public Florida environmental and parcel layers for one study area."""

from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from pathlib import Path

import geopandas as gpd

from .aoi import CONNECTIVITY_SEARCH_RADIUS_M, load_aoi
from .paths import project_path
from .sources.conservation import fetch_fnai_flma
from .sources.hydrography import fetch_fhd_areas
from .sources.landcover import fetch_landcover
from .sources.parcels import FIELD_SETS, PARCEL_FIELDS, fetch_parcels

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


def fetch_sources(
    aoi: gpd.GeoDataFrame,
    *,
    region: str,
    sources: Sequence[str],
    parcel_fields: Sequence[str] = PARCEL_FIELDS,
    output_root: Path | None = None,
) -> tuple[dict[str, Path], list[tuple[str, str]]]:
    """Fetch each requested source into ``output_root/region``.

    Sources are independent: one failing does not stop the others, and successful outputs are
    kept. Returns the files written keyed by source name, and a list of (source, message) for
    those that did not complete, so a caller can decide whether to continue.
    """
    if output_root is None:
        output_root = project_path("data", "raw", "fetched")
    output_dir = output_root / region
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[str, Path] = {}
    failures: list[tuple[str, str]] = []

    for source in sources:
        try:
            if source == "conservation":
                # Expand only the conservation search area; parcel selection and other
                # source queries continue to use the exact user AOI.
                conservation_aoi = aoi.to_crs("EPSG:5070").copy()
                conservation_aoi.geometry = conservation_aoi.geometry.buffer(
                    CONNECTIVITY_SEARCH_RADIUS_M
                )
                conservation_aoi = conservation_aoi.to_crs(aoi.crs)
                count, output = fetch_fnai_flma(
                    conservation_aoi,
                    output_dir / "fnai_flma.gpkg",
                    output_root / "_source_cache",
                )
            elif source == "parcels":
                count, output = fetch_parcels(aoi, output_dir / "parcels.gpkg", parcel_fields)
            else:
                fetcher, filename = FETCHERS[source]
                count, output = fetcher(aoi, output_dir / filename)
            outputs[source] = output
            if source == "conservation" and count == 0:
                radius_km = CONNECTIVITY_SEARCH_RADIUS_M / 1000
                print(
                    f"conservation: no mapped lands within the {radius_km:g} km buffered AOI; "
                    f"wrote an empty layer -> {output}"
                )
            else:
                print(f"{source}: {count:,} features -> {output}")
        except Exception as exc:  # noqa: BLE001 - let remaining independent sources finish.
            failures.append((source, str(exc)))
    return outputs, failures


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
        "--parcel-fields",
        choices=tuple(FIELD_SETS),
        default="identifiers",
        help=(
            "Parcel attributes to request. 'identifiers' (default) fetches IDs and geometry; "
            "'scoring' adds the use-code and valuation fields the scoring step reads."
        ),
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=project_path("data", "raw", "fetched"),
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

    outputs, failures = fetch_sources(
        aoi,
        region=region,
        sources=ALL_SOURCES if "all" in args.sources else args.sources,
        parcel_fields=FIELD_SETS[args.parcel_fields],
        output_root=args.output_root,
    )
    for source, path in outputs.items():
        print(f"{source}: saved to {path}")
    for source, message in failures:
        print(f"{source} fetch failed: {message}")
    if failures:
        parser.exit(1, "One or more sources did not complete; successful outputs were retained.\n")


if __name__ == "__main__":
    main()
