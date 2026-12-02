/* Florida Conservation Priority Mapper -- viewer logic.
 *
 * Scoring mirrors src/florida_mapper/scoring.py: a weighted mean of the stored
 * standardised values, with each parcel's weight renormalised over the indicators that
 * were measurable on it, and classes assigned by position within the scored set.
 * Standardisation itself is fitted by the pipeline and never recomputed here. The
 * pipeline standardises every measurable indicator whatever its weight, and the export
 * carries every preset, so switching presets is the same arithmetic as moving a slider.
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
// Esri's dark canvas has no tiles past zoom 16 and draws "Map data not yet available" there.
// Capping the source makes MapLibre stretch zoom-16 tiles instead, for both basemaps, since
// a theme switch swaps the tiles but keeps the source.
const BASEMAP_MAX_ZOOM = 16;

const TOP_N = 25;
const METHOD_LABELS = { percentile: "percentile", minmax: "min-max", robust_minmax: "robust min-max" };
const CLASS_LABELS = { high: "High priority", medium: "Medium priority", low: "Low priority" };

const state = {
  theme: "dark",
  weights: {},
  preset: 0, // index into presetList(): the preset the weights started from
  selected: null,
  data: null,
  meta: null,
  scored: [],
  byId: new Map(),
  features: new Map(),
};

const $ = (sel) => document.querySelector(sel);
const fmt3 = (x) => (x === null || x === undefined || Number.isNaN(x) ? "—" : x.toFixed(3));
const int = (x) => (x === null || x === undefined ? "—" : Math.round(x).toLocaleString());
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clsVar = (cls) => (cls === "high" ? "hi" : cls === "medium" ? "md" : "lo");

/* ---------- presets ---------- */

/* Every weight set the export offers. An export written before presets were carried has
 * only its own run's weights, which become the one entry. */
function presetList() {
  if (state.meta.presets && state.meta.presets.length) return state.meta.presets;
  const weights = {};
  state.meta.indicators.forEach((i) => { weights[i.name] = i.weight; });
  const name = state.meta.scoring_preset || null;
  return [{ name, label: name ? name.replace(/_/g, " ") : "Default", description: "", weights }];
}

function presetWeight(preset, name) {
  const w = preset.weights ? preset.weights[name] : undefined;
  return typeof w === "number" && w >= 0 ? w : 0;
}

function isCustom() {
  const base = presetList()[state.preset];
  return state.meta.indicators.some((i) => state.weights[i.name] !== presetWeight(base, i.name));
}

function applyPreset(index) {
  const preset = presetList()[index];
  state.preset = index;
  state.meta.indicators.forEach((i) => { state.weights[i.name] = presetWeight(preset, i.name); });
}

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

/* Each indicator's share of one parcel's score. `value` is null when the indicator did
 * not contribute; `status` says why ("off" at weight 0, "missing" when not measured). */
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
    const missing = v === null || v === undefined;
    const c = missing || w <= 0 ? null : (v * w) / den;
    return { label: i.label, value: c, status: w <= 0 ? "off" : missing ? "missing" : "ok" };
  });
}

/* Eligibility is carried per parcel ("el"). An older export lacks it; there, a parcel
 * with any standardised value passed the gate, since only eligible parcels are fitted. */
function isEligible(p) {
  if (p.el !== undefined && p.el !== null) return p.el === 1;
  return state.meta.indicators.some((i) => p[i.name] !== null && p[i.name] !== undefined);
}

function classOf(p) {
  const row = state.byId.get(p.rid);
  if (row) return row.cls;
  return isEligible(p) ? "unscored" : "none";
}

/* ---------- map ---------- */

let map = null;

