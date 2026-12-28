// Build patched Frida script + manifest for the official BD2 package.
// usage: node make_patch13.js <baseUrl> <outDir>
// Workspace paths/version come from BD2_BUILD_CONFIG (set by `bd2 build`) or the repo's
// bd2tool/workspace.default.json (+ workspace.local.json + BD2_PATH_* env overrides).
const fs = require("fs"), crypto = require("crypto"), path = require("path");
const url = process.argv[2];
const outDir = process.argv[3];
if (!url || !outDir) { console.error("usage: node make_patch13.js <baseUrl> <outDir>"); process.exit(1); }
if (!/^https?:\/\/[A-Za-z0-9.-]+(?::[0-9]{1,5})?$/.test(url)) { console.error("base url must be scheme://host[:port] with no path/trailing slash"); process.exit(1); }
fs.mkdirSync(outDir, { recursive: true });

function loadWorkspaceConfig() {
  const explicit = process.env.BD2_BUILD_CONFIG;
  if (explicit) return JSON.parse(fs.readFileSync(explicit, "utf8"));
  const here = __dirname;
  const candidates = [
    process.env.BD2_REPO,
    path.join(here, ".."),
    path.join(here, "..", "OneForAll-BD2"),
    path.join(here, "..", "..", "OneForAll-BD2"),
  ].filter(Boolean);
  const merge = (base, over) => {
    const out = { ...base };
    for (const [k, v] of Object.entries(over || {})) {
      const bothObjects = v && typeof v === "object" && !Array.isArray(v) && out[k] && typeof out[k] === "object" && !Array.isArray(out[k]);
      out[k] = bothObjects ? merge(out[k], v) : v;
    }
    return out;
  };
  for (const c of candidates) {
    const dir = path.join(c, "bd2tool");
    const def = path.join(dir, "workspace.default.json");
    if (!fs.existsSync(def)) continue;
    let data = JSON.parse(fs.readFileSync(def, "utf8"));
    const loc = path.join(dir, "workspace.local.json");
    if (fs.existsSync(loc)) data = merge(data, JSON.parse(fs.readFileSync(loc, "utf8")));
    data.paths = data.paths || {};
    for (const k of Object.keys(data.paths)) {
      const ev = process.env["BD2_PATH_" + k.toUpperCase()];
      if (ev) data.paths[k] = ev;
      const v = data.paths[k];
      if (typeof v === "string" && v && !path.isAbsolute(v) && /[\\/]/.test(v)) {
        data.paths[k] = path.resolve(c, v.replace(/\\/g, "/"));
      }
    }
    data.settings = data.settings || {};
    if (process.env.BD2_KEY_ALIAS) data.settings.key_alias = process.env.BD2_KEY_ALIAS;
    return data;
  }
  throw new Error("workspace config not found; run via `bd2 build` or set BD2_BUILD_CONFIG");
}

const ws = loadWorkspaceConfig();
const P = ws.paths;
const manifestPath = P.manifest_base;
const scriptPath = P.script_base;
const profilePath = P.profile;
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");
const profile = JSON.parse(fs.readFileSync(profilePath, "utf8"));
const dropFeatures = new Set(["web-login", "auto-login"]);
profile.required_features = profile.required_features.filter(f => !dropFeatures.has(f));
if (profile.package !== ws.package || profile.version_code !== ws.version_code) {
  throw new Error("unexpected profile package/version: " + profile.package + " vc=" + profile.version_code + " (expected " + ws.package + " vc=" + ws.version_code + ")");
}
// 2.41.13: local-purchases UI calls PlatformManager.GetProductMarketPriceWithSymbol; when the
// Play Billing ProductData is absent its dictionary lookup crashes with SIGSEGV. Stub the
// price string for local play. (RVAs/bytes verified against official 2.41.13 libil2cpp.so.)
profile.methods.priceWithSymbol = { assembly: "Assembly-CSharp", class: "gamfs.Platform.PlatformManager", name: "GetProductMarketPriceWithSymbol", parameters: ["System.String"], static: false, rva: 80926432, entry_bytes: "ffc300d1fe5701a9" };
profile.methods.priceOnly = { assembly: "Assembly-CSharp", class: "gamfs.Platform.PlatformManager", name: "GetProductMarketPriceOnly", parameters: ["System.String"], static: false, rva: 80926732, entry_bytes: "ffc300d1fe5701a9" };

