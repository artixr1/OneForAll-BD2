// Build 2.41.13 profile from 2.41.12 profile + dump alignment
const fs = require("fs");
const { loadElf, readAt } = require("./elfbytes.js");
const so12 = loadElf("D:/bd2-re/apk/x/lib/arm64-v8a/libil2cpp.so");
const so13 = loadElf("D:/bd2-re/official-2.41.13/x/libs/lib/arm64-v8a/libil2cpp.so");
const t12 = JSON.parse(fs.readFileSync("D:/bd2-re/apk/x/out/dump.json", "utf8"));
const t13 = JSON.parse(fs.readFileSync("D:/bd2-re/official-2.41.13/x/out/dump.json", "utf8"));
const cfg12 = JSON.parse(fs.readFileSync("D:/bd2-re/local-android/build/config-profile.json", "utf8"));
const p = JSON.parse(JSON.stringify(cfg12.profile));
const align = JSON.parse(fs.readFileSync("D:/bd2-re/tools/align-results.json", "utf8"));

const nonAsciiRuns = (s) => s.match(/[^\x20-\x7e]+/g) || [];
const obf = (s) => s.replace(/[^\x20-\x7e]+/g, "~");
const byRva = (ts) => { const m = new Map(); ts.forEach((t, ti) => t.methods.forEach((x, mi) => { if (x.rva != null) m.set(x.rva, { t, x, ti, mi }); })); return m; };
const m12 = byRva(t12), m13 = byRva(t13);
const fullName = (t, hint) => {
  if (!t.name.includes(".")) return (t.ns ? t.ns + "." : "") + t.name;
  const outer = t.name.split(".")[0];
  const rest = t.name.slice(outer.length + 1).replaceAll(".", "/");
  const cands = new Set();
  if (t.ns) cands.add(t.ns);
  for (const x of t13) if (!x.name.includes(".") && x.name === outer) cands.add(x.ns);
  const mk = (ns) => (ns ? ns + "." : "") + outer + "/" + rest;
  if (hint) { for (const ns of cands) if (obf(mk(ns)) === obf(hint)) return mk(ns); }
  return mk([...cands][0] || "");
};
const fail = (msg) => { console.error("FAIL: " + msg); process.exitCode = 1; throw new Error(msg); };

const newMethods = {};
for (const [key, spec12] of Object.entries(p.methods)) {
  const a = align[key];
  if (!a || !a.rva13) fail("no alignment for " + key);
  const h12 = m12.get(spec12.rva), h13 = m13.get(a.rva13);
  if (!h12 || h12.x.rva !== spec12.rva) fail("12 rva mismatch " + key);
  if (!h13) fail("13 method not found at rva " + a.rva13 + " for " + key);
  if (h13.x.rva !== a.rva13) fail("13 rva mismatch " + key);
  if (h13.x.static !== spec12.static) fail("static mismatch " + key);
  // class name
  const cls13 = fullName(h13.t, spec12.class);
  if (obf(cls13) !== obf(spec12.class)) fail("class skeleton mismatch " + key + ": " + obf(cls13) + " vs " + obf(spec12.class));
  // method name
  let name13;
  if (nonAsciiRuns(spec12.name).length) name13 = h13.x.name; else { if (h13.x.name !== spec12.name) fail("name mismatch " + key + ": " + h13.x.name); name13 = spec12.name; }
  // parameters
  const params13 = [];
  if (h13.x.params.length !== spec12.parameters.length) fail("param count mismatch " + key + ": " + h13.x.params.length + " vs " + spec12.parameters.length);
  for (let i = 0; i < spec12.parameters.length; i++) {
    const p12 = spec12.parameters[i], d13raw = h13.x.params[i];
    let d13 = d13raw.replace(/\s*=\s*.*$/, "").trim();
    d13 = d13.replace(/^(out|ref|in|params)\s+/, "");
    // find last top-level space -> param name
    let depth = 0, cut = -1;
    for (let k = 0; k < d13.length; k++) { const ch = d13[k]; if (ch === "<" || ch === "[" ) depth++; else if (ch === ">" || ch === "]") depth--; else if (ch === " " && depth === 0) cut = k; }
    if (cut >= 0) d13 = d13.slice(0, cut).trim();
    const r13 = nonAsciiRuns(d13), r12 = nonAsciiRuns(p12);
    if (r12.length !== r13.length) fail("param obf run count mismatch " + key + "[" + i + "]: " + JSON.stringify(p12) + " vs " + JSON.stringify(d13));
    let out = p12; let idx = 0;
    out = p12.replace(/[^\x20-\x7e]+/g, () => r13[idx++]);
    params13.push(out);
  }
  // entry bytes from 13 so
  const len = spec12.entry_bytes.length / 2;
  const b12 = readAt(so12, spec12.rva, len).toString("hex");
  if (b12 !== spec12.entry_bytes) fail("12 entry bytes mismatch " + key);
  const eb13 = readAt(so13, a.rva13, len).toString("hex");
  newMethods[key] = { assembly: spec12.assembly, class: cls13, name: name13, parameters: params13, static: h13.x.static, rva: a.rva13, entry_bytes: eb13 };
  // sanity: parameter names in 13 dump shouldn't be obfuscated differently... print changed params
  if (JSON.stringify(params13) !== JSON.stringify(spec12.parameters)) console.log("params changed", key, JSON.stringify(spec12.parameters), "->", JSON.stringify(params13));
}
console.log("methods mapped:", Object.keys(newMethods).length);
p.methods = newMethods;