function paintExpressions() {
  const s = getComputedStyle(document.documentElement);
  const v = (name) => s.getPropertyValue(name).trim();
  const colour = ["match", ["get", "cls"],
    "high", v("--hi"),
    "medium", v("--md"),
    "low", v("--lo"),
    v("--none")];
  const outline = ["match", ["get", "cls"], "unscored", v("--muted"), colour];
  return { colour, outline, line: v("--fg"), halo: v("--bg") };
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
          cls: classOf(f.properties),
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
      sources: {
        base: {
          type: "raster", tiles: [base.tiles], tileSize: 256, maxzoom: BASEMAP_MAX_ZOOM,
          attribution: base.attribution,
        },
      },
      layers: [{ id: "base", type: "raster", source: "base" }],
    },
    bounds: [[state.meta.bounds[0], state.meta.bounds[1]], [state.meta.bounds[2], state.meta.bounds[3]]],
    fitBoundsOptions: { padding: 24 },
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: "imperial" }), "bottom-right");

  map.on("load", () => {
    const { colour, outline, line, halo } = paintExpressions();
    map.addSource("parcels", { type: "geojson", data: featureCollection() });
    map.addLayer({
      id: "parcel-fill", type: "fill", source: "parcels",
      paint: {
        "fill-color": colour,
        "fill-opacity": ["match", ["get", "cls"], "none", 0.28, "unscored", 0.06, 0.72],
      },
    });
    map.addLayer({
      id: "parcel-line", type: "line", source: "parcels",
      paint: {
        "line-color": outline,
        "line-width": ["match", ["get", "cls"], "unscored", 1, 0.4],
      },
    });
    // The selection is drawn last, as a halo plus outline, so neighbours cannot cover it.
    map.addLayer({
      id: "parcel-selected-halo", type: "line", source: "parcels",
      filter: ["==", ["get", "sel"], 1],
      paint: { "line-color": halo, "line-width": 7, "line-opacity": 0.75 },
    });
    map.addLayer({
      id: "parcel-selected", type: "line", source: "parcels",
      filter: ["==", ["get", "sel"], 1],
      paint: { "line-color": line, "line-width": 3 },
    });
    // One handler: a parcel selects it, empty map clears the selection.
    map.on("click", (e) => {
      const hit = map.queryRenderedFeatures(e.point, { layers: ["parcel-fill"] });
      select(hit.length ? hit[0].properties.rid : null);
    });
    map.on("mouseenter", "parcel-fill", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "parcel-fill", () => { map.getCanvas().style.cursor = ""; });
  });
}

function refreshMap() {
  if (!map || !map.getSource("parcels")) return;
  const { colour, outline, line, halo } = paintExpressions();
  map.getSource("parcels").setData(featureCollection());
  map.setPaintProperty("parcel-fill", "fill-color", colour);
  map.setPaintProperty("parcel-line", "line-color", outline);
  map.setPaintProperty("parcel-selected-halo", "line-color", halo);
  map.setPaintProperty("parcel-selected", "line-color", line);
}

function swapBasemap() {
  const base = BASEMAPS[state.theme];
  const src = map.getSource("base");
  if (src && src.setTiles) {
    src.setTiles([base.tiles]);
    refreshMap();
  }
}

function boundsOf(geometry) {
  let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
  const walk = (c) => {
    if (typeof c[0] === "number") {
      minx = Math.min(minx, c[0]); maxx = Math.max(maxx, c[0]);
      miny = Math.min(miny, c[1]); maxy = Math.max(maxy, c[1]);
    } else c.forEach(walk);
  };
  walk(geometry.coordinates);
  return [[minx, miny], [maxx, maxy]];
}

function flyTo(rid) {
  const feature = state.features.get(rid);
  if (!map || !feature || !map.fitBounds) return;
  const still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const box = map.getContainer();
  // Padding keeps the neighbours in view; the zoom cap stops a small lot filling the map.
  map.fitBounds(boundsOf(feature.geometry), {
    padding: Math.min(160, Math.round(Math.min(box.clientWidth, box.clientHeight) / 4)),
    maxZoom: BASEMAP_MAX_ZOOM,
    duration: still ? 0 : 700,
  });
}

/* ---------- panels ---------- */

function renderPresets() {
  const box = $("#presets");
  box.innerHTML = "";
  presetList().forEach((preset, index) => {
    const btn = document.createElement("button");
    btn.className = "preset";
    btn.type = "button";
    btn.dataset.index = String(index);
    btn.textContent = preset.label;
    btn.addEventListener("click", () => {
      applyPreset(index);
      recompute();
    });
    box.appendChild(btn);
  });
}

