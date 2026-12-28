# Changelog

All notable changes to OneForAll BD2 are documented here. This project follows Keep a Changelog conventions and semantic-ish version tags aligned to the supported game version.

## [Unreleased]

### Added
- Unified `bd2tool` CLI (JSON output) and dependency-free MCP stdio server (`bd2_*` tools)
  covering env/doctor/logs/docs, hook registry, preflight, profile verify/remap,
  tables/base/build/install/release, disassembly/dump search/xref, server and live_ops
  checks, SQLite save inspect/backup/restore, RPC probe, smoke test, crash monitor, and UI helpers.
- Agent guide (`AGENTS.md`), tooling reference (`docs/TOOLING.md`), troubleshooting
  playbooks (`docs/PLAYBOOKS.md`), and machine-readable hook registry (`bd2tool/registry.json`).
- Preflight update-compatibility checker with per-hook `OK`/`REMAP`/`CHANGED`/`UNKNOWN`
  status, identity checks, field-hook remap suggestions, and strict exit mode.
- Deterministic signature-driven profile remapper; validated on the 2.41.12 -> 2.41.13
  transition (56/56 methods, 58/58 guards, 0 unresolved; output passes profile verify).
- Version/workspace configuration with gitignored local overrides (`bd2tool/workspace.local.json`).
- Crash monitor stops early when the app process disappears or the PID changes (not only on
  logcat/dropbox crash signatures); device smoke passed live on NX809J (v2.41.13, pid 32508).
- `doctor` / `logs` / `monitor` parse Android `ApplicationExitInfo` (`recent_exits`) so
  real signal crashes (`SIGNALED` -> `SIGSEGV`/`SIGABRT`) are distinguished from user
  closes; `crash` category and crash monitor also match `exited due to signal N` and
  `libsigchain` signal stacks.
- Project audit + Blood feasibility evaluation (`docs/AUDIT_2026-12-29.md`) and an optional
  Blood 0.0.25 pilot `tools/blood/bd2guard` (native profile/guard/registry ELF verifier,
  ~135 ms on v2.41.13, 56/56 methods, 58/58 guards, 5/5 hooks; not wired into `bd2tool`).
- Stdlib regression tests `tests/test_bd2tool.py` (23 tests): dump normalization, config
  resolution/secret redaction, synthetic APK verify, monitor helpers/loops, GitHub release
  create/update/skip/failure, build config parameterization, release dry-run.

### Changed
- **Config-driven builds:** `bd2tool/workspace.default.json` paths are now repo-relative
  (`..\...` resolved against the repo root); `bd2 build` / `bd2 base rebuild` write a
  secret-free `build_dir/build-config.json` and pass `BD2_BUILD_CONFIG` to
  `make_patch13.js`, `prepare_py.py`, `merge_apk_full.py`, `patch_manifest13.py` (each also
  discovers the repo config or supports `--check-config`); `prepare_py.py` takes
  `market.client_version` from `game_version`; `make_patch13.js` validates version/package
  against the resolved config; `patcher/build_full.ps1` is a thin wrapper over `bd2 build`.
  `bd2 build --skip-py-build` reproduced the release APK SHA-256 exactly.
- **Signing secrets off argv:** `bd2 build` passes `apksigner --ks-pass env:BD2_KS_PASS
  --key-pass env:BD2_KEY_PASS`; `BD2_KEY_ALIAS` env override added.
- **Native crash monitor:** `bd2 monitor` now runs in Python (`bd2tool/monitor.py`) with
  logcat/dropbox/PID watching honoring workspace config, package, serial and log paths;
  `patcher/crash_monitor.ps1` is a legacy wrapper delegating to `bd2 monitor`.
- **Release upload:** `bd2 release --publish` creates or updates the GitHub release and
  streams the APK directly to `uploads.github.com` via stdlib HTTP with server-side
  size/SHA-256 verification; replacements upload under a temporary name before deleting
  the old asset and renaming; matching assets are skipped (safe retries). Live-validated
  skip path against v2.41.13 and upload/digest/rename/delete with a probe asset.
- `bd2 apk verify` dead-code cleanup for script library hash; `bd2 server check` reports
  `prepare_py_version_source`.
- Docs (`AGENTS.md`, `docs/TOOLING.md`, `docs/PLAYBOOKS.md`, `docs/BUILDING.md`,
  `docs/UPDATE_COMPATIBILITY.md`, `docs/TODO.md`, `README.md`) updated for the above.

### Fixed
- **Cash Shop / menu SIGSEGV (`PlatformManager.IsProductEmpty` → `Dictionary.get_Count`):**
  the local-purchase `catalog` hook stored a Frida-created price table into `PlatformManager`
  with a raw field write that bypasses IL2CPP's incremental-GC write barrier; after GC the table
  was collected/reused, leaving a dangling reference (seen as `PC 0x7c50c38` / `#05 0x3d84d24`).
  The hook now keeps the price table permanently rooted with a strong GC handle
  (`retained.push((prices.object || prices).ref(false))`). Verified with repeated Cash Shop
  open/close cycles and a full 9-minute crash monitor (pid 20830, 0 hard events).

### Planned
- Remove remaining hardcoded 2.41.13 paths from underlying build/merge/manifest scripts.
- Extend automated smoke to interactive UI flows; live-validate device commands.
- Auto-apply registry/make_patch field-hook and script-hook remap suggestions.

## [v2.41.13] - 2026-12-26

First private release.

### Added
- Full embedded BD2SelfHost Python server via Chaquopy (CPython 3.12 + `pycryptodome`).
- On-device loopback HTTP and gateway services (`127.0.0.1:15055`, `15056`, `9900`).
- Frida/IL2CPP patch layer with URL routing, local purchase simulation, archive unlock, event/UI safety guards.
- Local shop pricing stubs, `shop_free=true`, free premium pass, unlimited limited items (except battlepass), cleared purchase counts.
- Embedded table extraction from APK assets with lazy on-demand materialization.
- Crash monitor for logcat/dropbox events.
- Documentation for architecture, build process, update compatibility, and roadmap.

### Fixed
- **Event story crash:** added missing `EventScheduleInfo` rows referenced by event-hub slots and extended hub-linked schedule windows.
- **Gacha exchange close crash:** removed the stale `GachaTradeUI.SetGachaTrade` UI wrapper so the original managed method runs.
- **Prestige ticket purchase crash:** deferred simulated purchase completion to the Unity main thread, matching real async billing behavior.
- **Purple event banners:** filtered dummy event rows `1038`/`1039` (`EventMissionUIdummy`) from EventUI while keeping schedules 84/85 available to hub lookups.
- **Update hardening:** embedded server now clears previously extracted `analysis` tables on `PYEMBED_VERSION` changes so tables re-extract from the newly installed APK.
- **Update hardening:** dummy event filter now verifies method entry bytes before attaching; mismatches are logged and skipped.

### Release Artifact
- `bd2-2.41.13-full.apk`
- Size: `544067706` bytes
- SHA-256: `15115D716C611EF2BA37CD76F93158ECB06A749538FC7A3851CBCEA0251D51E7` (rebuilt with the Cash Shop GC-root fix; supersedes `A68F76CC...`)