// special rva / anchors
const newMethodRvaByOld = {};
for (const [key, spec12] of Object.entries(cfg12.profile.methods)) newMethodRvaByOld[spec12.rva] = newMethods[key].rva;

// native guards
const special = {
  "potential-pointer-check": { rva: 114453076 },
  "game-rpc-send-call": { rva: 79341536 },
};
const newGuards = [];
for (const g of p.native_guards) {
  const len = g.bytes.length / 2;
  let rva13;
  if (special[g.label]) rva13 = special[g.label].rva;
  else if (newMethodRvaByOld[g.rva] !== undefined) rva13 = newMethodRvaByOld[g.rva];
  else fail("unmapped guard " + g.label + " rva " + g.rva);
  const bytes13 = readAt(so13, rva13, len).toString("hex");
  newGuards.push({ label: g.label, rva: rva13, bytes: bytes13 });
  if (bytes13 !== g.bytes) console.log("guard bytes changed", g.label, g.bytes, "->", bytes13);
}
p.native_guards = newGuards;
// verify potential pointer pattern
const ppb = readAt(so13, 114453076, 8);
if (ppb.readUInt32LE(0) !== 0xf9402108 || ((ppb.readUInt32LE(4) & 0xff00001f) >>> 0) !== 0xb4000008) fail("potential guard pattern mismatch");
p.potential_guard = { rva: 114453080, count_offset: 24 };

// price / ruler / purchase_result_class
const h12_priceAdd = m12.get(cfg12.profile.methods.priceAdd.rva);
const h13_priceAdd = m13.get(newMethods.priceAdd.rva);
p.price.class = fullName(h13_priceAdd.t);
const pi12idx = h12_priceAdd.t.methods.findIndex(x => x.name === cfg12.profile.price.initialize);
if (pi12idx < 0) fail("price.initialize not found in 12");
const pi13 = h13_priceAdd.t.methods[pi12idx];
if (!pi13 || pi13.rva == null || pi13.params.length !== 0 || pi13.ret !== "void") fail("price.initialize 13 map failed");
p.price.initialize = pi13.name;

const h12_cat = m12.get(cfg12.profile.methods.catalog.rva);
const h13_cat = m13.get(newMethods.catalog.rva);
p.ruler.class = fullName(h13_cat.t);
const rfIdx = h12_cat.t.fields.findIndex(f => (f.raw || "").includes(" " + cfg12.profile.ruler.price_field + ";"));
if (rfIdx < 0) fail("ruler field not found in 12");
const rf13 = h13_cat.t.fields[rfIdx];
if (!rf13 || !(rf13.raw || "").includes(" " + p.price.class + " ")) fail("ruler field 13 type mismatch: " + (rf13 && rf13.raw) + " expected price class " + p.price.class);
p.ruler.price_field = rf13.raw.match(/\s([^\s;]+);/)[1];

const pur13 = m13.get(newMethods.purchase.rva).x;
const prc13 = /Action<([^>]+)>/.exec(pur13.params[1])[1];
const prc12 = t12.find(t => t.name === cfg12.profile.purchase_result_class);
const prc13t = t13.find(t => t.name === prc13);
if (!prc13 || !prc13t) fail("purchase_result_class 13 not found");
if (prc12.fields.length !== prc13t.fields.length || prc12.methods.length !== prc13t.methods.length) fail("purchase_result_class structure mismatch");
p.purchase_result_class = prc13;

// game hosts / network range / return sites
p.game_hosts = [];
p.network_range = [79294416, 79346916];
p.game_request_return_sites = [79341540];

// battle_instance_field
const bif12 = cfg12.profile.battle_instance_field;
const enemy12 = t12.find(t => t.fields.some(f => (f.raw || "").includes(bif12)));
const bifIdx = enemy12.fields.findIndex(f => (f.raw || "").includes(bif12));
const enemy13 = t13.find(t => t.ns === enemy12.ns && t.name === enemy12.name);
if (enemy13 && enemy13.fields[bifIdx]) p.battle_instance_field = enemy13.fields[bifIdx].raw.match(/\s([^\s;]+);/)[1]; else fail("battle_instance_field map failed");

