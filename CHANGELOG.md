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
- SHA-256: `A68F76CC5095E3EC20164559C0EA5FD48E38DADD0F6783A02AB384135A95B6E3`
