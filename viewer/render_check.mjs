/* Boots the standalone viewer page in a headless DOM, with MapLibre stubbed (it needs
 * WebGL). Proves the data loads and the panels render; it cannot judge the map's looks. */
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";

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

const ok = rows.length >= 10 && sliders.length === 4 && d.querySelector("#status") === null
  && calls.addLayer.includes("parcel-fill");
console.log(ok ? "PAGE RENDERS" : "PAGE BROKEN");
process.exit(ok ? 0 : 1);
