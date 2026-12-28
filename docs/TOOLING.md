# Unified Agent Tooling (`bd2tool`)

`bd2tool` is a JSON-first CLI and MCP server covering the OneForAll BD2 lifecycle:
environment checks, troubleshooting, hook inspection, update preflight, deterministic
profile remap, build/install/release, disassembly helpers, server checks, save-state
operations, and on-device smoke tests.

## Invocation

CLI (from the repo root):

```powershell
py -X utf8 -m bd2tool <group> <command> [options]
# or
.\bd2.cmd <group> <command> [options]
```

Every command prints one JSON object. Exit code `0` when `"ok": true`, otherwise `1`.
`preflight --strict` additionally exits `1` unless `ready` is true.

MCP (OpenCode etc.): server name `bd2`, tools `bd2_*`. Registered in
`~/.config/opencode/opencode.jsonc` as a local stdio server:

```jsonc
"bd2": {
  "type": "local",
  "command": ["<python.exe>", "-u", "-X", "utf8", "-m", "bd2tool.mcp_server"],
  "cwd": "D:\\bd2-re\\OneForAll-BD2",
  "environment": { "PYTHONPATH": "D:\\bd2-re\\OneForAll-BD2", "PYTHONIOENCODING": "utf-8" }
}
```

The MCP server is stdlib-only (newline-delimited JSON-RPC 2.0) and exposes 39 tools.
Dangerous tools default to dry-run in MCP: `bd2_build` (`dry_run=true`),
`bd2_release` (`publish=false`), `bd2_profile_remap` (`dry_run=true`),
`bd2_tables_stage`/`bd2_base_rebuild` (`apply=false`).
CLI performs the real action unless `--dry-run` / `--apply` flags say otherwise.
Other MCP tools (`bd2_install`, `bd2_ui_*`, `bd2_save_restore`, `bd2_xref`, ...) act
immediately when called; use only on a trusted local device/workspace.

## Configuration

- `bd2tool/workspace.default.json` — committed defaults with repo-relative paths
  (`..\adb\...`, `..\official-2.41.13\...`, resolved against the repo root; `D:\bd2-re` is
  the parent workspace on this machine).
- `bd2tool/workspace.local.json` — gitignored overrides (paths, signing passwords
  `settings.ks_pass` / `settings.key_pass`, `device_serial`, `game_version`, `version_code`).
- Env overrides: `BD2_SERIAL`, `BD2_KS_PASS`, `BD2_KEY_PASS`, `BD2_KEY_ALIAS`,
  `BD2_PATH_<UPPER_PATH_KEY>` (e.g. `BD2_PATH_DUMP_JSON`, `BD2_PATH_LIBIL2CPP`).
- Build scripts read a secret-free resolved config via `BD2_BUILD_CONFIG` (written by
  `bd2 build` as `build_dir/build-config.json`) or discover the repo config themselves
  (`--check-config` prints what they resolved).
- `bd2tool/registry.json` — version-pinned script hooks (method identity + RVA + entry
  bytes), field hooks (banner owner), behaviors, data-driven constants (dummy event ids,
  archive hub ids). `bd2 hooks verify` / `bd2 preflight` validate against it.

## Commands

### Core / troubleshooting
| Command | Purpose |
| --- | --- |
| `env` | Config sources, path existence, tool versions, signing presence, adb devices |
| `doctor` | Device, installed package/version, pid, loopback listening ports, recent log categories/issues, local artifacts |
| `logs [--lines N] [--grep RX] [--cat a,b] [--all] [--dropbox]` | Logcat + dropbox triage with category counts/lines |
| `guide` | Returns `AGENTS.md` |
| `docs list` / `docs search <query> [--files-only]` | Search docs/playbooks |
| `hooks list` / `hooks show <key>` / `hooks verify` | Hook registry + current-version verification |

Log categories: `crash`, `anr`, `activation_failed`, `python_error`, `native_error`,
`stale_ui`, `event_filter_mismatch`, `dummy_event_hidden`, `local_purchase`,
`local_purchase_error`, `archive_unlock`, `archive_error`, `atlas_missing`,
`server_started`, `event_ui_enabled`, `play_noise`.

### Update pipeline
| Command | Purpose |
| --- | --- |
| `preflight [--profile --dump --elf --old-dump] [--strict]` | Per-method/guard/script-hook/field-hook status `OK`/`REMAP`/`CHANGED`/`UNKNOWN` + identity + artifact checks |
| `profile verify [--profile --dump --elf]` | Offline validation of profile methods, guards, field-deck/ruler/price/purchase-result structures |
| `profile remap --out <path> [--profile --dump --elf --old-dump --old-elf --version --version-code --metadata --allow-partial --dry-run]` | Deterministic signature-driven remap (old profile + old dump/ELF -> new dump/ELF). Fails closed on unresolved; writes only when clean |
| `tables status` | Staged common tables vs export/common sync, packs, staged config/seed |
| `tables diff --old <root> --new <root> [--count-rows]` | JSONL-level table diff |
| `tables stage [--apply]` | Runs `embedded-server/prepare_data.py` to refresh staged tables/config/seed |
| `base check [--apk]` | Base-built vs official base (non-res entries, dex hashes, BootstrapActivity presence) |
| `base rebuild [--apply]` | apktool decode -> `patch_manifest13.py` -> apktool build |

