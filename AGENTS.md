# AGENTS.md — OneForAll BD2 agent guide

You are working on **OneForAll BD2**: an on-device, PC-free Brown Dust 2 server/patch stack
(embedded Chaquopy CPython server + Frida/IL2CPP patch layer merged into the official APK).

Read this first in every new session. It tells you which tool to call for what.

## Interface

Two equivalent interfaces exist; both return JSON:

1. **MCP tools (preferred when connected):** server `bd2`, tools named `bd2_*`
   (call `bd2_guide` to fetch this file, `bd2_doctor`, `bd2_logs`, `bd2_hooks_*`, ...).
2. **CLI:** `py -X utf8 -m bd2tool <group> <cmd>` from the repo root
   (or `bd2.cmd <group> <cmd>` on Windows). Exit code is 0 when `ok` is true, else 1.

The tool lives in `bd2tool/` and loads its workspace paths from
`bd2tool/workspace.default.json` (repo-relative `..\...` paths, resolved against the repo
root), optionally overridden by `bd2tool/workspace.local.json` (gitignored; may contain
signing passwords) and `BD2_*` environment variables (`BD2_SERIAL`, `BD2_KS_PASS`,
`BD2_KEY_PASS`, `BD2_KEY_ALIAS`, `BD2_PATH_<UPPER_PATH_KEY>`).

