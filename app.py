"""Local Streamlit explorer for processed parcel GeoPackages."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import folium
import geopandas as gpd
import pandas as pd
import pyogrio
import streamlit as st
from streamlit_folium import st_folium


PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
from florida_mapper.fetch_fhd_areas import fetch_fhd_areas

DEFAULT_GPKG = PROJECT_ROOT / "data" / "processed" / "tampa_parcel_review.gpkg"
DEFAULT_HYDRO_GPKG = PROJECT_ROOT / "data" / "processed" / "fhd_24k_areas.gpkg"
DEFAULT_LAYER = "tampa_parcel_review"
TABLE_COLUMNS = [
    "analysis_row_id",
    "PARCEL_ID",
    "PARCELNO",
    "protected_overlap",
    "protected_overlap_ratio",
    "parcel_area_sq_m",
    "protected_overlap_area_sq_m",
    "parcel_id_missing",
    "parcel_id_duplicate",
    "fully_protected",
    "eligible_for_review",
]
MAP_COLUMNS = [
    "analysis_row_id",
    "PARCEL_ID",
    "PARCELNO",
    "protected_overlap",
    "protected_overlap_ratio",
    "parcel_area_sq_m",
    "protected_overlap_area_sq_m",
    "parcel_id_missing",
    "parcel_id_duplicate",
    "fully_protected",
]


st.set_page_config(
    page_title="Tampa parcel explorer",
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


def choose_map_rows(data: gpd.GeoDataFrame, limit: int) -> gpd.GeoDataFrame:
    """Keep all overlap-flagged parcels, then sample other records if needed."""
    if len(data) <= limit:
        return data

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


def parcel_style(feature: dict[str, Any]) -> dict[str, Any]:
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


def build_map(
    data: gpd.GeoDataFrame,
    simplify_m: float,
    hydro_areas: gpd.GeoDataFrame | None = None,
) -> folium.Map:
    """Create a Folium map from a small, already-filtered parcel subset."""
    map_data = data[[column for column in MAP_COLUMNS if column in data.columns] + ["geometry"]].copy()
    if simplify_m > 0:
        map_data.geometry = map_data.geometry.simplify(simplify_m, preserve_topology=True)
    map_data = map_data.to_crs("EPSG:4326")

    min_x, min_y, max_x, max_y = map_data.total_bounds
    center = [(min_y + max_y) / 2, (min_x + max_x) / 2]
    map_view = folium.Map(
        location=center,
        zoom_start=12,
        tiles="OpenStreetMap",
        control_scale=True,
        prefer_canvas=True,
    )
    map_view.fit_bounds([[min_y, min_x], [max_y, max_x]], padding=(16, 16))

    geojson = json.loads(map_data.to_json(drop_id=True, na="null"))
    tooltip_pairs = [
        ("PARCEL_ID", "Parcel ID"),
        ("PARCELNO", "Parcel number"),
        ("protected_overlap", "Overlap flagged"),
        ("protected_overlap_ratio", "Overlap ratio"),
    ]
    popup_pairs = [
        ("PARCEL_ID", "Parcel ID"),
        ("PARCELNO", "Parcel number"),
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
        style_function=parcel_style,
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


st.title("Tampa parcel explorer")
st.caption(
    "Explore the processed parcel layer and its geometric overlap flags. "
    "These flags are for screening and do not determine legal protection or acquisition eligibility."
)

with st.sidebar:
    st.header("Data")
    path_text = st.text_input("GeoPackage path", str(DEFAULT_GPKG))
    data_path = Path(path_text).expanduser()
    if not data_path.is_absolute():
        data_path = PROJECT_ROOT / data_path

    if not data_path.is_file():
        st.error(f"GeoPackage not found: {data_path}")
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

    default_index = layer_names.index(DEFAULT_LAYER) if DEFAULT_LAYER in layer_names else 0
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

hydro_path = DEFAULT_HYDRO_GPKG
with st.sidebar:
    st.header("Optional source data")
    st.caption("Fetch public DEP FHD water-area features intersecting this parcel layer's extent.")
    if st.button("Fetch DEP hydrography for this area"):
        try:
            with st.spinner("Querying DEP and saving a local GeoPackage…"):
                feature_count, saved_path = fetch_fhd_areas(parcels, hydro_path)
            st.success(f"Saved {feature_count:,} features to {saved_path.name}.")
            load_hydro.clear()
        except Exception as exc:
            st.error(f"Hydrography fetch failed: {exc}")
    show_hydro = st.checkbox(
        "Show DEP FHD 24K water areas",
        value=hydro_path.is_file(),
        disabled=not hydro_path.is_file(),
    )

hydro_areas = None
if show_hydro and hydro_path.is_file():
    try:
        hydro_stat = hydro_path.stat()
        hydro_areas = load_hydro(str(hydro_path), hydro_stat.st_mtime_ns, hydro_stat.st_size)
    except Exception as exc:
        st.warning(f"Could not read the cached DEP hydrography layer: {exc}")

with st.sidebar:
    st.header("Filters")
    search_text = st.text_input("Search parcel ID or number")
    overlap_filter = st.selectbox(
        "Conservation overlap",
        ["All parcels", "Overlap flagged", "No overlap", "Fully covered"],
    )
    with st.expander("Data-quality filters"):
        include_missing_ids = st.checkbox("Include missing parcel IDs", value=True)
        include_repeated_ids = st.checkbox("Include repeated parcel IDs", value=True)

filtered = parcels.copy()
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
    simplify_m = st.slider(
        "Map detail simplification (metres)",
        min_value=0.0,
        max_value=5.0,
        value=1.0,
        step=0.5,
        help="Simplifies polygon outlines for faster map drawing; analysis values are unchanged.",
    )

sort_label = st.selectbox(
    "Sort parcel table",
    ["Source order", "Largest overlap ratio", "Largest parcel area", "Parcel ID"],
)
if sort_label == "Largest overlap ratio":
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

metric_a, metric_b, metric_c, metric_d = st.columns(4)
metric_a.metric("Matching parcels", f"{len(filtered):,}")
metric_b.metric("Overlap flagged", f"{overlap_count:,}")
metric_c.metric("Missing parcel IDs", f"{missing_count:,}")
metric_d.metric("Repeated parcel-ID rows", f"{duplicate_count:,}")

if filtered.empty:
    st.info("No parcels match the current filters.")
else:
    map_rows = choose_map_rows(filtered, map_limit)
    st.subheader("Parcel map")
    st.caption(
        f"Showing {len(map_rows):,} of {len(filtered):,} matching parcels. "
        "All overlap-flagged parcels are included unless they exceed the map limit."
    )
    st.markdown("🟠 Overlap flagged &nbsp;&nbsp; 🟢 No overlap &nbsp;&nbsp; 🔴 Fully covered")
    map_view = build_map(map_rows, simplify_m, hydro_areas)
    st_folium(
        map_view,
        key="parcel-map",
        height=620,
        use_container_width=True,
        returned_objects=[],
    )

    st.subheader("Parcel records")
    visible_columns = [column for column in TABLE_COLUMNS if column in table_data.columns]
    table_view = table_data[visible_columns].copy()
    if "protected_overlap_ratio" in table_view:
        table_view["protected_overlap_ratio"] = table_view["protected_overlap_ratio"].round(4)
    if "parcel_area_sq_m" in table_view:
        table_view["parcel_area_sq_m"] = table_view["parcel_area_sq_m"].round(0)
    if "protected_overlap_area_sq_m" in table_view:
        table_view["protected_overlap_area_sq_m"] = table_view["protected_overlap_area_sq_m"].round(0)

    selection = st.dataframe(
        table_view.reset_index(drop=True),
        width="stretch",
        height=380,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="parcel-table",
    )
    selected_rows = selection.selection.rows
    if selected_rows:
        selected_position = selected_rows[0]
        if 0 <= selected_position < len(table_data):
            parcel = table_data.iloc[selected_position]
            st.subheader("Selected parcel")
            detail_columns = st.columns(4)
            detail_columns[0].metric("Analysis row", str(parcel["analysis_row_id"]))
            if "PARCEL_ID" in parcel.index:
                detail_columns[1].metric("Parcel ID", str(parcel["PARCEL_ID"]))
            if "PARCELNO" in parcel.index:
                detail_columns[2].metric("Parcel number", str(parcel["PARCELNO"]))
            detail_columns[3].metric(
                "Overlap ratio",
                f"{float(parcel['protected_overlap_ratio'] or 0):.4f}",
            )
            st.write(
                f"Parcel area: {float(parcel['parcel_area_sq_m']):,.0f} m² · "
                f"Conserved-land overlap: "
                f"{float(parcel['protected_overlap_area_sq_m']):,.0f} m² · "
                f"ID missing: {bool(parcel['parcel_id_missing'])} · "
                f"ID repeated: {bool(parcel['parcel_id_duplicate'])}"
            )

    export_columns = [column for column in TABLE_COLUMNS if column in table_data.columns]
    csv_bytes = table_data[export_columns].to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download filtered records (CSV)",
        data=csv_bytes,
        file_name="filtered_parcels.csv",
        mime="text/csv",
    )

st.caption(
    "The basemap uses third-party tiles. Parcel and fetched DEP geometries are read locally; "
    "they are not sent to the basemap provider."
)
