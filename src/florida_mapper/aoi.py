"""Study-area loading helpers shared by data fetchers."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
from shapely.geometry import box

# Fetch conservation data through the same maximum distance used by the connectivity score.
CONNECTIVITY_SEARCH_RADIUS_M = 20_000.0


def load_aoi(
    *,
    path: Path | None = None,
    layer: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> gpd.GeoDataFrame:
    """Load an AOI polygon from a file or a WGS84 bbox; never derive it from parcels."""
    if (path is None) == (bbox is None):
        raise ValueError("Provide exactly one AOI source: --aoi-file or --bbox.")

    if path is not None:
        aoi = gpd.read_file(path, layer=layer)
    else:
        west, south, east, north = bbox
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("BBox must be west, south, east, north in longitude/latitude.")
        aoi = gpd.GeoDataFrame(geometry=[box(west, south, east, north)], crs="EPSG:4326")

    if aoi.empty or aoi.crs is None:
        raise ValueError("The AOI file must contain geometry and declare a coordinate system.")
    aoi = aoi.loc[aoi.geometry.notna() & ~aoi.geometry.is_empty].copy()
    if aoi.empty:
        raise ValueError("The AOI contains no usable geometries.")
    aoi = aoi.to_crs("EPSG:4326")
    aoi.geometry = aoi.geometry.make_valid()
    return aoi
