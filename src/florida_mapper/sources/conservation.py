"""FNAI Florida Conservation Lands (FLMA) download adapter."""

from __future__ import annotations

import json
import os
import re
import tempfile
import zipfile
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import geopandas as gpd
import pyogrio
import requests
from shapely.geometry import MultiPolygon, Polygon

FNAI_DATA_PAGE = "https://www.fnai.org/publications/gis-data"
FLMA_LINK = re.compile(r"/shapefiles/flma_(\d{6})\.zip$", re.IGNORECASE)


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)


def _latest_flma_url() -> str:
    response = requests.get(FNAI_DATA_PAGE, timeout=(15, 60))
    response.raise_for_status()
    links = _Links()
    links.feed(response.text)
    matches = []
    for href in links.hrefs:
        match = FLMA_LINK.search(href)
        if match:
            matches.append((match.group(1), urljoin(FNAI_DATA_PAGE, href)))
    if not matches:
        raise RuntimeError("Could not find the current FLMA ZIP link on FNAI's GIS data page.")
    return max(matches)[1]


def _safe_extract(archive_path: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive_path) as archive:
        bad_member = archive.testzip()
        if bad_member:
            raise RuntimeError(f"FNAI ZIP failed its CRC check at {bad_member}.")
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(root):
                raise RuntimeError("FNAI ZIP contains an unsafe path; refusing extraction.")
        archive.extractall(destination)


def _find_layer(extracted: Path) -> tuple[Path, str | None]:
    geodatabases = sorted(extracted.rglob("*.gdb"))
    if geodatabases:
        geodatabase = geodatabases[0]
        layers = pyogrio.list_layers(geodatabase)
        names = [str(row[0]) for row in layers]
        match = next((name for name in names if name.casefold() == "flma"), None)
        return geodatabase, match or (names[0] if names else None)

    shapefiles = sorted(extracted.rglob("*.shp"))
    if shapefiles:
        shape = next((path for path in shapefiles if path.stem.casefold() == "flma"), shapefiles[0])
        return shape, None
    raise RuntimeError("The FNAI ZIP did not contain an FLMA geodatabase or shapefile.")


def fetch_fnai_flma(
    aoi: gpd.GeoDataFrame,
    output_path: Path,
    archive_dir: Path,
) -> tuple[int, Path]:
    """Download the current FLMA archive, then save full features intersecting an AOI."""
    if aoi.empty or aoi.crs is None:
        raise ValueError("The AOI must contain geometry and declare its CRS.")
    archive_url = _latest_flma_url()
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / Path(urlparse(archive_url).path).name
    if not archive_path.exists():
        with requests.get(archive_url, stream=True, timeout=(15, 180)) as response:
            response.raise_for_status()
            temporary_archive = archive_path.with_suffix(archive_path.suffix + ".tmp")
            with temporary_archive.open("wb") as stream:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        stream.write(chunk)
            os.replace(temporary_archive, archive_path)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fnai_flma_") as scratch:
        extracted = Path(scratch)
        _safe_extract(archive_path, extracted)
        source_path, layer = _find_layer(extracted)
        info = pyogrio.read_info(source_path, layer=layer)
        if not info.get("crs"):
            raise ValueError("The downloaded FLMA layer has no coordinate reference system.")
        source_crs = info["crs"]
        aoi_source = aoi.to_crs(source_crs)
        source_subset = gpd.read_file(
            source_path,
            layer=layer,
            bbox=tuple(aoi_source.total_bounds),
        )
        # An empty subset is a valid result. Retain its source schema and CRS so downstream
        # code can distinguish no mapped lands here from a failed or unreadable source.
        aoi_source_union = aoi_source.geometry.make_valid().union_all()
        valid_geometry = source_subset.geometry.make_valid()
        source_subset = source_subset.loc[valid_geometry.intersects(aoi_source_union)].copy()
        # Keep the empty frame; the output GeoPackage records a successful zero-feature fetch.
        output = source_subset.to_crs("EPSG:4326")
        output.geometry = output.geometry.map(
            lambda geometry: MultiPolygon([geometry])
            if isinstance(geometry, Polygon)
            else geometry
        )

        temporary_output = output_path.with_name(f".{output_path.stem}.tmp.gpkg")
        if temporary_output.exists():
            temporary_output.unlink()
        output.to_file(
            temporary_output,
            layer="fnai_flma",
            driver="GPKG",
            index=False,
            geometry_type="MultiPolygon",
        )
        os.replace(temporary_output, output_path)

    metadata = {
        "source_name": "Florida Conservation Lands / Florida Managed Areas (FNAI)",
        "source_page": FNAI_DATA_PAGE,
        "archive_url": archive_url,
        "archive_file": archive_path.name,
        "retrieved_utc": datetime.now(UTC).isoformat(),
        "feature_count": len(output),
        "source_crs": str(source_crs),
        "output_crs": "EPSG:4326",
        "selection": (
            "Complete FLMA features intersecting the supplied AOI geometry; "
            "geometries are not cut at its boundary."
        ),
        "citation": f"Florida Natural Areas Inventory. Florida Conservation Lands, {Path(archive_url).stem.removeprefix('flma_')}.",
        "terms_note": "Use and cite FNAI data under the publisher's current terms.",
    }
    metadata_path = output_path.with_suffix(".metadata.json")
    temporary_metadata = metadata_path.with_suffix(".metadata.json.tmp")
    temporary_metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary_metadata, metadata_path)
    return len(output), output_path
