/* Florida Conservation Priority Mapper -- viewer logic.
 *
 * Scoring mirrors src/florida_mapper/scoring.py: a weighted mean of the stored
 * standardised values, with each parcel's weight renormalised over the indicators that
 * were measurable on it, and classes assigned by position within the scored set.
 * Standardisation itself is fitted by the pipeline and never recomputed here.
 */
"use strict";

const BASEMAPS = {
  dark: {
    id: "esri-dark",
    tiles: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
    attribution: "Tiles &copy; Esri",
  },
  light: {
    id: "osm",
    tiles: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  },
};

const state = {
  theme: "dark",
  weights: {},
  selected: null,
  data: null,
  meta: null,
  scored: [],
  byId: new Map(),
};

const $ = (sel) => document.querySelector(sel);
const fmt3 = (x) => (x === null || x === undefined || Number.isNaN(x) ? "—" : x.toFixed(3));
const int = (x) => (x === null || x === undefined ? "—" : Math.round(x).toLocaleString());

/* ---------- scoring ---------- */

function scoreAll() {
  const names = state.meta.indicators.map((i) => i.name);
  const rows = [];
  for (const feature of state.data.features) {
    const p = feature.properties;
    let num = 0;
    let den = 0;
    let measured = 0;
    for (const name of names) {
      const v = p[name];
      const w = state.weights[name];
      if (v !== null && v !== undefined && w > 0) {
        num += v * w;
        den += w;
        measured += 1;
      }
    }
    if (den <= 0) continue;
    rows.push({ rid: p.rid, id: p.id, p, score: num / den, coverage: den / totalWeight(), measured });
  }
  rows.sort((a, b) => b.score - a.score || Number(a.rid) - Number(b.rid));

  const [low, high] = state.meta.class_breaks;
  rows.forEach((r, i) => {
    const share = i / rows.length;
    r.rank = i + 1;
    r.cls = share < low ? "high" : share < high ? "medium" : "low";
  });
  state.scored = rows;
  state.byId = new Map(rows.map((r) => [r.rid, r]));
}

function totalWeight() {
  return Object.values(state.weights).reduce((a, b) => a + b, 0);
}

function contributions(row) {
  const names = state.meta.indicators.map((i) => i.name);
  let den = 0;
  for (const n of names) {
    const v = row.p[n];
    if (v !== null && v !== undefined && state.weights[n] > 0) den += state.weights[n];
  }
  if (den <= 0) den = 1;
  return state.meta.indicators.map((i) => {
    const v = row.p[i.name];
    const w = state.weights[i.name];
    const c = v === null || v === undefined || w <= 0 ? null : (v * w) / den;
    return { label: i.label, value: c };
  });
}

/* ---------- map ---------- */

let map = null;

function paintExpressions() {
  const s = getComputedStyle(document.documentElement);
  const colour = ["match", ["get", "cls"],
    "high", s.getPropertyValue("--hi").trim(),
    "medium", s.getPropertyValue("--md").trim(),
    "low", s.getPropertyValue("--lo").trim(),
    s.getPropertyValue("--none").trim()];
  return { colour, line: s.getPropertyValue("--fg").trim() };
}

function featureCollection() {
  return {
    type: "FeatureCollection",
    features: state.data.features.map((f) => {
      const row = state.byId.get(f.properties.rid);
      return {
        type: "Feature",
        geometry: f.geometry,
        properties: {
          rid: f.properties.rid,
          cls: row ? row.cls : "none",
          score: row ? row.score : null,
          sel: state.selected === f.properties.rid ? 1 : 0,
        },
      };
    }),
  };
}

