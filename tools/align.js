// Align 2.41.12 profile targets to 2.41.13 using dump.json structure
const fs = require("fs");
const t12 = JSON.parse(fs.readFileSync("D:/bd2-re/apk/x/out/dump.json", "utf8"));
const t13 = JSON.parse(fs.readFileSync("D:/bd2-re/official-2.41.13/x/out/dump.json", "utf8"));
const cfg = JSON.parse(fs.readFileSync("D:/bd2-re/local-android/build/config-profile.json", "utf8"));
const p = cfg.profile;
const so12 = fs.readFileSync("D:/bd2-re/apk/x/lib/arm64-v8a/libil2cpp.so");
const so13 = fs.readFileSync("D:/bd2-re/official-2.41.13/x/libs/lib/arm64-v8a/libil2cpp.so");

const isObf = (s) => /[^\x20-\x7e]/.test(s);
const nname = (s) => s.replace(/[^\x20-\x7e]+/g, "~");
function splitParam(p) {
  let s = p.replace(/\s*=\s*.*$/, "").trim();
  let mod = "";
  const mm = /^(out|ref|in)\s+/.exec(s);
  if (mm) { mod = mm[1] + " "; s = s.slice(mm[0].length); }
  const sp = s.lastIndexOf(" ");
  if (sp < 0) return { mod, type: nname(s) };
  return { mod, type: nname(s.slice(0, sp).trim()) };
}
function sig(m) {
  return (m.static ? "S " : "I ") + nname(m.ret) + " (" + m.params.map(x => { const q = splitParam(x); return q.mod + q.type; }).join(",") + ")";
}
function sigFull(m) { return nname(m.name) + "|" + sig(m); }

// index by rva
const m12ByRva = new Map();
t12.forEach((t, ti) => t.methods.forEach((m, mi) => { if (m.rva != null) m12ByRva.set(m.rva, { t, m, ti, mi }); }));
const m13ByRva = new Map();
t13.forEach((t, ti) => t.methods.forEach((m, mi) => { if (m.rva != null) m13ByRva.set(m.rva, { t, m, ti, mi }); }));

function typeScore(a, b) {
  let s = 0;
  if (a.methods.length === b.methods.length) s += 20;
  if (a.fields.length === b.fields.length) s += 15;
  if (a.kind === b.kind) s += 5;
  // method signature sequence compare ignoring names
  const n = Math.min(a.methods.length, b.methods.length);
  for (let i = 0; i < n; i++) if (sig(a.methods[i]) === sig(b.methods[i])) s += 2;
  // named method overlap
  const an = new Set(a.methods.filter(m => !isObf(m.name)).map(m => m.name));
  for (const m of b.methods) if (!isObf(m.name) && an.has(m.name)) s += 4;
  return s;
}
function findType13(a) {
  const ti = t12.indexOf(a);
  const cands = [];
  for (let j = Math.max(0, ti - 25); j <= Math.min(t13.length - 1, ti + 25); j++) cands.push({ j, score: typeScore(a, t13[j]) - Math.abs(j - ti) * 0.05 });
  cands.sort((x, y) => y.score - x.score);
  return cands.slice(0, 4);
}