function updatePresets() {
  const custom = isCustom();
  const base = presetList()[state.preset];
  document.querySelectorAll("#presets .preset").forEach((btn) => {
    const active = Number(btn.dataset.index) === state.preset;
    btn.setAttribute("aria-pressed", active && !custom ? "true" : "false");
    btn.classList.toggle("from", active && custom);
  });
  $("#custom-tag").hidden = !custom;

  // Name what the active preset asks for that this area cannot supply.
  const missing = (state.meta.unavailable || state.meta.measured_only || [])
    .filter((i) => presetWeight(base, i.name) > 0).map((i) => i.label);
  const gap = missing.length
    ? ` ${missing.join(" and ")} ${missing.length > 1 ? "have" : "has"} no values in this area, so ` +
      `${missing.length > 1 ? "they are" : "it is"} left out here.`
    : "";
  $("#preset-note").textContent = custom
    ? `Custom weights, changed from ${base.label}.`
    : `${base.description || ""}${gap}`.trim();

  const reset = $("#reset");
  reset.hidden = !custom;
  reset.textContent = `Reset to ${base.label}`;
}

function renderWeights() {
  const box = $("#weights");
  box.innerHTML = "";
  for (const ind of state.meta.indicators) {
    const wrap = document.createElement("div");
    wrap.className = "w";
    wrap.dataset.name = ind.name;
    wrap.innerHTML =
      `<div class="w-head"><label for="w-${ind.name}">${esc(ind.label)}</label>` +
      `<span class="mono share"></span></div>` +
      `<input id="w-${ind.name}" type="range" min="0" max="3" step="0.25" value="${state.weights[ind.name]}">` +
      `<p class="w-note">${esc(ind.description)}</p>`;
    wrap.querySelector("input").addEventListener("input", (e) => {
      state.weights[ind.name] = parseFloat(e.target.value);
      recompute();
    });
    box.appendChild(wrap);
  }
}

/* Update the sliders in place: rebuilding them mid-drag would drop the pointer. */
function updateWeights() {
  const total = totalWeight();
  document.querySelectorAll("#weights .w").forEach((wrap) => {
    const name = wrap.dataset.name;
    const w = state.weights[name];
    const input = wrap.querySelector("input");
    if (parseFloat(input.value) !== w) input.value = String(w);
    wrap.classList.toggle("off", !(w > 0));
    wrap.querySelector(".share").textContent =
      w > 0 && total > 0 ? `${Math.round((w / total) * 100)}%` : "off";
  });
}

function renderSummary() {
  const m = state.meta;
  const total = m.indicators.length + (m.unavailable || m.measured_only || []).length;
  const weighted = m.indicators.filter((i) => state.weights[i.name] > 0).length;
  const eligible = m.eligible ?? m.scorable;
  const parts = [
    `${m.parcels.toLocaleString()} parcels`,
    `${eligible.toLocaleString()} past the eligibility gate`,
  ];
  if (m.method) parts.push(`${METHOD_LABELS[m.method] || m.method} standardisation`);
  parts.push(`${weighted} of ${total} indicators weighted`);
  parts.push(isCustom() ? "custom weights" : presetList()[state.preset].label);
  $("#summary").textContent = parts.join(" · ");
}

function renderCounts() {
  const tally = { high: 0, medium: 0, low: 0 };
  state.scored.forEach((r) => { tally[r.cls] += 1; });
  $("#c-high").textContent = tally.high.toLocaleString();
  $("#c-med").textContent = tally.medium.toLocaleString();
  $("#c-low").textContent = tally.low.toLocaleString();

  let unscored = 0;
  for (const f of state.data.features) {
    if (!state.byId.has(f.properties.rid) && isEligible(f.properties)) unscored += 1;
  }
  const key = $("#legend-unscored");
  key.hidden = unscored === 0;
  key.title = `${unscored.toLocaleString()} eligible parcels have no measured indicator with weight at these settings`;

  const excluded = $("#legend-excluded");
  const areaExcluded = Number(state.meta.excluded_by_area || 0);
  const habitatExcluded = Number(state.meta.excluded_by_habitat || 0);
  const rules = state.meta.eligibility_rules || {};
  const minAcres = Number(rules.min_acres || 0);
  const habitatPct = Math.round(Number(rules.min_natural_habitat_ratio || 0) * 100);
  excluded.textContent = `Not scored by eligibility: ${areaExcluded.toLocaleString()} below ${minAcres} acres · ` +
    `${habitatExcluded.toLocaleString()} below ${habitatPct}% natural cover + wetland`;
  excluded.hidden = areaExcluded + habitatExcluded === 0;
}