// ---- manifest ----
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
manifest.package = profile.package;
manifest.source_package = profile.source_package;
manifest.version_code = profile.version_code;
manifest.metadata_sha256 = profile.metadata_sha256;
manifest.original_signer = [profile.original_signer];
manifest.gateway_url = url;
manifest.server_url = url;
manifest.user_center = false;
manifest.local_purchases = true;
manifest.mobile_login_ui = false;
manifest.account_login_activity = false;
manifest.runtime_startup_gate = true;
manifest.validation_state = "local-modified";
manifest.profile = JSON.parse(JSON.stringify(profile));
// library_files: update script + libil2cpp hashes; keep libbd2patch.so / config.so hashes
const libEntries = manifest.library_files;
for (const e of libEntries) {
  if (e.name === "libil2cpp.so") e.sha256 = profile.native_sha256;
  if (e.name === "libbd2patch.script.so") e.sha256 = "PENDING";
}
if (!libEntries.find(e => e.name === "libil2cpp.so") || !libEntries.find(e => e.name === "libbd2patch.script.so") || libEntries.length !== 4) throw new Error("unexpected library_files layout");
// verify known files against manifest hashes
const checkFile = (p, expected, label) => { const h = sha(fs.readFileSync(p)); if (h !== expected) throw new Error(label + " sha mismatch: " + h + " vs " + expected); };
checkFile(P.base_frida_lib, libEntries.find(e => e.name === "libbd2patch.so").sha256, "libbd2patch.so");
checkFile(P.base_frida_config_lib, libEntries.find(e => e.name === "libbd2patch.config.so").sha256, "libbd2patch.config.so");
manifest.bootstrap_dex.sha256 = sha(fs.readFileSync(P.base_frida_dex));
checkFile(P.libil2cpp, profile.native_sha256, "libil2cpp.so");
checkFile(P.global_metadata, profile.metadata_sha256, "global-metadata.dat");

