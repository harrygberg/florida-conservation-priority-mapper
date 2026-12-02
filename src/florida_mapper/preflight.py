"""Cheap checks run before a fetch, so a bad run fails in seconds rather than minutes.

Every check here costs one small HTTP request or a local filesystem call. The expensive part
of a fetch is paging thousands of features; by then a missing service, a renamed field or an
AOI with no parcels has already wasted the run. (An AOI with no conservation land within its
20 km search area is not a failure: it is analysed without a connectivity measurement.) Each
check reports which source failed and what to do about it, rather than surfacing as a
traceback part-way through.

Three statuses:

``fail``
    The run cannot succeed. A service is unreachable, a requested field does not exist, or a
    source has no features in this AOI, which makes that source's GeoPackage absent and the
    processing step impossible.
``warn``
    The run can proceed but something is worth knowing: a large page count, low disk space.
``pass``
    Checked and fine.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import requests

from .aoi import load_aoi
from .sources.arcgis import _request_json
from .sources.conservation import FNAI_DATA_PAGE, _latest_flma_url
from .sources.hydrography import FHD_24K_AREA_URL
from .sources.landcover import LANDCOVER_LAYER_URL
from .sources.parcels import FIELD_SETS, PARCEL_LAYER_URL

REQUEST_TIMEOUT = 30
# Network stacks wrap failures several layers deep; the innermost line is the useful one.
MAX_ERROR_CHARS = 140
# The FNAI statewide archive is tens of megabytes and expands when extracted.
FNAI_REQUIRED_MB = 500
# requests renders a failure as nested constructors, e.g.
#   HTTPSConnectionPool(host='h', port=443): Max retries exceeded with url: /x (Caused by
#   ProxyError('Unable to connect to proxy', OSError('Tunnel connection failed: 403 ...')))
# Each constructor's first argument is its message; the last one is the innermost cause.
_CONSTRUCTOR_MESSAGE = re.compile(
    r"""[A-Za-z_][\w.]*\(\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""
)
# urllib3 prefixes that message with the connection it failed on; the hostname it names is
# repeated in the message itself ("Failed to resolve 'h'"), so the prefix is noise.
_CONNECTION_PREFIX = re.compile(r"^(?:<[^>]*>|[\w.]+\([^)]*\)):\s*")
# Above this many pages a fetch is slow enough that the user should know before starting.
PAGE_WARN_THRESHOLD = 50

ARCGIS_SOURCES: dict[str, str] = {
    "parcels": PARCEL_LAYER_URL,
    "landcover": LANDCOVER_LAYER_URL,
    "hydrography": FHD_24K_AREA_URL,
}


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str  # "pass" | "warn" | "fail"
    detail: str

    @property
    def failed(self) -> bool:
        return self.status == "fail"


def _brief(error: Exception | str) -> str:
    """Condense a nested network exception to one readable line.

    ``requests`` wraps the real cause several layers deep, so the full text is a chain of
    constructors. The innermost quoted message is almost always the useful part
    ("Tunnel connection failed: 403 ...", "Name or service not known").
    """
    if isinstance(error, requests.HTTPError) and error.response is not None:
        response = error.response
        text = f"HTTP {response.status_code}"
        try:
            payload = response.json()
        except requests.exceptions.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and "error" in payload:
            service_error = payload["error"]
            text += f": {service_error.get('message', 'ArcGIS request failed')}"
            details = service_error.get("details")
            if details:
                text += f" ({'; '.join(details)})"
        else:
            text += f": {response.reason or 'request failed'}"
    else:
        text = " ".join(str(error).split())
        # Do not select quoted text blindly: requests quotes hostnames, hiding the cause.
        if "Caused by" in text:
            text = _innermost_cause(text)
        elif "ArcGIS request failed after retries:" in text:
            text = text.split("ArcGIS request failed after retries:", 1)[-1].strip()
    return text if len(text) <= MAX_ERROR_CHARS else text[: MAX_ERROR_CHARS - 1] + "\u2026"


def _innermost_cause(text: str) -> str:
    """The innermost message after requests' ``Caused by``, without its connection prefix."""
    cause = re.split(r"Caused by:?", text)[-1]
    messages = [single or double for single, double in _CONSTRUCTOR_MESSAGE.findall(cause)]
    if messages:
        return _CONNECTION_PREFIX.sub("", messages[-1]).strip()
    return cause.strip(" :)")