function buildMap() {
  const base = BASEMAPS[state.theme];
  map = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: { base: { type: "raster", tiles: [base.tiles], tileSize: 256, attribution: base.attribution } },
      layers: [{ id: "base", type: "raster", source: "base" }],
    },
    bounds: [[state.meta.bounds[0], state.meta.bounds[1]], [state.meta.bounds[2], state.meta.bounds[3]]],
    fitBoundsOptions: { padding: 24 },
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: "imperial" }), "bottom-right");

  map.on("load", () => {
    const { colour, line } = paintExpressions();
    map.addSource("parcels", { type: "geojson", data: featureCollection() });
    map.addLayer({
      id: "parcel-fill", type: "fill", source: "parcels",
      paint: {
        "fill-color": colour,
        "fill-opacity": ["case", ["==", ["get", "cls"], "none"], 0.28, 0.72],
      },
    });
    map.addLayer({
      id: "parcel-line", type: "line", source: "parcels",
      paint: {
        "line-color": ["case", ["==", ["get", "sel"], 1], line, colour],
        "line-width": ["case", ["==", ["get", "sel"], 1], 2.4, 0.4],
      },
    });
    map.on("click", "parcel-fill", (e) => select(e.features[0].properties.rid));
    map.on("mouseenter", "parcel-fill", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "parcel-fill", () => { map.getCanvas().style.cursor = ""; });
  });
}

function refreshMap() {
  if (!map || !map.getSource("parcels")) return;
  const { colour, line } = paintExpressions();
  map.getSource("parcels").setData(featureCollection());
  map.setPaintProperty("parcel-fill", "fill-color", colour);
  map.setPaintProperty("parcel-line", "line-color", ["case", ["==", ["get", "sel"], 1], line, colour]);
}

function swapBasemap() {
  const base = BASEMAPS[state.theme];
  const src = map.getSource("base");
  if (src && src.setTiles) {
    src.setTiles([base.tiles]);
    refreshMap();
  }
}

/* ---------- panels ---------- */

function renderWeights() {
  const box = $("#weights");
  box.innerHTML = "";
  for (const ind of state.meta.indicators) {
    const wrap = document.createElement("div");
    const total = totalWeight();
    const share = total > 0 ? Math.round((state.weights[ind.name] / total) * 100) : 0;
    wrap.innerHTML =
      `<div class="w-head"><label for="w-${ind.name}">${ind.label}</label>` +
      `<span class="mono">${share}%</span></div>` +
      `<input id="w-${ind.name}" type="range" min="0" max="3" step="0.25" value="${state.weights[ind.name]}">` +
      `<p class="w-note">${ind.description || ""}</p>`;
    wrap.querySelector("input").addEventListener("input", (e) => {
      state.weights[ind.name] = parseFloat(e.target.value);
      recompute();
    });
    box.appendChild(wrap);
  }
}

function renderCounts() {
  const tally = { high: 0, medium: 0, low: 0 };
  state.scored.forEach((r) => { tally[r.cls] += 1; });
  $("#c-high").textContent = tally.high.toLocaleString();
  $("#c-med").textContent = tally.medium.toLocaleString();
  $("#c-low").textContent = tally.low.toLocaleString();
}

function renderRank() {
  const box = $("#rank");
  box.innerHTML = "";
  const top = state.scored.slice(0, 10);
  const sel = state.selected ? state.byId.get(state.selected) : null;
  if (sel && !top.includes(sel)) top.push(sel);

  for (const row of top) {
    const open = state.selected === row.rid;
    const btn = document.createElement("button");
    btn.className = "row";
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    btn.innerHTML =
      `<span class="bar" style="background:var(--${row.cls === "high" ? "hi" : row.cls === "medium" ? "md" : "lo"})"></span>` +
      `<span class="n mono">${row.rank}</span>` +
      `<span class="id mono">${row.id}</span>` +
      `<span class="ac">${int(row.p.parcel_area_acres)} ac</span>` +
      `<span class="sc mono">${fmt3(row.score)}</span>`;
    btn.addEventListener("click", () => select(open ? null : row.rid));
    box.appendChild(btn);

    if (open) box.appendChild(detailFor(row));
  }
}

