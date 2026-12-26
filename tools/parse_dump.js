// Parse Il2CppDumper dump.cs into structured JSON
// usage: node --max-old-space-size=8192 parse_dump.js <dump.cs> <out.json>
const fs = require("fs");
const inp = process.argv[2], outp = process.argv[3];
const text = fs.readFileSync(inp, "utf8");
const lines = text.split(/\r?\n/);
const types = [];
let cur = null;
let section = "";
let ns = "";
let pendingAttr = [];
for (let i = 0; i < lines.length; i++) {
  const raw = lines[i];
  const line = raw.trim();
  if (line.startsWith("// Namespace:")) { ns = line.slice("// Namespace:".length).trim(); continue; }
  const th = /^(.*?)\b(class|struct|enum|interface)\s+(.+?)\s*\/\/ TypeDefIndex:\s*(\d+)/.exec(line);
  if (th && !cur) {
    let nm = th[3].trim();
    const ci = nm.indexOf(" : ");
    if (ci >= 0) nm = nm.slice(0, ci).trim();
    cur = { idx: Number(th[4]), decl: th[1].trim(), kind: th[2], name: nm, ns, attrs: pendingAttr, fields: [], methods: [], props: [] };
    pendingAttr = [];
    section = "";
    continue;
  }
  if (!cur && line.startsWith("[")) { pendingAttr.push(line); continue; }
  if (!cur && line.startsWith("//")) continue;
  if (!cur && line === "") continue;
  if (cur) {
    if (line === "}") {
      types.push(cur); cur = null; continue;
    }
    if (line === "{") continue;
    if (line === "// Fields") { section = "fields"; continue; }
    if (line === "// Methods") { section = "methods"; continue; }
    if (line === "// Properties") { section = "props"; continue; }
    if (section === "fields") {
      // e.g. public GameObject _goRoot; // 0x10
      const fm = /^(.*?)\s+(?:[A-Za-z0-9_<>`\[\],. .]+?)\s+(\S+);\s*\/\/ (0x[0-9A-Fa-f]+|-)?/.exec(line);
      if (fm) {
        cur.fields.push({ decl: fm[1].trim(), name: fm[2], offset: fm[3] || null, raw: line });
      } else if (line.startsWith("//")) { /* skip */ }
      else if (line) { cur.fields.push({ raw: line, name: null }); }
      continue;
    }
    if (section === "methods") {
      if (line.startsWith("// RVA:")) {
        const m = /\/\/ RVA: (0x[0-9A-Fa-f]+) Offset: (0x[0-9A-Fa-f]+) VA: (0x[0-9A-Fa-f]+)/.exec(line);
        cur._lastRva = m ? parseInt(m[1], 16) : null;
        cur._lastOff = m ? parseInt(m[2], 16) : null;
        cur._lastVa = m ? parseInt(m[3], 16) : null;
        continue;
      }
      if (line.startsWith("//") || line === "") continue;
      if (cur._lastRva !== undefined) {
        const sig = line.replace(/\s*\{\s*\}\s*$/, "");
        // parse modifiers, return type, name(params)
        const pm = /^((?:(?:public|private|protected|internal|static|virtual|sealed|abstract|override|extern|unsafe|new|readonly|async)\s+)*)(.*?)\s+([^\s(]+)\((.*)\)$/.exec(sig);
        let mods = "", ret = "", name = sig, params = [];
        if (pm) {
          mods = pm[1].trim();
          ret = pm[2].trim();
          name = pm[3];
          const ptxt = pm[4].trim();
          if (ptxt) {
            // split params on top-level commas
            let depth = 0, start = 0;
            for (let k = 0; k < ptxt.length; k++) {
              const ch = ptxt[k];
              if (ch === "<" || ch === "(") depth++;
              else if (ch === ">" || ch === ")") depth--;
              else if (ch === "," && depth === 0) { params.push(ptxt.slice(start, k).trim()); start = k + 1; }
            }
            params.push(ptxt.slice(start).trim());
          }
        }
        cur.methods.push({ rva: cur._lastRva, off: cur._lastOff, sig, mods, ret, name, params, static: /\bstatic\b/.test(mods) });
        delete cur._lastRva; delete cur._lastOff; delete cur._lastVa;
      }
      continue;
    }
    if (section === "props") { continue; }
  }
}
fs.writeFileSync(outp, JSON.stringify(types));
console.log("types:", types.length, "methods:", types.reduce((a, t) => a + t.methods.length, 0), "fields:", types.reduce((a, t) => a + t.fields.length, 0));
