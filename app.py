"""Local Streamlit explorer for processed parcel GeoPackages."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import folium
import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import streamlit as st
from streamlit_folium import st_folium

PROJECT_ROOT = Path(__file__).resolve().parent

PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
FETCHED_DIR = PROJECT_ROOT / "data" / "raw" / "fetched"

SCORE_COLUMN = "priority_score"
CLASS_COLUMN = "priority_class"
CLASS_ORDER = ("high", "medium", "low")
CLASS_FILL = {"high": "#1b6f4a", "medium": "#c2761b", "low": "#8a97a8"}
NOT_SCORED_FILL = "#d5d9df"

IDENTITY_COLUMNS = ["analysis_row_id", "PARCEL_ID", "PARCELNO"]
DISPLAY_LABELS = {
    "analysis_row_id": "Row",
    "PARCEL_ID": "Parcel ID",
    "PARCELNO": "Parcel no.",
    "priority_score": "Score",
    "priority_class": "Class",
    "parcel_area_acres": "Acres",
    "indicators_scored": "Indicators used",
    "score_weight_coverage": "Weight coverage",
    "eligible_for_scoring": "Eligible to score",
    "protected_overlap": "Overlaps conserved land",
    "protected_overlap_ratio": "Overlap ratio",
    "parcel_area_sq_m": "Area (m2)",
    "protected_overlap_area_sq_m": "Overlap area (m2)",
    "parcel_id_missing": "ID missing",
    "parcel_id_duplicate": "ID repeated",
    "fully_protected": "Fully conserved",
    "eligible_for_review": "Eligible for review",
}


def display_label(column: str) -> str:
    """Give a column a label a reader can parse, not the storage name."""
    if column in DISPLAY_LABELS:
        return DISPLAY_LABELS[column]
    if column.startswith("contrib_"):
        return f"{indicator_label(column)} contribution"
    if column.startswith("std_"):
        return f"{indicator_label(column)} (standardised)"
    return column.replace("_", " ").capitalize()
REVIEW_COLUMNS = [
    "protected_overlap",
    "protected_overlap_ratio",
    "parcel_area_sq_m",
    "protected_overlap_area_sq_m",
    "parcel_id_missing",
    "parcel_id_duplicate",
    "fully_protected",
    "eligible_for_review",
]
SCORE_SUMMARY_COLUMNS = [
    SCORE_COLUMN,
    CLASS_COLUMN,
    "parcel_area_acres",
    "indicators_scored",
    "score_weight_coverage",
    "eligible_for_scoring",
]


def has_scores(data: pd.DataFrame) -> bool:
    """Report whether this layer carries the scoring model's output."""
    return SCORE_COLUMN in data.columns


def contribution_columns(data: pd.DataFrame) -> list[str]:
    """List the per-indicator weighted contributions present in this layer."""
    return sorted(column for column in data.columns if column.startswith("contrib_"))


def indicator_label(column: str) -> str:
    """Turn a contrib_/std_ column name into a readable label."""
    stem = column.split("_", 1)[1] if "_" in column else column
    return stem.replace("_", " ").capitalize()


def table_columns_for(data: pd.DataFrame) -> list[str]:
    """Order the record table so the score and its drivers read first."""
    columns = list(IDENTITY_COLUMNS)
    if has_scores(data):
        columns += SCORE_SUMMARY_COLUMNS[:3]
        columns += contribution_columns(data)
        columns += SCORE_SUMMARY_COLUMNS[3:]
    columns += REVIEW_COLUMNS
    return [column for column in columns if column in data.columns]


def map_columns_for(data: pd.DataFrame) -> list[str]:
    """Keep the GeoJSON payload small: identity, score and overlap flags only."""
    columns = list(IDENTITY_COLUMNS)
    if has_scores(data):
        columns += [SCORE_COLUMN, CLASS_COLUMN, "parcel_area_acres"]
        columns += contribution_columns(data)
    columns += [
        "protected_overlap",
        "protected_overlap_ratio",
        "parcel_area_sq_m",
        "protected_overlap_area_sq_m",
        "parcel_id_missing",
        "parcel_id_duplicate",
        "fully_protected",
    ]
    return [column for column in columns if column in data.columns]


@st.cache_data(show_spinner=False)
def load_scoring_config(modified_ns: float) -> dict | None:
    """Read the weights the pipeline used, so the page can state the model."""
    del modified_ns  # Part of the cache key.
    path = PROJECT_ROOT / "config" / "indicators.toml"
    if not path.is_file():
        return None
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return {
        "scoring": raw.get("scoring", {}),
        "indicators": raw.get("indicator", []),
    }