function detailFor(row) {
  const parts = contributions(row);
  const peak = Math.max(...parts.map((p) => p.value || 0), 0.0001);
  const el = document.createElement("div");
  el.className = "detail";
  const rows = parts.map((p) => {
    const pct = p.value === null ? 0 : Math.max(2, Math.round((p.value / peak) * 100));
    return `<tr><td>${p.label}</td>` +
      `<td style="width:92px"><div class="track"><div class="fillbar" style="width:${pct}%"></div></div></td>` +
      `<td class="num mono">${fmt3(p.value)}</td></tr>`;
  }).join("");
  const facts = [];
  if (row.p.lc_natural_ratio != null) facts.push(`${Math.round(row.p.lc_natural_ratio * 100)}% natural cover`);
  if (row.p.lc_wetland_ratio != null) facts.push(`${Math.round(row.p.lc_wetland_ratio * 100)}% wetland`);
  if (row.p.distance_to_protected_m != null) facts.push(`${int(row.p.distance_to_protected_m)} m from conserved land`);
  el.innerHTML =
    `<table><tbody>${rows}` +
    `<tr class="tot"><td>Priority score</td><td></td><td class="num mono">${fmt3(row.score)}</td></tr>` +
    `</tbody></table>` +
    `<p>${facts.join(", ")}${facts.length ? ". " : ""}Weight coverage ${Math.round(row.coverage * 100)}%.</p>`;
  return el;
}

function select(id) {
  state.selected = id;
  renderRank();
  refreshMap();
}

function recompute() {
  scoreAll();
  if (state.selected && !state.byId.has(state.selected)) state.selected = null;
  renderWeights();
  renderCounts();
  renderRank();
  refreshMap();
}

function setTheme(next) {
  state.theme = next;
  document.documentElement.setAttribute("data-theme", next);
  $("#theme-label").textContent = next === "dark" ? "Light" : "Dark";
  if (map) swapBasemap();
}

/* ---------- boot ---------- */

async function boot() {
  const params = new URLSearchParams(location.search);
  const region = params.get("region") || "hillsborough_river";
  let payload;
  try {
    // A standalone build inlines the data, so the page works from file:// with no
    // server. Otherwise fetch it, which needs the folder served over http.
    if (window.FCPM_DATA) {
      payload = window.FCPM_DATA;
    } else {
      const response = await fetch(`data/${region}.geojson`);
      if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
      payload = await response.json();
    }
  } catch (error) {
    $("#status").textContent =
      `Could not load data/${region}.geojson (${error.message}). Export it with ` +
      `"uv run python -m florida_mapper.export_viewer --parcels data/processed/<region>_parcel_scored.gpkg", ` +
      `and serve this folder over http rather than opening the file directly.`;
    return;
  }
  $("#status").remove();
  state.data = payload;
  state.meta = payload.metadata;
  state.meta.indicators.forEach((i) => { state.weights[i.name] = i.weight; });

  $("#region").textContent = state.meta.region.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  $("#summary").textContent =
    `${state.meta.parcels.toLocaleString()} parcels · ${state.meta.scorable.toLocaleString()} past the ` +
    `eligibility gate · percentile standardisation · ${state.meta.indicators.length} of ` +
    `${state.meta.indicators.length + state.meta.measured_only.length} indicators weighted` +
    (state.meta.scoring_preset ? ` · ${state.meta.scoring_preset.replace(/_/g, " ")} preset` : "");
  if (state.meta.measured_only.length) {
    $("#measured").textContent =
      `${state.meta.measured_only.map((i) => i.label).join(" and ")} ` +
      `${state.meta.measured_only.length > 1 ? "are" : "is"} measured but carry no standardised ` +
      `values, so ${state.meta.measured_only.length > 1 ? "they are" : "it is"} not offered as a weight. ` +
      `The indicator set is not settled.`;
  }

  $("#theme").addEventListener("click", () => setTheme(state.theme === "dark" ? "light" : "dark"));
  $("#reset").addEventListener("click", () => {
    state.meta.indicators.forEach((i) => { state.weights[i.name] = i.weight; });
    recompute();
  });

  recompute();
  buildMap();
}

/* Run in the browser; export the scoring for a Node check that it still agrees
 * with scoring.py. See tests/test_viewer.py. */
if (typeof document !== "undefined") {
  boot();
}
if (typeof module !== "undefined" && module.exports) {
  module.exports = { state, scoreAll, contributions, totalWeight };
}
