/* Boots the standalone viewer page in a headless DOM, with MapLibre stubbed (it needs
 * WebGL). Proves the data loads and the panels render; it cannot judge the map's looks. */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

// Resolved with require, not a bare ESM import, so it is found the same way the test's
// availability probe looks for it. An ESM import ignores NODE_PATH, so the probe could
// report jsdom present and this script still fail to load it.
const { JSDOM } = createRequire(import.meta.url)("jsdom");

const pagePath = process.argv[2];
const viewerDir = pagePath.replace(/[^/]+$/, "");
const html = readFileSync(pagePath, "utf8");

const calls = { addLayer: [], addSource: [], on: [] };
class FakeMap {
  constructor(opts) { this.opts = opts; calls.ctor = opts; }
  addControl() {} 
  addSource(id, s) { calls.addSource.push(id); this._src = s; }
  addLayer(l) { calls.addLayer.push(l.id); }
  getSource() { return { setData() {}, setTiles() {} }; }
  setPaintProperty() {}
  getCanvas() { return { style: {} }; }
  getContainer() { return { clientWidth: 800, clientHeight: 600 }; }
  getZoom() { return 12; }
  fitBounds(b) { calls.fitBounds = b; }
  queryRenderedFeatures() { return []; }
  on(ev, a, b) { calls.on.push(ev); if (ev === "load") (b || a)(); }
}
const dom = new JSDOM(html, {
  url: "file://" + pagePath,
  runScripts: "outside-only",
  pretendToBeVisual: true,
});
const { window } = dom;
window.maplibregl = { Map: FakeMap, NavigationControl: class {}, ScaleControl: class {} };
global.window = window; global.document = window.document;
global.getComputedStyle = window.getComputedStyle.bind(window);

// The page inlines its data, then loads app.js from the same folder.
const dataScript = [...window.document.querySelectorAll("script")].find(
  (s) => !s.src && s.textContent.includes("FCPM_DATA"));
if (!dataScript) { console.error("FAIL: no inlined FCPM_DATA"); process.exit(1); }
window.eval(dataScript.textContent);
console.log("inlined features:", window.FCPM_DATA.features.length);

window.eval(readFileSync(viewerDir + "app.js", "utf8"));

await new Promise((r) => setTimeout(r, 400));
const d = window.document;
const rows = d.querySelectorAll("#rank .row");
const sliders = d.querySelectorAll("#weights input[type=range]");
console.log("region heading :", d.querySelector("#region").textContent);
console.log("summary        :", d.querySelector("#summary").textContent.slice(0, 90));
console.log("weight sliders :", sliders.length, [...sliders].map((s) => s.id).join(","));
console.log("ranked rows    :", rows.length);
console.log("preset buttons :", d.querySelectorAll("#presets .preset").length);
console.log("counts         :", ["c-high","c-med","c-low"].map((i)=>d.querySelector("#"+i).textContent).join(" / "));
console.log("status removed :", d.querySelector("#status") === null);
console.log("map layers     :", calls.addLayer.join(","), "| source:", calls.addSource.join(","));
console.log("first row text :", rows[0] ? rows[0].textContent.replace(/\s+/g," ").trim() : "(none)");

// Drag a weight and confirm the ranking responds.
const natural = d.querySelector("#w-natural_cover");
natural.value = "3";
natural.dispatchEvent(new window.Event("input"));
await new Promise((r) => setTimeout(r, 200));
const after = d.querySelectorAll("#rank .row")[0].textContent.replace(/\s+/g," ").trim();
console.log("after x3 top   :", after);
const custom = !d.querySelector("#custom-tag").hidden && !d.querySelector("#reset").hidden;
console.log("marked custom  :", custom, "|", d.querySelector("#reset").textContent);

// Each preset button sets the weights back to that preset.
const presetButtons = [...d.querySelectorAll("#presets .preset")];
for (const btn of presetButtons) {
  btn.click();
  console.log("preset         :", btn.textContent, "| custom:", !d.querySelector("#custom-tag").hidden);
}

// Select the fifth row: pinned panel, highlighted row, map asked to fit it.
d.querySelectorAll("#rank .row")[4].click();
const panelShown = !d.querySelector("#selected").hidden;
console.log("selected panel :", panelShown ? "shown" : "hidden",
  "|", d.querySelector("#selected").textContent.replace(/\s+/g, " ").trim().slice(0, 70));
console.log("highlighted row:", d.querySelector("#rank .row.on .n")?.textContent, "| fitBounds:", Boolean(calls.fitBounds));
d.querySelector("#clear").click();
const cleared = d.querySelector("#selected").hidden;
console.log("after clear    :", cleared ? "hidden" : "shown");

const ok = rows.length === 25 && sliders.length === window.FCPM_DATA.metadata.indicators.length
  && d.querySelector("#status") === null && calls.addLayer.includes("parcel-fill")
  && custom && panelShown && cleared && Boolean(calls.fitBounds);
console.log(ok ? "PAGE RENDERS" : "PAGE BROKEN");
process.exit(ok ? 0 : 1);