Remap report includes: per-method status (RVA/class/name changes, `entry_bytes_changed`),
guard remap (via profile method / method at RVA / enclosing method + offset delta / unique
byte pattern), field-hook name suggestions (`suggested_js`), `unresolved`, `warnings`,
`review_required`, and `registry_script_hooks` remap results.

### Build / release
| Command | Purpose |
| --- | --- |
| `apk verify [--apk]` | Manifest hashes, libs, metadata, bootstrap dex, script config markers, zip integrity |
| `build [--dry-run] [--skip-py-build] [--install] [--base-url] [--out]` | make_patch -> prepare_py -> gradle -> merge -> zipalign -> sign (+install); resolved config via `BD2_BUILD_CONFIG`; apksigner gets secrets via `env:` |
| `install [--apk] [--launch]` | `adb install -r`, optional launch + pid |
| `release [--tag --apk --notes --title --repo --publish]` | Verifies APK, computes checksum, planner; `--publish` copies to `releases/`, creates or updates the GitHub release, streams the APK directly to `uploads.github.com` with digest/size verification (replacement uploaded as temp name, old asset deleted, renamed; matching asset skipped) |

### Development
| Command | Purpose |
| --- | --- |
| `dis --rva 0x... | --method <key-or-name> [--class C] [--calls --size --max-insns --no-symbols]` | ARM64 capstone disassembly with `script.json` symbols |
| `dump search <query> [--kind any|type|method|field] [--limit N]` | Search `dump.json` |
| `xref <rva> [--limit N]` | Direct ARM64 B/BL references |
| `server check` | py_compile repo + workspace server, JSON validity, counts, embed/prepare versions |
| `live-ops validate [--path]` | live_ops structure, duplicate/invalid schedules, hub schedule refs, EventTable cross-check, dummy 1038/1039 state |
| `save inspect|query <table>|backup|restore <backup> [--db --out]` | PC-side server-state SQLite maintenance |

### Device / test
| Command | Purpose |
| --- | --- |
| `rpc probe [--path / --port N --timeout S]` | HTTP/gateway probe through temporary `adb forward` (diagnostic) |
| `smoke [--no-launch] [--wait N] [--monitor-seconds N]` | Package/version, launch, ports, recent log assertions |
| `monitor [--minutes N]` | Native Python logcat + dropbox + PID monitor (`bd2tool/monitor.py`); honors workspace config (`adb`, serial, package, `crash_log`, `crash_events`); stops early on crash/abort/ANR/dropbox entry **or app process exit / PID change**. Legacy `crash_monitor.ps1` delegates here |
| `ui size|shot [--out]|tap X Y [--shot-width N]|swipe ...|key <k>|launch [--wait]` | Screenshots and input helpers |

## Validation performed

- `profile verify` and `preflight` on the current 2.41.13 workspace: 56/56 profile methods
  OK, 58/58 guards OK, 5/5 registry script hooks OK, 1/1 field hook OK (`bannerUpdateOwner`).
- Deterministic remap from the 2.41.12 profile/dump/ELF to 2.41.13:
  56/56 methods REMAP, 58/58 guards REMAP, no unresolved; output passes `profile verify`.
  It matches the known-good `profile13.json` except for (a) the corrected stale namespace
  `Neo.Unity.Neon.Service.NeonHttp/Data` -> `Neo.Unity.Neon.NeonHttp/Data` and (b) the
  explicitly flagged `network_range` review item.
- APK verification of the v2.41.13 release APK passes all hashes/checks.
- `live-ops validate` passes with the 1038/1039 dummy schedules active and hub refs valid.
- MCP server tested end-to-end: `initialize`, `tools/list` (39 tools), `tools/call`
  (`bd2_env`, `bd2_docs_search`, `bd2_hooks_show`, ...).
- Regression tests: `py -X utf8 -m unittest discover -s tests -v` — 23 tests pass
  (dump normalization, config resolution/secret redaction, synthetic APK verify,
  monitor helpers + fake-adb loops, GitHub release create/update/skip/failure, build
  config parameterization + dry-run redaction, release dry-run).
- `bd2 build --skip-py-build` with parameterized scripts + `env:` signing reproduced the
  release APK hash `15115d716c611ef2ba37cd76f93158ecb06a749538fc7a3851cbcea0251d51e7`;
  `bd2 build --skip-py-build --install` and `build_full.ps1` wrapper also verified.
- `bd2 release --publish` live against release `v2.41.13`: matching asset skipped
  (stored size/digest verified); temporary probe upload -> digest check -> rename -> delete
  verified via GitHub API without touching the release asset.
- `bd2tool/monitor.py` validated with unit tests (process gone, hard logcat line, clean
  timeout); live-device monitor run requires a connected phone.
- Optional Blood pilot `tools/blood/bd2guard` (Blood 0.0.25): 3/3 tests, lint clean,
  56/56 methods + 58/58 guards + 5/5 hooks in ~135 ms; not wired into `bd2tool`.

## Not yet covered / limits

- Live device commands (`doctor` device section, `logs`, `smoke`, `rpc probe`, `ui`,
  `monitor`) need a connected phone; they degrade gracefully when adb reports no device.
- Remaining manual update work: hook constants in `patcher/make_patch13.js`/`registry.json`
  (as intended, fail-closed) and auto-applying remap suggestions (see `docs/TODO.md`).
- `bd2 base rebuild --apply` and full non-skip Gradle build were not re-run in this pass.
- Novel modding judgment (new features, new obfuscation/protocol changes) still requires
  analysis via `dis`/`dump search`/`xref` and manual Frida/server edits; the tool provides
  evidence, guardrails, and validation.