function rankRow(row) {
  const on = state.selected === row.rid;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = on ? "row on" : "row";
  btn.dataset.rid = String(row.rid);
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.innerHTML =
    `<span class="bar" style="background:var(--${clsVar(row.cls)})"></span>` +
    `<span class="n mono">${row.rank}</span>` +
    `<span class="id mono">${esc(row.id)}</span>` +
    `<span class="ac">${int(row.p.parcel_area_acres)} ac</span>` +
    `<span class="sc mono">${fmt3(row.score)}</span>`;
  btn.addEventListener("click", () => select(on ? null : row.rid));
  return btn;
}

function renderRank() {
  const box = $("#rank");
  box.innerHTML = "";
  const top = state.scored.slice(0, TOP_N);
  top.forEach((row) => box.appendChild(rankRow(row)));

  // A selection below the cut is shown after it, so its row is always in the list.
  const sel = state.selected !== null ? state.byId.get(state.selected) : null;
  if (sel && sel.rank > TOP_N) {
    const gap = document.createElement("div");
    gap.className = "gap";
    gap.textContent = `Selected, rank ${sel.rank.toLocaleString()}`;
    box.appendChild(gap);
    box.appendChild(rankRow(sel));
  }
  $("#rank-lede").textContent =
    `${Math.min(TOP_N, state.scored.length)} highest of ${state.scored.length.toLocaleString()} scored. ` +
    `Click a parcel here or on the map.`;
}

/* Scroll the list itself, never the page, so the selected row is visible. */
function revealSelectedRow() {
  const box = $("#rank");
  const row = box.querySelector(".row.on");
  if (!row) return;
  // .rank is position:relative, so offsetTop is already measured from the list's top.
  const top = row.offsetTop;
  const bottom = top + row.offsetHeight;
  if (top < box.scrollTop) box.scrollTop = top - 4;
  else if (bottom > box.scrollTop + box.clientHeight) box.scrollTop = bottom - box.clientHeight + 4;
}

function factsFor(p, coverage) {
  const facts = [];
  if (p.parcel_area_acres != null) facts.push(["Area", `${p.parcel_area_acres.toLocaleString(undefined, { maximumFractionDigits: 1 })} ac`]);
  if (p.lc_natural_ratio != null) facts.push(["Natural cover", `${Math.round(p.lc_natural_ratio * 100)}%`]);
  if (p.lc_wetland_ratio != null) facts.push(["Wetland", `${Math.round(p.lc_wetland_ratio * 100)}%`]);
  if (p.distance_to_protected_m != null) facts.push(["To conserved land", `${int(p.distance_to_protected_m)} m`]);
  if (p.protected_overlap_ratio != null && p.protected_overlap_ratio > 0) facts.push(["Already conserved", `${Math.round(p.protected_overlap_ratio * 100)}%`]);
  if (p.land_value_per_acre != null) facts.push(["Land value", `$${int(p.land_value_per_acre)}/ac`]);
  if (coverage != null) facts.push(["Weight coverage", `${Math.round(coverage * 100)}%`]);
  return `<dl class="facts">${facts.map(([k, v]) => `<dt>${k}</dt><dd class="mono">${v}</dd>`).join("")}</dl>`;
}