// ---- script ----
let script = fs.readFileSync(scriptPath, "utf8");
const nl = script.indexOf("\n");
const first = script.slice(0, nl);
const prefix = "globalThis.BD2_CONFIG = ";
if (!first.startsWith(prefix)) throw new Error("unexpected script header");
const cfgText = first.slice(prefix.length).trim().replace(/;$/, "");
const cfg = JSON.parse(cfgText);
cfg.package = profile.package;
cfg.source_package = profile.source_package;
cfg.version_code = profile.version_code;
cfg.metadata_sha256 = profile.metadata_sha256;
cfg.original_signer = [profile.original_signer];
cfg.gateway_url = url;
cfg.server_url = url;
cfg.user_center = false;
cfg.local_purchases = true;
cfg.mobile_login_ui = false;
cfg.account_login_activity = false;
cfg.runtime_startup_gate = true;
cfg.validation_state = "local-modified";
cfg.profile = JSON.parse(JSON.stringify(profile));
let body = script.slice(nl);
// 2.41.13: GachaTradeUI.SetGachaTrade takes a by-value GachaGroupId struct; the old stale-UI wrapper
// cannot parse that argument, throws, and skips the original managed method, leaving the trade UI's
// group id at 0 (then the back/currency button calls OpenGachaCurrency(0) and the client crashes).
// Drop that wrapper so the original native SetGachaTrade runs normally.
const gachaTradeGuard = /^[ \t]*ui\("gachaTrade",[^\n]*\n/m;
if (!gachaTradeGuard.test(body)) throw new Error("expected gachaTrade UI guard line");
body = body.replace(gachaTradeGuard, '');
// 2.41.13 re-randomized PackageUIBannerLoopScrollItem's private PackageUI owner field
// (offset 0x118). Without this fix UpdateData() is skipped by the stale-UI guard and
// every package banner stays zeroed, crashing PackageUI on click.
const bannerOwnerOld = "\\u1F67\\u1F67\\u1F62\\u1F69\\u1F64\\u1F6E\\u1F69\\u1F69\\u1F68\\u1F6F\\u1F63";
const bannerOwner13 = "\\u1F65\\u1F61\\u1F6D\\u1F66\\u1F65\\u1F64\\u1F67\\u1F68\\u1F6C\\u1F65\\u1F60";
if (body.split(bannerOwnerOld).length !== 2) throw new Error("expected exactly one bannerUpdate owner field reference");
body = body.replace(bannerOwnerOld, bannerOwner13);
// The full embedded server (Chaquopy CPython + BD2SelfHost Python server) is started by the patched
// BootstrapActivity via dev.bd2patch.PyBridge.start() in classes4.dex; it binds 127.0.0.1:15055/15056
// and the TCP/UDP gateway on 127.0.0.1:9900 inside the app process. No Frida-side native loader needed.
const failOld = '    console.error("BD2Patch: activation failed: " + String(error));';
if (body.split(failOld).length !== 2) throw new Error("expected exactly one fail() log marker");
body = body.replace(failOld, '    console.error("BD2Patch: activation failed: " + String(error) + (error && error.stack ? " | stack=" + error.stack : ""));');
const purchaseOld = [
  '      replaceManaged(resolved.purchase, function(id, complete) {',
  '        if (complete && !complete.isNull()) invoke(complete, "Invoke", create(resultType, id, int64(1), Il2Cpp.string("BD2_LOCAL_SIMULATED_PURCHASE"), Il2Cpp.string("{}")));',
  '      });',
].join("\n");
if (body.split(purchaseOld).length !== 2) throw new Error("expected exactly one purchase hook snippet");
body = body.replace(purchaseOld, [
  '      replaceManaged(resolved.purchase, function(id, complete) {',
  '        try {',
  '          console.log("BD2Patch: local purchase start id=" + text(id));',
  '          const res = create(resultType, id, int64(1), Il2Cpp.string("BD2_LOCAL_SIMULATED_PURCHASE"), Il2Cpp.string("{}"));',
  '          const resHandle = (res.object || res).ref(false);',
  '          retained.push(resHandle);',
  '          const completeHandle = complete && !complete.isNull() ? (complete.object || complete).ref(false) : null;',
  '          if (completeHandle) retained.push(completeHandle);',
  '          // Real billing completes asynchronously. Invoking the success callback synchronously inside the',
  '          // click handler re-enters the shop popup mid-click and throws (Abort message: uncaught',
  '          // Il2CppExceptionWrapper / Frida "abort was called"). Defer the callback to the Unity main thread.',
  '          console.log("BD2Patch: local purchase scheduled");',
  '          Promise.resolve(Il2Cpp.mainThread.schedule(() => {',
  '            try {',
  '              console.log("BD2Patch: local purchase callback start");',
  '              if (complete && !complete.isNull()) invoke(complete, "Invoke", res);',
  '              console.log("BD2Patch: local purchase done");',
  '            } catch (e) {',
  '              console.error("BD2Patch: local purchase callback error " + String(e) + " | " + (e && e.stack ? e.stack : ""));',
  '            } finally {',
  '              if (completeHandle) completeHandle.free();',
  '              resHandle.free();',
  '            }',
  '          })).catch((e) => console.error("BD2Patch: local purchase schedule error " + String(e)));',
  '        } catch (e) { console.error("BD2Patch: local purchase error " + String(e) + " | " + (e && e.stack ? e.stack : "")); throw e; }',
  '      });',
].join("\n"));
const archiveUnlock = [
  '    try {',
  '      const hubType = klass("Proto.Design.common.PackEventHubTable");',
  '      const helper = klass("\\u1F6B\\u1F68\\u1F67\\u1F6F\\u1F63\\u1F69\\u1F68\\u1F6C\\u1F65\\u1F6F\\u1F6E");',
  '      const helperByRva = (rva) => {',
  '        const hits = helper.methods.filter((m) => m.relativeVirtualAddress.toUInt32() === rva);',
  '        if (hits.length !== 1) throw new Error("archive helper rva mismatch " + rva.toString(16) + " hits=" + hits.length);',
  '        return hits[0];',
  '      };',
  '      const listHubIds = helperByRva(0x4F8AC68);',
  '      const getHub = helperByRva(0x4F8A5AC);',
  '      const summerKnightId = 100;',
  '      const overrides = /* @__PURE__ */ new Map();',
  '      const keep = (obj) => { const h = obj.ref(false); retained.push(h, obj); return obj; };',
  '      const setInt = (obj, name, value) => { obj.method("set_" + name, 1).invoke(value); };',
  '      const setStr = (obj, name, value) => { obj.method("set_" + name, 1).invoke(Il2Cpp.string(value)); };',
  '      const addInts = (obj, getter, values) => { const field = obj.method(getter, 0).invoke(); for (const v of values) field.method("Add", 1).invoke(v); };',
  '      const buildSummerKnight = () => {',
  '        const row = hubType.alloc();',
  '        keep(row);',
  '        row.method(".ctor", 0).invoke();',
  '        setInt(row, "ArchivingSortId", 17);',
  '        setStr(row, "AtlasName", "EventPackGUI");',
  '        setStr(row, "BgmName", "BGM_EventMain");',
  '        addInts(row, "get_ContentGenreId", [3]);',
  '        setStr(row, "EventBgIllustName", "bg_eventpack");',
  '        setStr(row, "EventLogoName", "eventpack_title1");',
  '        setInt(row, "EventNameTextId", 2200101);',
  '        setInt(row, "EventResourceId", 2017);',
  '        setInt(row, "FakePackId", 2001);',
  '        addInts(row, "get_GuideDescTextId", [131002, 131003, 131004, 131005, 131013, 131007, 2001511]);',
  '        addInts(row, "get_GuideTitleTextId", [131088, 130002, 130003, 130004, 130005, 130006, 2001510]);',
  '        setInt(row, "Id", summerKnightId);',
  '        setStr(row, "Label", "PostSummerKnight");',
  '        setStr(row, "PackBannerName", "eventpack_title");',
  '        setStr(row, "PackCoverName", "coverpack_f_season6");',
  '        setInt(row, "PackId", 12001);',
  '        setInt(row, "StoryGroupId", 11);',
  '        setInt(row, "StorySynopsisQuestTextId", 4003);',
  '        return row;',
  '      };',
  '      const cloneOverride = (id, source) => {',
  '        const row = keep(source.method("Clone", 0).invoke());',
  '        addInts(row, "get_ContentGenreId", [3]);',
  '        if (id === 7) {',
  '          setInt(row, "ArchivingSortId", 0);',
  '          setStr(row, "PackCoverName", "coverpack_f_season1007");',
  '        } else if (id === 9) {',
  '          setInt(row, "ArchivingSortId", 0);',
  '          setInt(row, "PackId", 10004);',
  '          setStr(row, "PackCoverName", "coverpack_f_charactor4");',
  '        } else if (id === 10) {',
  '          setInt(row, "ArchivingSortId", 0);',
  '          setInt(row, "StoryGroupId", 10);',
  '          setStr(row, "PackCoverName", "coverpack_f_charactor4");',
  '        }',
  '        return row;',
  '      };',
  '      retained.push(Interceptor.attach(listHubIds.virtualAddress, {',
  '        onLeave(result) {',
  '          try {',
  '            if (result.isNull()) return;',
  '            const list = managed(result);',
  '            if (!list.method("Contains", 1).invoke(summerKnightId)) list.method("Add", 1).invoke(summerKnightId);',
  '          } catch (e) { console.error("BD2Archive: list hook error " + String(e)); }',
  '        }',
  '      }));',
  '      retained.push(Interceptor.attach(getHub.virtualAddress, {',
  '        onEnter(args) { this.hubId = args[0].toInt32(); },',
  '        onLeave(result) {',
  '          try {',
  '            const id = this.hubId;',
  '            if (id !== 7 && id !== 9 && id !== 10 && id !== summerKnightId) return;',
  '            let row = overrides.get(id);',
  '            if (!row) {',
  '              if (id === summerKnightId) row = keep(buildSummerKnight());',
  '              else {',
  '                if (result.isNull()) return;',
  '                row = cloneOverride(id, managed(result));',
  '              }',
  '              overrides.set(id, row);',
  '              console.log("BD2Archive: enabled hub " + id + " arch=" + row.method("get_ArchivingSortId", 0).invoke() + " sg=" + row.method("get_StoryGroupId", 0).invoke() + " pack=" + row.method("get_PackId", 0).invoke());',
  '            }',
  '            result.replace(row.handle);',
  '          } catch (e) { console.error("BD2Archive: getHub hook error " + String(e) + " | " + (e && e.stack ? e.stack : "")); }',
  '        }',
  '      }));',
  '      installed.push("archive-unlock");',
  '    } catch (e) { console.log("BD2Archive: setup error " + String(e)); }',
].join("\n") + "\n";
// 2.41.13: the Cheer On / HonestClause event hubs reference event-mission schedules 84/85
// (EventId 1038/1039, The Void Granhildr / Rodev's Star pickup missions). Those EventTable rows
// point at EventMissionUIdummy / eventmission_sub_banner_dummy, which renders a magenta dummy
// panel and logs "not found atlas: LocalEventTitle_EN atlas sprite: eventmission_title_banner_dummy".
// Keep the schedules alive for hub lookups but drop these two dummy rows from EventUI's visible list.
const eventDummyFilter = [
  '    try {',
  '      const getEventListRva = 0x4F8DDF4;',
  '      const getEventListBytes = "ff8301d1fe6f01a9fa6702a9f85f03a9f65704a9f44f05a9537f02d0f92402f0";',
  '      const getEventListAddr = Il2Cpp.module.base.add(getEventListRva);',
  '      const actualBytes = Array.from(new Uint8Array(getEventListAddr.readByteArray(getEventListBytes.length / 2))).map((b) => b.toString(16).padStart(2, "0")).join("");',
  '      if (actualBytes !== getEventListBytes) {',
  '        console.warn("BD2EventFilter: entry bytes mismatch at 0x" + getEventListRva.toString(16) + " (got " + actualBytes + "); skipping dummy event filter");',
  '      } else {',
  '        const dummyEventIds = new Set([1038, 1039]);',
  '        retained.push(Interceptor.attach(getEventListAddr, {',
  '          onLeave(result) {',
  '            try {',
  '              if (result.isNull()) return;',
  '              const list = managed(result);',
  '              const count = list.method("get_Count", 0).invoke();',
  '              for (let i = count - 1; i >= 0; i--) {',
  '                const row = list.method("get_Item", 1).invoke(i);',
  '                const raw = row && row.handle ? row.handle : row;',
  '                if (!raw || raw.isNull()) continue;',
  '                const eventId = raw.add(0x30).readS32();',
  '                if (dummyEventIds.has(eventId)) {',
  '                  list.method("RemoveAt", 1).invoke(i);',
  '                  console.log("BD2Patch: hid dummy event mission row eventId=" + eventId);',
  '                }',
  '              }',
  '            } catch (e) { console.error("BD2Patch: dummy event filter error " + String(e)); }',
  '          }',
  '        }));',
  '        installed.push("event-dummy-filter");',
  '      }',
  '    } catch (e) { console.log("BD2EventFilter: setup error " + String(e)); }',
].join("\n") + "\n";
const lpMarker = '      installed.push("local-purchases");';
if (body.split(lpMarker).length !== 2) throw new Error("expected exactly one local-purchases marker");
body = body.replace(lpMarker, [
  '      const localPriceText = pin(Il2Cpp.string("0"));',
  '      if (resolved.priceWithSymbol) {',
  '        replaceManaged(resolved.priceWithSymbol, function(_id) { return localPriceText; });',
  '        replaceManaged(resolved.priceOnly, function(_id) { return localPriceText; });',
  '      }',
  lpMarker,
  '',
  archiveUnlock.trimEnd(),
  '',
  eventDummyFilter.trimEnd(),
].join("\n"));
// Local purchases: keep the Frida-created price table (PlatformManager.ruler.price_field) permanently
// rooted. The hook stores it with a raw field write that bypasses IL2CPP's incremental-GC write barrier;
// without a strong GC handle the table (and its dictionaries) can be collected while the field still
// points at it -> dangling object -> SIGSEGV in PlatformManager.IsProductEmpty -> Dictionary.get_Count.
const catalogOld = [
  '        const prices = create(price);',
  '        prices.method(p.price.initialize, 0).invoke();',
  '        owner.field(p.ruler.price_field).value = prices;',
].join("\n");
if (body.split(catalogOld).length !== 2) throw new Error("expected exactly one catalog hook snippet");
body = body.replace(catalogOld, [
  '        const prices = create(price);',
  '        retained.push((prices.object || prices).ref(false));',
  '        prices.method(p.price.initialize, 0).invoke();',
  '        owner.field(p.ruler.price_field).value = prices;',
].join("\n"));
const newScript = prefix + JSON.stringify(cfg) + ";" + body;
const scriptBytes = Buffer.from(newScript, "utf8");
fs.writeFileSync(path.join(outDir, "libbd2patch.script.so"), scriptBytes);
const newHash = sha(scriptBytes);
libEntries.find(e => e.name === "libbd2patch.script.so").sha256 = newHash;
const manifestText = JSON.stringify(manifest);
if (Buffer.byteLength(manifestText) > 262144) throw new Error("manifest exceeds bootstrap 262144 byte limit");
fs.writeFileSync(path.join(outDir, "manifest.json"), manifestText);
fs.writeFileSync(path.join(outDir, "patch-info.json"), JSON.stringify({
  url, package: profile.package, version_code: profile.version_code, version_name: profile.version_name,
  scriptSha256: newHash, scriptBytes: scriptBytes.length, manifestBytes: Buffer.byteLength(manifestText),
  required_features: profile.required_features, native_sha256: profile.native_sha256, metadata_sha256: profile.metadata_sha256
}, null, 2));
console.log("script sha256:", newHash, "bytes:", scriptBytes.length);
console.log("manifest bytes:", Buffer.byteLength(manifestText));
console.log("required_features:", profile.required_features.join(","));
console.log("package:", cfg.package, "version:", cfg.version_code, "server:", cfg.server_url);