def region_name(data_path: Path) -> str:
    """Turn a processed filename back into a readable area-of-interest name."""
    stem = data_path.stem
    for suffix in ("_parcel_scored", "_parcel_review"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return stem.replace("_", " ").title()


STD_PREFIX = "std_"
DEFAULT_CLASS_BREAKS = (0.2, 0.5)

# Key-free tile sources. CartoDB now requires an API key, so it is not offered.
ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/{name}/MapServer/tile/{{z}}/{{y}}/{{x}}"
ESRI_ATTR = "Tiles &copy; Esri"
TILE_SOURCES = {
    "OpenStreetMap": ("OpenStreetMap", None),
    "Esri light grey": (ESRI.format(name="World_Light_Gray_Base"), ESRI_ATTR),
    "Esri dark grey": (ESRI.format(name="World_Dark_Gray_Base"), ESRI_ATTR),
}

THEMES = {
    "Dark": {
        "tiles": "Esri dark grey",
        "fill": {"high": "#7fbf9b", "medium": "#d8a14a", "low": "#63777e"},
        "not_scored": "#5b6a62",
        "outline": "#0c110f",
        "selected": "#e4e9e2",
    },
    "Light": {
        "tiles": "OpenStreetMap",
        "fill": {"high": "#1f6b4e", "medium": "#a96a14", "low": "#55676d"},
        "not_scored": "#aeb5a9",
        "outline": "#f4f5ef",
        "selected": "#161d19",
    },
}
# The folium style callbacks take one argument, so the active palette is module state
# that the page body sets before a map is built.
ACTIVE = {
    "fill": dict(CLASS_FILL),
    "not_scored": NOT_SCORED_FILL,
    "outline": "#0d1210",
    "selected": "#e4e9e2",
}


def standardised_columns(data: pd.DataFrame) -> list[str]:
    """List the stored standardised indicator values, which weights are applied to."""
    return sorted(c for c in data.columns if c.startswith(STD_PREFIX))


def indicator_names(data: pd.DataFrame) -> list[str]:
    """Name each indicator the layer can be re-weighted on."""
    return [c[len(STD_PREFIX) :] for c in standardised_columns(data)]


def classify_scores(
    score: pd.Series, low_break: float, high_break: float
) -> pd.Series:
    """Label scored parcels by position within the scored set.

    This mirrors ``florida_mapper.scoring._classify``: the breaks are percentiles, so
    the class sizes hold as weights change and only the membership moves.
    """
    labels = pd.Series(pd.NA, index=score.index, dtype="object")
    present = score.notna()
    if not present.any():
        return labels
    position = score.rank(ascending=False, method="first") - 1.0
    share = position / int(present.sum())
    labels.loc[present & (share < low_break)] = "high"
    labels.loc[present & (share >= low_break) & (share < high_break)] = "medium"
    labels.loc[present & (share >= high_break)] = "low"
    return labels


def rescore(
    parcels: pd.DataFrame,
    weights: dict[str, float],
    *,
    class_breaks: tuple[float, float] = DEFAULT_CLASS_BREAKS,
) -> pd.DataFrame:
    """Re-apply weights to the stored standardised values.

    Standardisation is fitted when the pipeline runs and does not depend on the
    weights, so changing a weight is arithmetic over columns already in the
    GeoPackage. Nothing is refetched and nothing is re-standardised.
    """
    names = [n for n in weights if f"{STD_PREFIX}{n}" in parcels.columns]
    if not names:
        return parcels.copy()

    matrix = pd.DataFrame(
        {n: pd.to_numeric(parcels[f"{STD_PREFIX}{n}"], errors="coerce") for n in names},
        index=parcels.index,
    )
    weight_series = pd.Series({n: float(weights[n]) for n in names}, dtype="float64")
    total_weight = float(weight_series.sum())

    available = matrix.notna()
    row_weights = available.mul(weight_series, axis=1)
    denominator = row_weights.sum(axis=1)
    scorable = denominator > 0
    weighted = matrix.fillna(0.0).mul(row_weights)

    result = parcels.copy()
    result[SCORE_COLUMN] = weighted.sum(axis=1).div(denominator.where(scorable))
    for name in names:
        result[f"contrib_{name}"] = weighted[name].div(denominator.where(scorable))
    result["indicators_scored"] = available.sum(axis=1).where(scorable).astype("Int64")
    result["score_weight_coverage"] = (
        (denominator / total_weight).where(scorable) if total_weight > 0 else np.nan
    )
    result[CLASS_COLUMN] = classify_scores(result[SCORE_COLUMN], *class_breaks)
    return result


def discover_processed_layers() -> list[Path]:
    """Find processed GeoPackages, listing scored outputs before review outputs."""
    if not PROCESSED_DIR.is_dir():
        return []
    candidates = sorted(PROCESSED_DIR.glob("*.gpkg"))
    scored = [path for path in candidates if path.stem.endswith("_scored")]
    other = [path for path in candidates if not path.stem.endswith("_scored")]
    return scored + other


def guess_hydro_path(data_path: Path) -> Path:
    """Map a processed file back to the fetched hydrography for the same region."""
    region = data_path.stem
    for suffix in ("_parcel_scored", "_parcel_review"):
        if region.endswith(suffix):
            region = region[: -len(suffix)]
            break
    return FETCHED_DIR / region / "fhd_24k_areas.gpkg"


st.set_page_config(
    page_title="Florida conservation priority mapper",
    page_icon="🗺️",
    layout="wide",
)


@st.cache_data(show_spinner="Reading parcel GeoPackage…")
def load_layer(path: str, layer: str, modified_ns: int, file_size: int) -> gpd.GeoDataFrame:
    """Load a local layer and refresh the cache when its file changes."""
    del modified_ns, file_size  # Included in the cache key.
    return gpd.read_file(path, layer=layer)


@st.cache_data(show_spinner="Reading cached DEP hydrography…")
def load_hydro(path: str, modified_ns: int, file_size: int) -> gpd.GeoDataFrame:
    """Load the local FHD overlay, refreshing the cache when its file changes."""
    del modified_ns, file_size
    return gpd.read_file(path, layer="fhd_24k_areas")


def choose_map_rows(
    data: gpd.GeoDataFrame,
    limit: int,
    colour_by: str = "overlap",
) -> gpd.GeoDataFrame:
    """Pick the rows worth drawing, led by whichever attribute is being shaded."""
    if len(data) <= limit:
        return data

    if colour_by == "priority" and SCORE_COLUMN in data.columns:
        scored = data.loc[data[SCORE_COLUMN].notna()]
        if len(scored) >= limit:
            return scored.nlargest(limit, SCORE_COLUMN)
        remaining = data.drop(index=scored.index)
        sample_size = min(limit - len(scored), len(remaining))
        if sample_size:
            remaining = remaining.sample(n=sample_size, random_state=17)
            return pd.concat([scored, remaining])
        return scored

    overlap = data.loc[data["protected_overlap"].fillna(False)]
    if len(overlap) >= limit:
        if "protected_overlap_ratio" in overlap:
            return overlap.nlargest(limit, "protected_overlap_ratio")
        return overlap.head(limit)

    remaining = data.drop(index=overlap.index)
    sample_size = min(limit - len(overlap), len(remaining))
    if sample_size:
        remaining = remaining.sample(n=sample_size, random_state=17)
        return pd.concat([overlap, remaining])
    return overlap


def overlap_style(feature: dict[str, Any]) -> dict[str, Any]:
    """Shade parcels by their conserved-land overlap flags."""
    properties = feature.get("properties", {})
    if properties.get("fully_protected"):
        fill = "#a63a50"
    elif properties.get("protected_overlap"):
        fill = "#c2761b"
    else:
        fill = "#2d7770"
    return {
        "color": "#334155",
        "weight": 0.5,
        "fillColor": fill,
        "fillOpacity": 0.42,
    }


def priority_style(feature: dict[str, Any]) -> dict[str, Any]:
    """Shade parcels by priority class, leaving unscored parcels pale."""
    properties = feature.get("properties", {})
    priority_class = properties.get(CLASS_COLUMN)
    fill = ACTIVE["fill"].get(str(priority_class).lower(), ACTIVE["not_scored"])
    scored = properties.get(SCORE_COLUMN) is not None
    selected = (
        st.session_state.get("selected_parcel")
        and properties.get("PARCEL_ID") == st.session_state.get("selected_parcel")
    )
    return {
        "color": ACTIVE["selected"] if selected else ACTIVE["outline"],
        "weight": 3 if selected else 0.5,
        "fillColor": fill,
        "fillOpacity": 0.78 if scored else 0.3,
    }



def build_map(
    data: gpd.GeoDataFrame,
    simplify_m: float,
    hydro_areas: gpd.GeoDataFrame | None = None,
    colour_by: str = "overlap",
    tiles: str = "OpenStreetMap",
    tiles_attribution: str | None = None,
) -> folium.Map:
    """Create a Folium map from a small, already-filtered parcel subset."""
    map_data = data[map_columns_for(data) + ["geometry"]].copy()
    if simplify_m > 0:
        map_data.geometry = map_data.geometry.simplify(simplify_m, preserve_topology=True)
    map_data = map_data.to_crs("EPSG:4326")

    min_x, min_y, max_x, max_y = map_data.total_bounds
    center = [(min_y + max_y) / 2, (min_x + max_x) / 2]
    map_view = folium.Map(
        location=center,
        zoom_start=12,
        tiles=tiles,
        attr=tiles_attribution,
        control_scale=True,
        prefer_canvas=True,
    )
    map_view.fit_bounds([[min_y, min_x], [max_y, max_x]], padding=(16, 16))

    geojson = json.loads(map_data.to_json(drop_id=True, na="null"))
    score_pairs = [
        (SCORE_COLUMN, "Priority score"),
        (CLASS_COLUMN, "Priority class"),
        ("parcel_area_acres", "Parcel area (acres)"),
    ]
    contribution_pairs = [
        (column, f"{indicator_label(column)} contribution")
        for column in contribution_columns(map_data)
    ]
    tooltip_pairs = [
        ("PARCEL_ID", "Parcel ID"),
        ("PARCELNO", "Parcel number"),
        *score_pairs[:2],
        ("protected_overlap", "Overlap flagged"),
        ("protected_overlap_ratio", "Overlap ratio"),
    ]
    popup_pairs = [
        ("PARCEL_ID", "Parcel ID"),
        ("PARCELNO", "Parcel number"),
        *score_pairs,
        *contribution_pairs,
        ("parcel_area_sq_m", "Parcel area (m²)"),
        ("protected_overlap", "Overlap flagged"),
        ("protected_overlap_area_sq_m", "Overlap area (m²)"),
        ("protected_overlap_ratio", "Overlap ratio"),
        ("parcel_id_missing", "Missing parcel ID"),
        ("parcel_id_duplicate", "Repeated parcel ID"),
    ]
    tooltip_pairs = [(field, label) for field, label in tooltip_pairs if field in map_data.columns]
    popup_pairs = [(field, label) for field, label in popup_pairs if field in map_data.columns]
    folium.GeoJson(
        geojson,
        name="Parcels",
        style_function=priority_style if colour_by == "priority" else overlap_style,
        highlight_function=lambda _: {"weight": 2, "fillOpacity": 0.7},
        tooltip=folium.GeoJsonTooltip(
            fields=[field for field, _ in tooltip_pairs],
            aliases=[label for _, label in tooltip_pairs],
            localize=True,
            sticky=False,
        ),
        popup=folium.GeoJsonPopup(
            fields=[field for field, _ in popup_pairs],
            aliases=[label for _, label in popup_pairs],
            labels=True,
            localize=True,
        ),
    ).add_to(map_view)
    if hydro_areas is not None and not hydro_areas.empty:
        hydro_view = hydro_areas.to_crs("EPSG:4326").copy()
        hydro_view.geometry = hydro_view.geometry.simplify(0.00008, preserve_topology=True)
        hydro_view = hydro_view[["geometry"]]
        folium.GeoJson(
            json.loads(hydro_view.to_json(drop_id=True, na="null")),
            name="DEP FHD 24K water areas",
            style_function=lambda _: {
                "color": "#1769aa",
                "weight": 1,
                "fillColor": "#43a5d5",
                "fillOpacity": 0.55,
            },
        ).add_to(map_view)
    folium.LayerControl(collapsed=True).add_to(map_view)
    return map_view


st.title("Florida conservation priority mapper")
st.caption(
    "Explore a processed parcel layer, its geometric overlap flags and, where present, "
    "the priority score produced by the scoring model. These outputs are for screening and "
    "do not determine legal protection or acquisition eligibility."
)

with st.sidebar:
    st.header("Data")
    discovered = discover_processed_layers()
    if discovered:
        options = [str(path.relative_to(PROJECT_ROOT)) for path in discovered]
        options.append("Other path…")
        picked = st.selectbox(
            "Processed output",
            options,
            help="Found in data/processed. Scored outputs are listed first.",
        )
        if picked == "Other path…":
            path_text = st.text_input("GeoPackage path", "")
        else:
            path_text = picked
    else:
        st.warning(
            "No GeoPackages found in data/processed. "
            "Run the pipeline first, or enter a path below."
        )
        path_text = st.text_input("GeoPackage path", "")

    if not path_text.strip():
        st.info("Enter the path to a processed parcel GeoPackage.")
        st.stop()

    data_path = Path(path_text.strip().strip('"')).expanduser()
    if not data_path.is_absolute():
        data_path = PROJECT_ROOT / data_path

    if not data_path.is_file():
        st.error(f"GeoPackage not found: {data_path}")
        if discovered:
            st.caption(
                "Available in data/processed: "
                + ", ".join(path.name for path in discovered)
            )
        st.stop()

    try:
        layer_rows = pyogrio.list_layers(data_path)
        layer_names = [str(row[0]) for row in layer_rows]
    except Exception as exc:
        st.error(f"Could not list GeoPackage layers: {exc}")
        st.stop()

    if not layer_names:
        st.error("No vector layers were found in this GeoPackage.")
        st.stop()

    default_index = layer_names.index(data_path.stem) if data_path.stem in layer_names else 0
    selected_layer = st.selectbox("Layer", layer_names, index=default_index)
    if st.button("Reload data"):
        load_layer.clear()

try:
    file_stat = data_path.stat()
    parcels = load_layer(
        str(data_path),
        selected_layer,
        file_stat.st_mtime_ns,
        file_stat.st_size,
    )
except Exception as exc:
    st.error(f"Could not read the selected layer: {exc}")
    st.stop()

required_columns = {
    "analysis_row_id",
    "parcel_area_sq_m",
    "protected_overlap",
    "protected_overlap_area_sq_m",
    "protected_overlap_ratio",
    "parcel_id_missing",
    "parcel_id_duplicate",
    "fully_protected",
    "eligible_for_review",
}
missing_columns = sorted(required_columns - set(parcels.columns))
if missing_columns:
    st.error(
        "This layer is missing expected processed fields: "
        + ", ".join(missing_columns)
        + ". Select the generated parcel review layer."
    )
    st.stop()

with st.sidebar:
    st.header("Fetched source data")
    hydro_path_text = st.text_input(
        "DEP FHD GeoPackage path", str(guess_hydro_path(data_path))
    )
    hydro_path = Path(hydro_path_text.strip().strip('"')).expanduser()
    if not hydro_path.is_absolute():
        hydro_path = PROJECT_ROOT / hydro_path
    show_hydro = st.checkbox(
        "Show DEP FHD 24K water areas",
        value=hydro_path.is_file(),
        disabled=not hydro_path.is_file(),
    )
    if not hydro_path.is_file():
        st.caption("Fetch hydrography from Terminal, then enter its GeoPackage path here.")

hydro_areas = None
if show_hydro and hydro_path.is_file():
    try:
        hydro_stat = hydro_path.stat()
        hydro_areas = load_hydro(str(hydro_path), hydro_stat.st_mtime_ns, hydro_stat.st_size)
    except Exception as exc:
        st.warning(f"Could not read the selected DEP hydrography layer: {exc}")

scored_layer = has_scores(parcels)

config_path = PROJECT_ROOT / "config" / "indicators.toml"
scoring_config = load_scoring_config(
    config_path.stat().st_mtime_ns if config_path.is_file() else 0.0
)

class_breaks = DEFAULT_CLASS_BREAKS
if scoring_config:
    configured = scoring_config["scoring"].get("class_breaks")
    if isinstance(configured, (list, tuple)) and len(configured) == 2:
        class_breaks = (float(configured[0]), float(configured[1]))

with st.sidebar:
    st.header("Appearance")
    theme_name = st.radio("Theme", list(THEMES), horizontal=True, key="theme")
theme = THEMES[theme_name]
ACTIVE["fill"] = theme["fill"]
ACTIVE["not_scored"] = theme["not_scored"]
ACTIVE["outline"] = theme["outline"]
ACTIVE["selected"] = theme["selected"]
if theme_name == "Light":
    st.markdown(
        "<style>.stApp{background:#edeee8;color:#161d19}"
        "section[data-testid='stSidebar']{background:#f7f8f3}</style>",
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        "<style>.stApp{background:#121714;color:#e4e9e2}"
        "section[data-testid='stSidebar']{background:#1a211d}</style>",
        unsafe_allow_html=True,
    )

weights: dict[str, float] = {}
if scored_layer:
    names = indicator_names(parcels)
    configured_weights = {
        i.get("name", ""): float(i.get("weight", 1.0))
        for i in (scoring_config or {}).get("indicators", [])
    }
    with st.sidebar:
        st.header("Weights")
        st.caption(
            "Drag to re-rank. Standardisation was fitted when the pipeline ran, so "
            "re-weighting is arithmetic over stored values -- nothing is refetched."
        )
        if st.button("Reset to the configured weights", width="stretch"):
            for name in names:
                st.session_state[f"weight_{name}"] = configured_weights.get(name, 1.0)
        for name in names:
            weights[name] = st.slider(
                indicator_label(f"{STD_PREFIX}{name}"),
                min_value=0.0,
                max_value=3.0,
                value=configured_weights.get(name, 1.0),
                step=0.25,
                key=f"weight_{name}",
            )
        weight_total = sum(weights.values())
        if weight_total <= 0:
            st.warning("Give at least one indicator a weight above zero.")
        else:
            st.caption(
                " · ".join(
                    f"{indicator_label(STD_PREFIX + n)} {weights[n] / weight_total:.0%}"
                    for n in names
                )
            )

    if weights and weight_total > 0:
        parcels = rescore(parcels, weights, class_breaks=class_breaks)
    weights_changed = any(
        abs(weights[n] - configured_weights.get(n, 1.0)) > 1e-9 for n in names
    )
else:
    weights_changed = False

st.subheader(region_name(data_path))
summary_bits = [f"{len(parcels):,} parcels"]
if "eligible_for_scoring" in parcels.columns:
    summary_bits.append(f"{int(parcels['eligible_for_scoring'].sum()):,} passed the eligibility gate")
if scored_layer and scoring_config:
    method = scoring_config["scoring"].get("method", "percentile")
    weighted = [
        i for i in scoring_config["indicators"] if float(i.get("weight", 1.0)) > 0
    ]
    summary_bits.append(f"{method} standardisation")
    summary_bits.append(f"{len(weighted)} of {len(scoring_config['indicators'])} indicators weighted")
st.caption(" · ".join(summary_bits))

if scored_layer:
    with st.expander("How this score is built"):
        st.markdown(
            "The score is the weighted mean of each parcel's standardised indicator values. "
            "Standardisation is fitted to the parcels in **this** area of interest, so a score "
            "ranks a parcel against its neighbours here and is not comparable to a score from "
            "another run. Where an indicator cannot be measured, its weight is spread across "
            "the rest and *Weight coverage* records how much of the intended weight was backed "
            "by real measurements."
        )
        if scoring_config and scoring_config["indicators"]:
            weights_frame = pd.DataFrame(
                [
                    {
                        "Indicator": i.get("name", ""),
                        "Weight": float(i.get("weight", 1.0)),
                        "Direction": i.get("direction", "higher"),
                        "Measures": i.get("description", ""),
                    }
                    for i in scoring_config["indicators"]
                ]
            )
            if weights:
                weights_frame["Weight"] = [
                    weights.get(row, weights_frame["Weight"][i])
                    for i, row in enumerate(weights_frame["Indicator"])
                ]
            st.dataframe(weights_frame, hide_index=True, width="stretch")
            st.caption(
                "Defaults come from config/indicators.toml; the sidebar overrides them for "
                "this view only. The indicator set is still under review."
            )

with st.sidebar:
    st.header("Filters")
    search_text = st.text_input("Search parcel ID or number")
    if scored_layer:
        priority_filter = st.multiselect(
            "Priority class",
            list(CLASS_ORDER),
            default=list(CLASS_ORDER),
            help="Unscored parcels failed the eligibility gate and carry no class.",
        )
        show_unscored = st.checkbox("Include unscored parcels", value=False)
        score_floor = st.slider("Minimum priority score", 0.0, 1.0, 0.0, 0.01)
    else:
        priority_filter = []
        show_unscored = True
        score_floor = 0.0
    overlap_filter = st.selectbox(
        "Conservation overlap",
        ["All parcels", "Overlap flagged", "No overlap", "Fully covered"],
    )
    with st.expander("Data-quality filters"):
        include_missing_ids = st.checkbox("Include missing parcel IDs", value=True)
        include_repeated_ids = st.checkbox("Include repeated parcel IDs", value=True)

filtered = parcels.copy()
if scored_layer:
    is_scored = filtered[SCORE_COLUMN].notna()
    class_match = filtered[CLASS_COLUMN].astype("string").str.lower().isin(priority_filter)
    above_floor = filtered[SCORE_COLUMN].fillna(-1.0) >= score_floor
    keep = is_scored & class_match & above_floor
    if show_unscored:
        keep |= ~is_scored
    filtered = filtered.loc[keep]

if overlap_filter == "Overlap flagged":
    filtered = filtered.loc[filtered["protected_overlap"].fillna(False)]
elif overlap_filter == "No overlap":
    filtered = filtered.loc[~filtered["protected_overlap"].fillna(False)]
elif overlap_filter == "Fully covered":
    filtered = filtered.loc[filtered["fully_protected"].fillna(False)]

if not include_missing_ids:
    filtered = filtered.loc[~filtered["parcel_id_missing"].fillna(False)]
if not include_repeated_ids:
    filtered = filtered.loc[~filtered["parcel_id_duplicate"].fillna(False)]

if search_text.strip():
    query = search_text.strip()
    matches = pd.Series(False, index=filtered.index)
    for column in ["PARCEL_ID", "PARCELNO"]:
        if column in filtered.columns:
            matches |= filtered[column].astype("string").str.contains(
                query,
                case=False,
                regex=False,
                na=False,
            )
    filtered = filtered.loc[matches]

with st.sidebar:
    maximum_map_rows = min(2000, max(1, len(filtered)))
    map_limit = st.slider(
        "Maximum parcels on map",
        min_value=1,
        max_value=maximum_map_rows,
        value=min(750, maximum_map_rows),
    )
    basemap_name = st.selectbox(
        "Basemap",
        list(TILE_SOURCES),
        index=list(TILE_SOURCES).index(theme["tiles"]),
        help="All are key-free. Switch if a tile server is unreachable.",
    )
    colour_choice = st.selectbox(
        "Colour parcels by",
        ["Priority class", "Conservation overlap"] if scored_layer else ["Conservation overlap"],
    )
    simplify_m = st.slider(
        "Map detail simplification (metres)",
        min_value=0.0,
        max_value=5.0,
        value=1.0,
        step=0.5,
        help="Simplifies polygon outlines for faster map drawing; analysis values are unchanged.",
    )

sort_options = ["Source order", "Largest overlap ratio", "Largest parcel area", "Parcel ID"]
if scored_layer:
    sort_options = ["Highest priority score", "Lowest priority score", *sort_options]
with st.sidebar:
    st.header("Table")
    sort_label = st.selectbox("Sort by", sort_options)
if sort_label == "Highest priority score":
    table_data = filtered.sort_values(SCORE_COLUMN, ascending=False, na_position="last")
elif sort_label == "Lowest priority score":
    table_data = filtered.sort_values(SCORE_COLUMN, ascending=True, na_position="last")
elif sort_label == "Largest overlap ratio":
    table_data = filtered.sort_values("protected_overlap_ratio", ascending=False, na_position="last")
elif sort_label == "Largest parcel area":
    table_data = filtered.sort_values("parcel_area_sq_m", ascending=False, na_position="last")
elif sort_label == "Parcel ID" and "PARCEL_ID" in filtered.columns:
    table_data = filtered.sort_values("PARCEL_ID", na_position="last")
else:
    table_data = filtered

overlap_count = int(filtered["protected_overlap"].fillna(False).sum())
missing_count = int(filtered["parcel_id_missing"].fillna(False).sum())
duplicate_count = int(filtered["parcel_id_duplicate"].fillna(False).sum())

if scored_layer:
    class_counts = filtered[CLASS_COLUMN].astype("string").str.lower().value_counts()
    scored_count = int(filtered[SCORE_COLUMN].notna().sum())
    mean_score = filtered[SCORE_COLUMN].mean()
    score_a, score_b, score_c, score_d, score_e = st.columns(5)
    score_a.metric("Matching parcels", f"{len(filtered):,}")
    score_b.metric("High priority", f"{int(class_counts.get('high', 0)):,}")
    score_c.metric("Medium priority", f"{int(class_counts.get('medium', 0)):,}")
    score_d.metric("Low priority", f"{int(class_counts.get('low', 0)):,}")
    score_e.metric(
        "Mean score",
        "n/a" if pd.isna(mean_score) else f"{mean_score:.3f}",
        help=f"{scored_count:,} of {len(filtered):,} matching parcels carry a score.",
    )
else:
    metric_a, metric_b, metric_c, metric_d = st.columns(4)
    metric_a.metric("Matching parcels", f"{len(filtered):,}")
    metric_b.metric("Overlaps conserved land", f"{overlap_count:,}")
    metric_c.metric("Missing parcel IDs", f"{missing_count:,}")
    metric_d.metric("Repeated parcel-ID rows", f"{duplicate_count:,}")

if scored_layer:
    # The review counts stay available, but a scored layer leads with the score.
    with st.expander("Conservation overlap and data quality"):
        quality_a, quality_b, quality_c = st.columns(3)
        quality_a.metric("Overlaps conserved land", f"{overlap_count:,}")
        quality_b.metric("Missing parcel IDs", f"{missing_count:,}")
        quality_c.metric("Repeated parcel-ID rows", f"{duplicate_count:,}")

if "selected_parcel" not in st.session_state:
    st.session_state["selected_parcel"] = None

if filtered.empty:
    st.info("No parcels match the current filters.")
else:
    colour_by = "priority" if colour_choice == "Priority class" else "overlap"
    map_rows = choose_map_rows(filtered, map_limit, colour_by)
    map_column, side_column = st.columns([3, 2], gap="large")

    with map_column:
        legend = (
            f"<span style='color:{theme['fill']['high']}'>&#9632;</span> High &nbsp; "
            f"<span style='color:{theme['fill']['medium']}'>&#9632;</span> Medium &nbsp; "
            f"<span style='color:{theme['fill']['low']}'>&#9632;</span> Low &nbsp; "
            f"<span style='color:{theme['not_scored']}'>&#9632;</span> Failed eligibility"
            if colour_by == "priority"
            else "&#9632; Overlap flagged &nbsp; &#9632; No overlap &nbsp; &#9632; Fully conserved"
        )
        st.markdown(legend, unsafe_allow_html=True)
        tile_url, tile_attr = TILE_SOURCES[basemap_name]
        map_view = build_map(
            map_rows, simplify_m, hydro_areas, colour_by, tile_url, tile_attr
        )
        map_state = st_folium(
            map_view,
            key="parcel-map",
            height=600,
            use_container_width=True,
            returned_objects=["last_active_drawing"],
        )
        selection_note = (
            "Highest-scoring parcels are drawn first when the map limit is reached."
            if colour_by == "priority"
            else "All overlap-flagged parcels are included unless they exceed the map limit."
        )
        st.caption(
            f"Showing {len(map_rows):,} of {len(filtered):,} matching parcels. {selection_note} "
            "Click a parcel to inspect it."
        )

    # A click on the map and a click in the list both drive the same selection.
    clicked = (map_state or {}).get("last_active_drawing") or {}
    clicked_id = (clicked.get("properties") or {}).get("PARCEL_ID")
    if clicked_id and clicked_id != st.session_state["selected_parcel"]:
        st.session_state["selected_parcel"] = clicked_id
        st.rerun()

    with side_column:
        st.markdown("**Ranked**")
        ranked = table_data.head(12)
        ranked_columns = [
            c
            for c in ("PARCEL_ID", SCORE_COLUMN, CLASS_COLUMN, "parcel_area_acres")
            if c in ranked.columns
        ]
        ranked_view = ranked[ranked_columns].copy()
        if SCORE_COLUMN in ranked_view:
            ranked_view[SCORE_COLUMN] = ranked_view[SCORE_COLUMN].astype("Float64").round(3)
        if "parcel_area_acres" in ranked_view:
            ranked_view["parcel_area_acres"] = (
                ranked_view["parcel_area_acres"].astype("Float64").round(1)
            )
        ranked_selection = st.dataframe(
            ranked_view.rename(columns=display_label).reset_index(drop=True),
            width="stretch",
            height=330,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="ranked-table",
        )
        picked_rows = ranked_selection.selection.rows
        if picked_rows:
            picked_id = ranked.iloc[picked_rows[0]].get("PARCEL_ID")
            if picked_id and picked_id != st.session_state["selected_parcel"]:
                st.session_state["selected_parcel"] = picked_id
                st.rerun()

        selected_id = st.session_state["selected_parcel"]
        match = (
            filtered.loc[filtered["PARCEL_ID"] == selected_id]
            if selected_id and "PARCEL_ID" in filtered.columns
            else filtered.iloc[0:0]
        )
        if match.empty:
            st.caption("Select a parcel on the map or in the list to see why it scores as it does.")
        else:
            parcel = match.iloc[0]
            st.markdown(f"**{selected_id}**")
            if st.button("Clear selection"):
                st.session_state["selected_parcel"] = None
                st.rerun()
            if scored_layer and not pd.isna(parcel.get(SCORE_COLUMN)):
                detail_a, detail_b, detail_c = st.columns(3)
                detail_a.metric("Score", f"{float(parcel[SCORE_COLUMN]):.3f}")
                detail_b.metric("Class", str(parcel.get(CLASS_COLUMN)))
                coverage = parcel.get("score_weight_coverage")
                detail_c.metric(
                    "Weight coverage",
                    "n/a" if pd.isna(coverage) else f"{float(coverage):.0%}",
                    help="Share of the weight you set that was backed by a real measurement.",
                )
                drivers = [
                    {
                        "Indicator": indicator_label(column),
                        "Contribution": float(parcel[column]),
                    }
                    for column in contribution_columns(filtered)
                    if column in parcel.index and not pd.isna(parcel[column])
                ]
                if drivers:
                    st.dataframe(
                        pd.DataFrame(drivers),
                        hide_index=True,
                        width="stretch",
                        column_config={
                            "Contribution": st.column_config.ProgressColumn(
                                "Contribution",
                                min_value=0.0,
                                max_value=max(d["Contribution"] for d in drivers) or 1.0,
                                format="%.3f",
                            )
                        },
                    )
                    st.caption("The contributions sum to the score.")
            facts = []
            for column, label, fmt in (
                ("parcel_area_acres", "Area", "{:,.1f} acres"),
                ("lc_natural_ratio", "Natural cover", "{:.0%}"),
                ("lc_wetland_ratio", "Wetland", "{:.0%}"),
                ("distance_to_protected_m", "To conserved land", "{:,.0f} m"),
            ):
                value = parcel.get(column)
                if value is not None and not pd.isna(value):
                    facts.append(f"{label}: {fmt.format(float(value))}")
            if facts:
                st.caption(" · ".join(facts))
            if not scored_layer or pd.isna(parcel.get(SCORE_COLUMN)):
                st.info("This parcel carries no score; it did not pass the eligibility gate.")

    with st.expander("All matching parcels"):
        visible_columns = table_columns_for(table_data)
        table_view = table_data[visible_columns].copy()
        for column in (SCORE_COLUMN, "score_weight_coverage", *contribution_columns(table_view)):
            if column in table_view:
                table_view[column] = table_view[column].astype("Float64").round(4)
        for column, places in (
            ("parcel_area_acres", 2),
            ("protected_overlap_ratio", 4),
            ("parcel_area_sq_m", 0),
            ("protected_overlap_area_sq_m", 0),
        ):
            if column in table_view:
                table_view[column] = table_view[column].astype("Float64").round(places)
        st.dataframe(
            table_view.rename(columns=display_label).reset_index(drop=True),
            width="stretch",
            height=360,
            hide_index=True,
        )
        csv_bytes = table_data[visible_columns].to_csv(index=False).encode("utf-8")
        st.download_button(
            "Download filtered records (CSV)",
            data=csv_bytes,
            file_name=f"{region_name(data_path).lower().replace(' ', '_')}_parcels.csv",
            mime="text/csv",
        )

st.caption(
    "The basemap uses third-party tiles. Parcel and fetched DEP geometries are read locally; "
    "they are not sent to the basemap provider."
)