function findMethod13(key, spec) {
  const h = m12ByRva.get(spec.rva);
  if (!h) return { key, error: "no 12 method at rva " + spec.rva };
  const cands = findType13(h.t);
  const s12 = sig(h.m);
  // exact-name same-signature search over whole dump first
  const sameName = [];
  for (const t of t13) {
    for (let mi = 0; mi < t.methods.length; mi++) {
      const m = t.methods[mi];
      if (m.name === spec.name && m.rva != null && nname(m.class || "") !== null && sig(m) === s12 && (m.name.includes("$$") ? false : true)) sameName.push({ t, m, mi });
    }
  }
  // (script.json keys not in dump; dump name is method only) -> filter by class name match via t.name
  const exact = sameName.filter(x => x.t.name === h.t.name);
  if (exact.length === 1) return { key, how: "name", t13: exact[0].t, m13: exact[0].m, mi13: exact[0].mi, t12: h.t, m12: h.m, mi12: h.mi, conf: "exact" };
  const best = cands[0];
  const ct = t13[best.j];
  // try same method index
  const out = { key, t12: h.t, m12: h.m, mi12: h.mi, idx12: h.t.idx, s12, cands: cands.map(c => ({ idx: t13[c.j].idx, score: c.score, f: t13[c.j].fields.length, m: t13[c.j].methods.length })) };
  const mSame = ct.methods[h.mi];
  if (mSame && sig(mSame) === s12) {
    out.t13 = ct; out.m13 = mSame; out.mi13 = h.mi; out.how = "index"; out.conf = "high";
    return out;
  }
  // search candidate type for signature match
  const matches = [];
  ct.methods.forEach((m, mi) => { if (sig(m) === s12) matches.push({ m, mi }); });
  if (matches.length === 1) { out.t13 = ct; out.m13 = matches[0].m; out.mi13 = matches[0].mi; out.how = "sig"; out.conf = "mid"; return out; }
  out.matches = matches.map(x => x.mi);
  out.how = "none"; out.conf = "none";
  return out;
}

const results = {};
if (process.argv[2] === "all") {
  for (const [key, spec] of Object.entries(p.methods)) {
    const r = findMethod13(key, spec);
    results[key] = r;
    if (r.error) { console.log(key.padEnd(22), "ERROR", r.error); continue; }
    if (r.conf === "exact" || r.conf === "high" || r.conf === "mid") {
      const b13 = r.m13.off != null ? so13.subarray(r.m13.off, r.m13.off + spec.entry_bytes.length / 2).toString("hex") : "nooff";
      console.log(key.padEnd(22), r.conf.padEnd(5), r.how.padEnd(5), String(r.m12.rva).padStart(9), "->", String(r.m13.rva).padStart(9), "d=" + (r.m13.rva - r.m12.rva), "cls13=" + nname(r.t13.name).slice(0, 26).padEnd(26), "n13=" + JSON.stringify(nname(r.m13.name)).slice(0, 16).padEnd(16), "eb12=" + spec.entry_bytes, "eb13=" + b13);
    } else {
      console.log(key.padEnd(22), "MISS ", "12idx=" + r.idx12, "s12=" + r.s12, "cands=" + JSON.stringify(r.cands), "matchIdx=" + JSON.stringify(r.matches));
    }
  }
  fs.writeFileSync("D:/bd2-re/tools/align-results.json", JSON.stringify(Object.fromEntries(Object.entries(results).map(([k, r]) => [k, r.conf ? { conf: r.conf, how: r.how, t12: r.t12.name, t13: r.t13 && r.t13.name, m12: r.m12.name, m13: r.m13 && r.m13.name, rva12: r.m12.rva, rva13: r.m13 && r.m13.rva, mi12: r.mi12, mi13: r.mi13 } : r])), null, 1));
} else {
  for (const key of process.argv.slice(2)) {
    const spec = p.methods[key];
    const r = findMethod13(key, spec);
    console.log("=== " + key + " ===");
    if (r.error) { console.log(r.error); continue; }
    console.log("12:", JSON.stringify(r.t12.name), "idx=" + r.t12.idx, "mi=" + r.mi12, "rva=" + r.m12.rva, r.s12);
    console.log("cands:", JSON.stringify(r.cands));
    if (r.m13) {
      console.log("13:", JSON.stringify(r.t13.name), "idx=" + r.t13.idx, "mi=" + r.mi13, "rva=" + r.m13.rva, "how=" + r.how, "conf=" + r.conf, "name=" + JSON.stringify(r.m13.name));
      console.log("13 full name path:", r.t13.ns, r.t13.name);
    } else console.log("no match; matches=" + JSON.stringify(r.matches));
  }
}
