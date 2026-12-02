/* Checks the viewer's scoring against the pipeline's own output.
 * Usage: node verify_scoring.mjs <geojson> <expected.json> [weights.json]
 * Without weights.json the export's own run weights are used; with it, those weights
 * (one preset's, say) are applied, exactly as the page's preset buttons do.
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const mod = require("./app.js");

const [, , geojsonPath, expectedPath, weightsPath] = process.argv;
const data = JSON.parse(readFileSync(geojsonPath, "utf8"));
const expected = JSON.parse(readFileSync(expectedPath, "utf8"));

mod.state.data = data;
mod.state.meta = data.metadata;
const chosen = weightsPath ? JSON.parse(readFileSync(weightsPath, "utf8")) : null;
for (const i of data.metadata.indicators) {
  mod.state.weights[i.name] = chosen ? (chosen[i.name] ?? 0) : i.weight;
}
mod.scoreAll();

let worstScore = 0;
let classMismatch = 0;
let missing = 0;
for (const row of mod.state.scored) {
  const want = expected[String(row.rid)];
  if (!want) { missing += 1; continue; }
  worstScore = Math.max(worstScore, Math.abs(row.score - want.score));
  if (row.cls !== want.cls) classMismatch += 1;
}
const counts = { high: 0, medium: 0, low: 0 };
mod.state.scored.forEach((r) => { counts[r.cls] += 1; });

console.log(`viewer scored        : ${mod.state.scored.length}`);
console.log(`pipeline scored      : ${Object.keys(expected).length}`);
console.log(`not found in expected: ${missing}`);
console.log(`max |score diff|     : ${worstScore.toExponential(3)}`);
console.log(`class mismatches     : ${classMismatch}`);
console.log(`counts               : ${JSON.stringify(counts)}`);

const ok = missing === 0 && worstScore < 1e-9 && classMismatch === 0;
console.log(ok ? "AGREES with the pipeline" : "DISAGREES with the pipeline");
process.exit(ok ? 0 : 1);