Workspace root is `D:\bd2-re` (the repo's parent on this machine); repo is `D:\bd2-re\OneForAll-BD2`.
Current configured game version: **2.41.13** (`version_code` 241013).

## Golden rules

- **Never commit** signing keystores/passwords, official APKs or splits, `libil2cpp.so`,
  generated tables, save DBs, logs, screenshots, or `bd2tool/workspace.local.json`.
- **Never hand-edit RVAs without failing closed.** Every hook is pinned by method
  signature + entry bytes; if preflight does not say `OK`, stop and resolve the mismatch.
- **Bump `PYEMBED_VERSION`** in `pyembed/app/src/main/python/bd2boot.py` whenever server
  source/config/data changes are packaged; the phone then re-syncs `pyserver.zip` and
  clears extracted `analysis` tables while preserving `state/` (save) and `logs/`.
- **Use the same signing key** (`local-bd2.jks`, alias `bd2local`) for every build so
  `adb install -r` preserves the on-device save.
- **No `adb reverse` at runtime.** `bd2 rpc probe` uses `adb forward` only as a diagnostic.
- Device is non-debuggable: on-device save/embed files are not readable via adb. Use
  logcat evidence and the PC-side seed/state DB (`bd2 save ...`).
- Phone is landscape `2688x1216` physical; UI taps use physical pixels
  (`bd2 ui tap X Y --shot-width 600` converts 600-wide screenshot coords automatically).

## Current state (v2.41.13)

- Package `com.neowizgames.game.browndust2`, version 2.41.13 / 241013.
- Release APK: `D:\bd2-re\releases\OneForAll-BD2-v2.41.13.apk` (also `D:\bd2-re\local-android\bd2-2.41.13-full.apk`).
  Size `544067706`, SHA-256 `15115d716c611ef2ba37cd76f93158ecb06a749538fc7a3851cbcea0251d51e7` (rebuilt with the Cash Shop GC-root fix; supersedes `a68f76cc...`).
- Embedded server version marker: `bd2py-full-9`.
- Key fixes already in place: event story schedule rows, gacha exchange UI wrapper removed,
  prestige ticket purchase deferred to Unity main thread, dummy event filter for
  EventIds 1038/1039 (entry-byte guarded at `0x4F8DDF4`), archive unlock, `shop_free`,
  free premium pass, stale `analysis` cache cleared on embed sync, Cash Shop SIGSEGV fix
  (Frida-created price table permanently GC-rooted in the catalog hook).

## Fast triage (symptom → command)

| Symptom | Start with |
| --- | --- |
| Game crashes / closes / ANR | `bd2 doctor` → `bd2 logs --cat crash,anr,native_error --dropbox` → playbook 1 |
| "activation failed" / hooks don't install | `bd2 hooks verify` (same as `bd2 preflight`) → playbook 2 |
| Stuck on login / no server / purple error | `bd2 logs --cat python_error,server_started` → `bd2 rpc probe` → playbook 3 |
| Dummy/magenta event banner, `not found atlas` | `bd2 hooks show eventDummyFilter` → `bd2 hooks verify` → `bd2 live-ops validate` → playbook 4 |
| Shop/package banner blank or crash on click | `bd2 hooks show bannerUpdateOwner` → `bd2 hooks verify` → playbook 5 |
| Purchase closes app / no reward | `bd2 logs --cat local_purchase,local_purchase_error` → playbook 6 |
| Gacha exchange crash | `bd2 logs --cat crash` + check gachaTrade guard in APK (`bd2 apk verify`) → playbook 7 |
| Event story crash / missing event schedule | `bd2 live-ops validate` → playbook 8 |
| Save lost / need backup or reset | `bd2 save inspect|backup|restore|query` → playbook 9 |
| New game update | `bd2 env` → `bd2 preflight` → `bd2 profile remap` → `bd2 tables diff` → `bd2 base rebuild` → `bd2 build` → `bd2 install --launch` → `bd2 smoke` → `bd2 monitor` → `bd2 release` |
| Need to find/disassemble code | `bd2 hooks list` → `bd2 dump search <term>` → `bd2 dis --rva 0x...` / `bd2 dis --method ... --class ...` → `bd2 xref 0x...` |
| Explore phone UI | `bd2 ui shot` → view image → `bd2 ui tap X Y --shot-width 600` |

## Command map

- **Core:** `env`, `doctor`, `logs`, `guide`, `docs list|search`, `hooks list|show|verify`
- **Update:** `preflight`, `profile verify`, `profile remap --out ...`, `tables status|diff|stage`, `base check|rebuild`
- **Build/release:** `apk verify`, `build [--dry-run] [--skip-py-build] [--install]`, `install [--launch]`, `release [--publish]`
  - `build` writes a secret-free resolved `build-config.json` into `build_dir` and passes it as
    `BD2_BUILD_CONFIG` to `make_patch13.js`, `prepare_py.py`, `merge_apk_full.py`, `patch_manifest13.py`;
    no host paths or game version are hardcoded in those scripts anymore.
  - `release --publish` creates or updates the release and uploads directly via stdlib HTTP
    (digest/size verified; replacements are uploaded under a temp name before the swap;
    matching assets are skipped). `gh`/`BD2_*` tokens are never printed.
- **Dev:** `dis`, `dump search`, `xref`, `server check`, `live-ops validate`, `save inspect|query|backup|restore`
- **Device/test:** `rpc probe`, `smoke`, `monitor` (native Python logcat/dropbox/PID watcher honoring
  workspace config + `BD2_SERIAL`), `ui size|shot|tap|swipe|key|launch`
- **Tests:** `py -X utf8 -m unittest discover -s tests -v` (stdlib only, no proprietary artifacts/network)

`bd2 build` and `bd2 release` are **dry-run by default in MCP** (`dry_run=true` / `publish=false`).
The CLI performs the real action unless `--dry-run` is passed.

## Update workflow (new official APK)

Read `docs/UPDATE_COMPATIBILITY.md` for the full checklist. Short version:

1. `bd2 env` — verify workspace artifacts and tooling.
2. Place new splits/dump/ELF/metadata under a new `official-<version>` tree and update
   `bd2tool/workspace.local.json` (paths + `game_version` / `version_code`) or `BD2_PATH_*` env vars.
3. `bd2 preflight` — per-hook `OK` / `REMAP` / `CHANGED` / `UNKNOWN`.
   `OK` = unchanged, `REMAP` = deterministic move available, `CHANGED`/`UNKNOWN` = manual work.
4. `bd2 profile remap --old-profile <old/...> --old-dump <old dump.json> --old-elf <old libil2cpp.so>
   --dump <new dump.json> --elf <new libil2cpp.so> --version <x.y.z> --version-code <n> --out <new profile>`
   — writes only if nothing is unresolved (`--allow-partial` overrides, not recommended).
   Review `review_required` items (e.g. `network_range`) and `field_hooks` suggestions.
5. Update version-pinned script constants in `patcher/make_patch13.js` (price RVAs/bytes,
   banner owner field escapes, archive helper RVAs, event dummy filter RVA/bytes/ids)
   using `registry.json` output from the remap report + `bd2 hooks verify`.
6. `bd2 tables diff --old <old export> --new <new export> --count-rows`; refresh embedded
   tables with `bd2 tables stage --apply`.
7. Rebuild base APK: `bd2 base rebuild --apply` then `bd2 base check` (uses the new
   workspace config; `patch_manifest13.py` reads paths from `BD2_BUILD_CONFIG`/workspace config).
8. Update `bd2tool/workspace*.json` (`game_version`, `version_code`, versioned paths) and
   `bd2tool/registry.json`; bump `PYEMBED_VERSION` when server bundle content changes.
   `prepare_py.py` sources `market.client_version` from `game_version`; build/merge/manifest
   scripts read paths from the resolved config.
9. `bd2 build --dry-run` then `bd2 build`, `bd2 apk verify`, `bd2 install --launch`.
10. `bd2 smoke`, manual UI checks from `docs/PLAYBOOKS.md`, `bd2 monitor --minutes 9`.
11. `bd2 release` (check checksum) then `bd2 release --publish` (creates or updates the release,
    direct digest-verified upload, skips if the asset already matches).

## Modding workflow

1. Locate target: `bd2 hooks list`, `bd2 dump search <name>`, `bd2 dis --method <name> --class <cls>`,
   `bd2 dis --rva 0x...`, `bd2 xref 0x...`.
2. If a new hook/method is needed, add it to the base Frida script / `make_patch13.js`
   (byte-guarded) and add a registry entry in `bd2tool/registry.json` so preflight covers it.
3. If profile methods change, update `profile13.json` via remap or manual edit, then
   `bd2 profile verify` must be green.
4. If server behavior changes: edit `server/` (tracked) and sync to workspace
   `D:\bd2-re\selfhost-pkg\x\BD2SelfHost\server`, run `bd2 server check` and
   `bd2 live-ops validate`, bump `PYEMBED_VERSION`.
5. Build, install, launch, `bd2 smoke`; test the specific flow with screenshots/logs;
   finish with `bd2 monitor --minutes 9`.
6. Update `CHANGELOG.md`, `docs/`, and commit.

## Repo layout

- `patcher/` build/patch generator (`make_patch13.js`), `build_full.ps1` wrapper for `bd2 build`,
  legacy `crash_monitor.ps1` wrapper for `bd2 monitor`
- `pyembed/` Chaquopy Android project, bootstrap, lazy table extraction
- `server/` tracked copy of embedded BD2SelfHost Python server
- `tools/` legacy profile/APK helpers (JS/Python) + optional Blood pilot (`tools/blood/bd2guard`)
- `bd2tool/` unified agent CLI + MCP server + hook registry + workspace config + native monitor
- `tests/` stdlib unittest regression tests (`py -X utf8 -m unittest discover -s tests -v`)
- `docs/` architecture, building, update compatibility, tooling, playbooks, audit, TODO

## Known gotchas

- `bd2 profile remap` reproduces the known-good 2.41.13 profile from the 2.41.12 input,
  except it corrects the stale `Neo.Unity.Neon.Service.NeonHttp/Data` namespace and keeps
  `network_range` flagged for manual review. See `docs/TOOLING.md`.
- `find_type_candidates` intentionally ignores field offsets/names for tie-breaking;
  sibling compiler-generated iterator types share prologue bytes, so type-first matching
  (top structural type, then method signature/index) is required.
- `fieldDeckLoad` prologue changed between 2.41.12 and 2.41.13; do not accept a
  prologue-only match to a sibling iterator.
- Frida-created managed objects stored into game fields with raw writes bypass IL2CPP's
  incremental-GC write barrier: always keep a strong GC handle (`retained.push(obj.ref(false))`)
  for them, or they will be collected and the field becomes a dangling pointer.
- `bd2 doctor` expects the phone to be connected; `doctor` returns `fail` with helpful
  issues when adb sees no device.
- PowerShell redirection `>` writes UTF-16; when parsing tool output in scripts, pipe
  through `Out-String | ConvertFrom-Json` or read UTF-16 explicitly. Prefer `bd2` CLI JSON
  from scripts; the native monitor and `bd2 build` no longer depend on PowerShell.
- `build_full.ps1` and `crash_monitor.ps1` are thin wrappers over `bd2 build` / `bd2 monitor`;
  all paths come from `bd2tool/workspace*.json` + env overrides.
- Signing uses `apksigner --ks-pass env:BD2_KS_PASS --key-pass env:BD2_KEY_PASS`; secrets are
  not put on the process command line and `build-config.json` contains no secrets.
- `bd2 release --publish` uses direct streaming upload (stdlib `http.client`) with server-side
  digest/size verification; `gh release upload --clobber` is unreliable for the ~544 MB APK.
  Re-running publish skips an already-matching asset, so it is safe to retry.
- `bd2 monitor` is native Python (`bd2tool/monitor.py`); validates on live device by checking
  `monitor_engine: "python"` and `recent_exits` in its JSON output.
