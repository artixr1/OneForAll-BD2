// Offline validation of profile13 against 2.41.13 Il2CppDumper metadata + ELF bytes
const fs = require("fs");
const { loadElf, readAt } = require("./elfbytes.js");
const so13 = loadElf("D:/bd2-re/official-2.41.13/x/libs/lib/arm64-v8a/libil2cpp.so");
const t13 = JSON.parse(fs.readFileSync("D:/bd2-re/official-2.41.13/x/out/dump.json", "utf8"));
const p = JSON.parse(fs.readFileSync("D:/bd2-re/local-android/build13/profile13.json", "utf8"));
const obf = (s) => s.replace(/[^\x20-\x7e]+/g, "~");
const normal = (name) => name.replaceAll("+", "/").replace(/^GachaTradeUI[.]/, "GachaTradeUI/").replace(/`\d+(?=<)/g, "");
const alias = { "void": "System.Void", "bool": "System.Boolean", "byte": "System.Byte", "sbyte": "System.SByte", "short": "System.Int16", "ushort": "System.UInt16", "int": "System.Int32", "uint": "System.UInt32", "long": "System.Int64", "ulong": "System.UInt64", "float": "System.Single", "double": "System.Double", "char": "System.Char", "string": "System.String", "object": "System.Object", "decimal": "System.Decimal" };
// full type name from dump type
const typeFull = (t) => {
  if (!t.name.includes(".")) return (t.ns ? t.ns + "." : "") + t.name;
  const outer = t.name.split(".")[0];
  const rest = t.name.slice(outer.length + 1).replaceAll(".", "/");
  let ns = t.ns;
  if (!ns) { const cand = t13.find(x => !x.name.includes(".") && x.name === outer); if (cand) ns = cand.ns; }
  return (ns ? ns + "." : "") + outer + "/" + rest;
};
// build lookup of types by full name
const typeByName = new Map();
for (const t of t13) typeByName.set(typeFull(t), t);
const byRva = new Map();
for (const t of t13) for (const m of t.methods) if (m.rva != null) byRva.set(m.rva, { t, m });

function dumpParamType(pstr) {
  let d = pstr.replace(/\s*=\s*.*$/, "").trim();
  d = d.replace(/^(out|ref|in|params)\s+/, "");
  let depth = 0, cut = -1;
  for (let k = 0; k < d.length; k++) { const ch = d[k]; if (ch === "<" || ch === "[") depth++; else if (ch === ">" || ch === "]") depth--; else if (ch === " " && depth === 0) cut = k; }
  if (cut >= 0) d = d.slice(0, cut).trim();
  return d;
}
// convert dump C# type to runtime-like compare key: replace aliases, add System. arity for known generics? keep skeleton compare with profile
function normalizeDumpType(d) {
  // replace aliases (whole tokens)
  d = d.replace(/\b(void|bool|byte|sbyte|short|ushort|int|uint|long|ulong|float|double|char|string|object|decimal)\b/g, (m) => alias[m]);
  // "System.Action<X>" in dump vs "System.Action`1<X>" in profile: strip `N for comparison
  return d.replace(/`\d+/g, "").replace(/\s+/g, "");
}
function normalizeProfileType(p) {
  return p.replace(/`\d+/g, "").replace(/\s+/g, "").replace(/[^\x20-\x7e]+/g, "~");
}
let errors = 0, okCount = 0;
for (const [key, spec] of Object.entries(p.methods)) {
  const owner = typeByName.get(spec.class);
  if (!owner) {
    // try fuzzy: obf skeleton match
    const cands = [...typeByName.keys()].filter(n => obf(n) === obf(spec.class));
    console.log("FAIL class not found", key, obf(spec.class), "cands:", cands.length);
    errors++; continue;
  }
  const matches = owner.methods.filter(m => m.name === spec.name && m.params.length === spec.parameters.length && m.rva === spec.rva && m.static === spec.static && m.params.every((pp, i) => normalizeDumpType(dumpParamType(pp)) === normalizeProfileType(spec.parameters[i])));
  if (matches.length !== 1) {
    const near = owner.methods.filter(m => m.name === spec.name || m.rva === spec.rva);
    console.log("FAIL method lookup", key, "name=" + JSON.stringify(spec.name).slice(0, 20), "rva=" + spec.rva, "matches=" + matches.length, "near=" + near.map(m => ({ rva: m.rva, name: m.name.slice(0, 12), static: m.static, params: m.params.map(x => normalizeDumpType(dumpParamType(x))) })).map(x => JSON.stringify(x)).join(" | "), "wantParams=" + JSON.stringify(spec.parameters.map(normalizeProfileType)));
    errors++; continue;
  }
  const m = matches[0];
  const eb = readAt(so13, m.rva, spec.entry_bytes.length / 2).toString("hex");
  if (eb !== spec.entry_bytes) { console.log("FAIL entry bytes", key, eb, spec.entry_bytes); errors++; continue; }
  okCount++;
}
console.log("methods validated:", okCount, "/", Object.keys(p.methods).length, "errors:", errors);
// guards
let gerr = 0;
for (const g of p.native_guards) {
  const got = readAt(so13, g.rva, g.bytes.length / 2).toString("hex");
  if (got !== g.bytes) { console.log("FAIL guard", g.label, g.rva, got, g.bytes); gerr++; }
}
console.log("guards validated:", p.native_guards.length - gerr, "/", p.native_guards.length);
// field deck
const fd = p.field_deck_readiness;
const cacheT = typeByName.get(fd.cache.class);
console.log("cache class:", !!cacheT, cacheT ? cacheT.fields.map(f => f.raw.slice(0, 80)) : "");
if (cacheT) {
  const fi = cacheT.fields.findIndex(f => (f.raw || "").includes(" " + fd.cache.field + ";"));
  console.log("cache field idx:", fi, fi >= 0 ? cacheT.fields[fi].raw : "");
}
for (const it of fd.iterators) {
  const t = typeByName.get(it.method.class);
  const m = t && t.methods.find(x => x.name === "MoveNext" && x.rva === it.method.rva);
  const eb = m ? readAt(so13, m.rva, it.method.entry_bytes.length / 2).toString("hex") : null;
  console.log("iterator:", !!t, !!m, m && (m.rva + " " + (eb === it.method.entry_bytes ? "ebOK" : "ebBAD " + eb)));
  if (t) console.log("   fields:", t.fields.map(f => f.raw.slice(0, 60)).join(" | "));
}
// ruler/price/prc
const rulerT = typeByName.get(p.ruler.class), priceT = typeByName.get(p.price.class), prcT = typeByName.get(p.purchase_result_class);
console.log("ruler class ok:", !!rulerT, "price_field:", rulerT && rulerT.fields.some(f => (f.raw || "").includes(" " + p.ruler.price_field + ";")));
console.log("price class ok:", !!priceT, "init:", priceT && priceT.methods.some(m => m.name === p.price.initialize && m.params.length === 0));
console.log("prc class ok:", !!prcT, prcT && prcT.fields.length + " fields/" + prcT.methods.length + " methods");
console.log("potential guard bytes:", readAt(so13, 114453076, 8).toString("hex"));
console.log("rpc call bytes:", readAt(so13, 79341536, 8).toString("hex"));