function contributionTable(row) {
  const parts = contributions(row);
  const peak = Math.max(...parts.map((p) => p.value || 0), 0.0001);
  const rows = parts.map((p) => {
    const pct = p.value === null ? 0 : Math.max(2, Math.round((p.value / peak) * 100));
    const shown = p.status === "off" ? "off" : p.status === "missing" ? "n/m" : fmt3(p.value);
    const title = p.status === "off" ? "weight 0" : p.status === "missing" ? "not measured on this parcel" : "";
    return `<tr class="${p.status}"><td>${esc(p.label)}</td>` +
      `<td style="width:92px"><div class="track"><div class="fillbar" style="width:${pct}%"></div></div></td>` +
      `<td class="num mono" title="${title}">${shown}</td></tr>`;
  }).join("");
  return `<table><tbody>${rows}` +
    `<tr class="tot"><td>Priority score</td><td></td><td class="num mono">${fmt3(row.score)}</td></tr>` +
    `</tbody></table>`;
}

function renderSelected() {
  const panel = $("#selected");
  const feature = state.selected !== null ? state.features.get(state.selected) : null;
  if (!feature) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  const p = feature.properties;
  const row = state.byId.get(p.rid);
  let head;
  let body;
  if (row) {
    head =
      `<span class="chip" style="--c:var(--${clsVar(row.cls)})">${CLASS_LABELS[row.cls]}</span>` +
      `<span class="rankof">Rank <b class="mono">${row.rank.toLocaleString()}</b> of ${state.scored.length.toLocaleString()}</span>` +
      `<span class="big mono">${fmt3(row.score)}</span>`;
    body = contributionTable(row) + factsFor(p, row.coverage);
  } else if (isEligible(p)) {
    head = `<span class="chip" style="--c:var(--muted)">Not scored</span>`;
    body = `<p class="why">Eligible, but none of the indicators measured on this parcel carries weight at these settings.</p>` +
      factsFor(p, null);
  } else {
    head = `<span class="chip" style="--c:var(--none)">Failed eligibility</span>`;
    body = `<p class="why">Not ranked: this parcel did not pass the eligibility gate (fully conserved already, an excluded use code, or below the area floor).</p>` +
      factsFor(p, null);
  }
  $("#sel-id").textContent = p.id ?? `row ${p.rid}`;
  $("#sel-head").innerHTML = head;
  $("#sel-body").innerHTML = body;
}

function select(id, { fly = true } = {}) {
  state.selected = id;
  renderSelected();
  renderRank();
  refreshMap();
  if (id !== null) {
    revealSelectedRow();
    if (fly) flyTo(id);
  }
}

function recompute() {
  scoreAll();
  updateWeights();
  updatePresets();
  renderSummary();
  renderCounts();
  renderSelected();
  renderRank();
  revealSelectedRow();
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
  state.features = new Map(payload.features.map((f) => [f.properties.rid, f]));

  // Start from the preset the pipeline ran with; the run's own weights are that preset's.
  const run = state.meta.scoring_preset || null;
  const start = presetList().findIndex((p) => (p.name || null) === run);
  state.preset = start >= 0 ? start : 0;
  state.meta.indicators.forEach((i) => { state.weights[i.name] = i.weight; });

  $("#region").textContent = state.meta.region.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  const unavailable = state.meta.unavailable || state.meta.measured_only || [];
  if (unavailable.length) {
    const many = unavailable.length > 1;
    $("#measured").textContent =
      `${unavailable.map((i) => i.label).join(" and ")} ${many ? "have" : "has"} no values in this ` +
      `area, so ${many ? "they are" : "it is"} not offered as ${many ? "weights" : "a weight"}. ` +
      `The indicator set is not settled.`;
  } else {
    $("#measured").remove();
  }

  $("#theme").addEventListener("click", () => setTheme(state.theme === "dark" ? "light" : "dark"));
  $("#reset").addEventListener("click", () => {
    applyPreset(state.preset);
    recompute();
  });
  $("#clear").addEventListener("click", () => select(null));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.selected !== null) select(null);
  });

  renderPresets();
  renderWeights();
  recompute();
  buildMap();
}

/* Run in the browser; export the scoring for a Node check that it still agrees
 * with scoring.py. See tests/test_viewer.py. */
if (typeof document !== "undefined") {
  boot();
}
if (typeof module !== "undefined" && module.exports) {
  module.exports = { state, scoreAll, contributions, totalWeight, presetList, applyPreset };
}
