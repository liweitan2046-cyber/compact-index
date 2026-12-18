/* Builds the frozen M0 policy baseline used by tools/checker_regression.js.
 *
 * Source: the archived M0 evidence matrix (.tmp/v2/M0/checker/matrix-15606.jsonl,
 * 2026-12-17, commit ddcfc3a) — independent of any later checker.js candidate.
 * Output TSV columns:
 *   key  type  text_sha16(verdict|copy|note)  links_sha16(links)  link_count  primary_href
 *
 * Usage: node tools/make_checker_baseline.js <matrix.jsonl> <out.tsv> [meta.json]
 */
"use strict";
const fs = require("fs");
const crypto = require("crypto");

const src = process.argv[2];
const out = process.argv[3];
const metaPath = process.argv[4];
if (!src || !out) {
  console.error("Usage: node tools/make_checker_baseline.js <matrix.jsonl> <out.tsv> [meta.json]");
  process.exit(2);
}
function sha16(str) {
  return crypto.createHash("sha256").update(str, "utf8").digest("hex").slice(0, 16);
}
const lines = fs.readFileSync(src, "utf8").split(/\r?\n/).filter((l) => l.trim());
const rows = ["key\ttype\ttext_sha16\tlinks_sha16\tlink_count\tprimary_href"];
const seen = new Set();
const counts = { yes: 0, no: 0, "not-yet": 0, same_state: 0 };
let sameState = 0;
let cross = 0;
for (const line of lines) {
  const r = JSON.parse(line);
  const key = `${r.compact}:${r.home}>${r.target}`;
  if (seen.has(key)) { console.error("duplicate key " + key); process.exit(2); }
  seen.add(key);
  counts[r.type] = (counts[r.type] || 0) + 1;
  if (r.home === r.target) sameState++; else cross++;
  const links = (r.links || []).map((l) => ({ label: String(l.label), href: String(l.href) }));
  const text = JSON.stringify({ verdict: r.verdict, copy: r.copy, note: r.note || "" });
  const primary = links.length ? links[0].href : "";
  rows.push([key, r.type, sha16(text), sha16(JSON.stringify(links)), String(links.length), primary].join("\t"));
}
if (rows.length - 1 !== 15606) {
  console.error("unexpected baseline size " + (rows.length - 1));
  process.exit(2);
}
fs.writeFileSync(out, rows.join("\n") + "\n", "utf8");
const meta = {
  source: "archived M0 evidence matrix (matrix-15606.jsonl, 2026-12-17, commit ddcfc3a)",
  cases: rows.length - 1,
  same_state: sameState,
  cross_state: cross,
  type_counts: counts,
  unique_keys: seen.size,
  baseline_sha256: crypto.createHash("sha256").update(fs.readFileSync(out)).digest("hex")
};
if (metaPath) fs.writeFileSync(metaPath, JSON.stringify(meta, null, 2) + "\n", "utf8");
console.log(JSON.stringify(meta));