// field deck readiness
const fd = cfg12.profile.field_deck_readiness;
const cache12t = t12.find(t => t.name === fd.cache.class);
if (!cache12t) fail("cache12 not found");
const cfIdx = cache12t.fields.findIndex(f => (f.raw || "").includes(" " + fd.cache.field + ";"));
if (cfIdx < 0) fail("cache field not found in 12");
console.log("cache12:", obf(fd.cache.class), "idx", cache12t.idx, "f=" + cache12t.fields.length, "m=" + cache12t.methods.length, "field idx", cfIdx, cache12t.fields[cfIdx].raw);
const cacheCands13 = t13.filter(t => {
  if (t.fields.length !== cache12t.fields.length || t.methods.length !== cache12t.methods.length) return false;
  const f = t.fields[cfIdx]; if (!f) return false;
  const ftype = (f.raw || "").replace(/^.*?\s([^\s]+(?:\s*<[^;]*>)?)\s+[^\s;]+;.*$/, "$1");
  return ftype.includes("FieldDeckDBInfo");
});
console.log("cache13 candidates:", cacheCands13.map(t => obf(t.name) + " idx=" + t.idx + " field=" + t.fields[cfIdx].raw.slice(0, 90)));
// also search more broadly
const cacheWide = t13.filter(t => t.fields.some(f => (f.raw || "").includes("FieldDeckDBInfo") && /List|IList|Dictionary/.test(f.raw || "")));
console.log("cacheWide:", cacheWide.map(t => obf(t.name) + " idx=" + t.idx + " f=" + t.fields.length + " m=" + t.methods.length + " :: " + t.fields.filter(f => (f.raw || "").includes("FieldDeckDBInfo")).map(f => f.raw.slice(0, 100)).join(" | ")));
const cache13t = cacheWide.find(t => t.fields.length === cache12t.fields.length && t.methods.length === cache12t.methods.length) || cacheCands13[0];
if (!cache13t) fail("cache13 not found");
p.field_deck_readiness.cache.class = fullName(cache13t);
p.field_deck_readiness.cache.field = cache13t.fields[cfIdx].raw.match(/\s([^\s;]+);/)[1];
console.log("cache13:", p.field_deck_readiness.cache.class, "field", p.field_deck_readiness.cache.field);

// iterators
p.field_deck_readiness.iterators = p.field_deck_readiness.iterators.map(it => {
  const oldRva = it.method.rva;
  const key = oldRva === cfg12.profile.methods.fieldDeckLoad.rva ? "fieldDeckLoad" : "fieldDeckEnter";
  const h13 = m13.get(newMethods[key].rva);
  if (!h13) fail("iterator 13 not found " + key);
  if (h13.x.name !== "MoveNext") fail("iterator name != MoveNext");
  const st = h13.t.fields.some(f => (f.raw || "").includes("<>1__state;")) && h13.t.fields.some(f => (f.raw || "").includes("<>2__current;"));
  if (!st) console.log("WARN iterator fields:", h13.t.fields.map(f => f.raw).join(" | "));
  const eb = readAt(so13, h13.x.rva, it.method.entry_bytes.length / 2).toString("hex");
  return { method: { assembly: it.method.assembly, class: fullName(h13.t), name: "MoveNext", parameters: it.method.parameters, static: it.method.static, rva: h13.x.rva, entry_bytes: eb }, state_field: it.state_field, current_field: it.current_field };
});
console.log("iterators:", JSON.stringify(p.field_deck_readiness.iterators.map(i => ({ cls: i.method.class, rva: i.method.rva, eb: i.method.entry_bytes }))));

// profile meta
p.id = "bd2-2.41.13-241013-arm64";
p.package = "com.neowizgames.game.browndust2";
p.source_package = "com.neowizgames.game.browndust2";
p.version_code = 241013;
p.version_name = "2.41.13";
p.native_sha256 = "7156cb46e73f7edb6b2a00738613b0c71a51bace99e004c69ad61f05daa3f349";
p.metadata_sha256 = "bdbb31ec7df9e72287abe27d58e9365c59bd7b6ca9f81bbe263638d65ea4d5cf";
p.original_signer = "2d89fe51dae0e51ecd5ff50a5404c634d9651a44fcfb817fa1cc912cdf733832";

fs.mkdirSync("D:/bd2-re/local-android/build13", { recursive: true });
fs.writeFileSync("D:/bd2-re/local-android/build13/profile13.json", JSON.stringify(p, null, 1));
console.log("profile13 written.");