def _get_json(url: str, params: dict[str, object]) -> dict:
    response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and "error" in payload:
        message = payload["error"].get("message", "unknown service error")
        raise RuntimeError(f"service returned an error: {message}")
    return payload


def check_arcgis_source(
    name: str,
    layer_url: str,
    *,
    bounds: tuple[float, float, float, float] | None = None,
    fields: Sequence[str] | None = None,
) -> list[CheckResult]:
    """Check one ArcGIS layer: reachable, queryable, has the fields, has features here."""
    results: list[CheckResult] = []
    try:
        info = _get_json(layer_url, {"f": "json"})
    except Exception as exc:  # noqa: BLE001 - any failure here means the source is unusable.
        return [
            CheckResult(
                f"{name}: service",
                "fail",
                f"{_brief(exc)}. Check the URL in src/florida_mapper/sources/ - "
                f"ArcGIS endpoints get moved and retired.",
            )
        ]

    capabilities = info.get("capabilities", "")
    if "query" not in capabilities.lower():
        results.append(
            CheckResult(
                f"{name}: service",
                "fail",
                f"layer does not advertise Query (capabilities: {capabilities or 'none'})",
            )
        )
        return results
    results.append(
        CheckResult(
            f"{name}: service",
            "pass",
            f"{info.get('name', 'layer')} reachable, Query supported, "
            f"maxRecordCount={info.get('maxRecordCount', 'unknown')}",
        )
    )

    if fields:
        published = {field["name"] for field in info.get("fields", [])}
        missing = [field for field in fields if field not in published]
        if missing:
            results.append(
                CheckResult(
                    f"{name}: fields",
                    "fail",
                    f"requested fields not published by the service: {missing}",
                )
            )
        else:
            results.append(
                CheckResult(f"{name}: fields", "pass", f"all {len(fields)} requested fields exist")
            )

    if bounds is not None:
        try:
            # Retry temporary ArcGIS/network errors and send envelope JSON as POST form data,
            # matching the feature fetcher's query path.
            payload = _request_json(
                f"{layer_url.rstrip('/')}/query",
                {
                    "where": "1=1",
                    "geometry": (
                        f'{{"xmin":{bounds[0]},"ymin":{bounds[1]},'
                        f'"xmax":{bounds[2]},"ymax":{bounds[3]}}}'
                    ),
                    "geometryType": "esriGeometryEnvelope",
                    "inSR": 4326,
                    "spatialRel": "esriSpatialRelIntersects",
                    "returnCountOnly": "true",
                    "f": "json",
                },
                method="POST",
            )
        except Exception as exc:  # noqa: BLE001 - treat a failed count as a failed source.
            results.append(CheckResult(f"{name}: AOI", "fail", f"count query failed: {_brief(exc)}"))
            return results

        count = int(payload.get("count", 0))
        if count == 0:
            results.append(
                CheckResult(
                    f"{name}: AOI",
                    "fail",
                    "no features intersect this AOI. The fetch will report a failure and write "
                    "no GeoPackage for this source; widen the AOI or drop the source.",
                )
            )
        else:
            per_page = int(info.get("maxRecordCount", 2000)) or 2000
            pages = -(-count // per_page)
            status = "warn" if pages > PAGE_WARN_THRESHOLD else "pass"
            detail = f"{count:,} features, about {pages:,} request(s) at {per_page:,} per page"
            if status == "warn":
                detail += " - this will take a while"
            results.append(CheckResult(f"{name}: AOI", status, detail))
    return results


def check_fnai() -> list[CheckResult]:
    """Check that FNAI still publishes a resolvable FLMA archive.

    This calls the fetcher's own ``_latest_flma_url`` rather than re-deriving the link. An
    earlier version re-ran ``FLMA_LINK`` over the raw page text and reported a false failure,
    because that pattern is anchored with ``$`` to match one href value, not a position inside
    a page. A preflight that approximates the code path can disagree with it, which is worse
    than no preflight: it sends you to debug a source that was never broken.
    """
    try:
        url = _latest_flma_url()
    except Exception as exc:  # noqa: BLE001 - the conservation source depends on this page.
        return [
            CheckResult(
                "conservation: page",
                "fail",
                f"could not resolve the FLMA archive from {FNAI_DATA_PAGE}: {_brief(exc)}",
            )
        ]

    results = [CheckResult("conservation: page", "pass", f"resolved {url}")]
    try:
        head = requests.head(url, timeout=REQUEST_TIMEOUT, allow_redirects=True)
        head.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - a resolvable link that will not download.
        results.append(
            CheckResult("conservation: archive", "fail", f"archive not downloadable: {_brief(exc)}")
        )
        return results

    size = head.headers.get("Content-Length")
    detail = "archive reachable"
    if size and size.isdigit():
        detail += f", {int(size) / 1_048_576:,.0f} MB"
    results.append(CheckResult("conservation: archive", "pass", detail))
    return results


def check_output_dir(path: Path, *, required_mb: int = FNAI_REQUIRED_MB) -> list[CheckResult]:
    """Check the output root is writable and has room for the statewide archive."""
    results: list[CheckResult] = []
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".preflight_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        results.append(CheckResult("output: writable", "pass", str(path)))
    except Exception as exc:  # noqa: BLE001 - nothing can be written without this.
        return [CheckResult("output: writable", "fail", f"cannot write to {path}: {_brief(exc)}")]

    free_mb = shutil.disk_usage(path).free / 1_048_576
    status = "pass" if free_mb >= required_mb else "warn"
    results.append(
        CheckResult(
            "output: disk space",
            status,
            f"{free_mb:,.0f} MB free; the FNAI archive and its extract need roughly "
            f"{required_mb} MB",
        )
    )
    return results


def run_preflight(
    aoi: gpd.GeoDataFrame,
    *,
    sources: Sequence[str],
    parcel_fields: Sequence[str] | None = None,
    output_root: Path = Path("data/raw/fetched"),
) -> list[CheckResult]:
    """Run every applicable check and return the results in report order."""
    bounds = tuple(aoi.to_crs("EPSG:4326").total_bounds)
    results: list[CheckResult] = []
    for name in sources:
        if name in ARCGIS_SOURCES:
            fields = parcel_fields if name == "parcels" else None
            results.extend(
                check_arcgis_source(name, ARCGIS_SOURCES[name], bounds=bounds, fields=fields)
            )
        elif name == "conservation":
            results.extend(check_fnai())
    results.extend(check_output_dir(output_root))
    return results


def report(results: Sequence[CheckResult], *, stream=sys.stdout) -> bool:
    """Print the results. Returns True when nothing failed."""
    marks = {"pass": "ok  ", "warn": "WARN", "fail": "FAIL"}
    for result in results:
        print(f"  [{marks[result.status]}] {result.name}: {result.detail}", file=stream)
    failures = [result for result in results if result.failed]
    warnings = [result for result in results if result.status == "warn"]
    print(
        f"\n  {len(results) - len(failures) - len(warnings)} passed, "
        f"{len(warnings)} warning(s), {len(failures)} failure(s)",
        file=stream,
    )
    return not failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    area = parser.add_mutually_exclusive_group(required=True)
    area.add_argument("--aoi-file", type=Path)
    area.add_argument("--bbox", nargs=4, type=float, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    parser.add_argument("--aoi-layer")
    parser.add_argument(
        "--sources",
        nargs="+",
        default=["all"],
        choices=("parcels", "landcover", "hydrography", "conservation", "all"),
    )
    parser.add_argument("--parcel-fields", choices=tuple(FIELD_SETS), default="identifiers")
    parser.add_argument("--output-root", type=Path, default=Path("data/raw/fetched"))
    args = parser.parse_args()

    try:
        aoi = load_aoi(
            path=args.aoi_file,
            layer=args.aoi_layer,
            bbox=tuple(args.bbox) if args.bbox else None,
        )
    except Exception as exc:  # noqa: BLE001 - report AOI problems through argparse.
        parser.error(str(exc))

    selected = (
        ("parcels", "landcover", "hydrography", "conservation")
        if "all" in args.sources
        else tuple(args.sources)
    )
    print(f"Preflight for {len(selected)} source(s):")
    results = run_preflight(
        aoi,
        sources=selected,
        parcel_fields=FIELD_SETS[args.parcel_fields],
        output_root=args.output_root,
    )
    if not report(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
