# TODO / Roadmap

## Next Priority

- [x] **Preflight update-compatibility checker** — `bd2 preflight` (per-hook
  `OK`/`REMAP`/`CHANGED`/`UNKNOWN`, identity/artifact checks, remap suggestions, `--strict`).
- [x] **Deterministic signature-driven profile remapper** — `bd2 profile remap`. Validated
  against the 2.41.12 -> 2.41.13 transition (56/56 methods, 58/58 guards, no unresolved).
  Fails closed on ambiguity. `network_range` is flagged `review_required` (not derivable).
- [x] **Version-parameterized build scripts** — `workspace.default.json` now uses repo-relative
  paths; `bd2 build`/`bd2 base rebuild` export secret-free `BD2_BUILD_CONFIG`; `make_patch13.js`,
  `prepare_py.py`, `merge_apk_full.py`, `patch_manifest13.py` read config (or `--check-config`)
  with no hardcoded host paths/version; `build_full.ps1` wraps `bd2 build`. Remaining
  version-pinned hook constants stay in `make_patch13.js`/`registry.json` (fail-closed).
- [ ] **Automated smoke tests** — `bd2 smoke` covers package/version, launch, loopback
  ports, and log assertions; extend with interactive UI flows (summon exchange, shop
  purchase, event list/hub, mailbox) driven by screenshots + `bd2 ui tap/shot`.

## Unified Agent Tooling (`bd2tool`)

- [x] CLI skeleton with JSON output + exit codes; workspace config with local overrides.
- [x] MCP stdio server (39 tools) registered in OpenCode config.
- [x] `env`, `doctor`, `logs`, `guide`, `docs list|search`.
- [x] Hook registry (`registry.json`: script hooks, field hooks, behaviors, data-driven IDs)
  and `hooks list|show|verify`.
- [x] `profile verify` + `preflight` + `profile remap`.
- [x] `tables status|diff|stage`, `base check|rebuild`, `apk verify`, `build`, `install`, `release`.
- [x] `dis`, `dump search`, `xref`; `server check`, `live-ops validate`; `save inspect|query|backup|restore`.
- [x] `rpc probe`, `smoke`, `monitor`, `ui size|shot|tap|swipe|key|launch`.
- [x] `AGENTS.md`, `docs/TOOLING.md`, `docs/PLAYBOOKS.md`.
- [x] Live device validation pass for v2.41.13 (`doctor`, `logs`, `rpc probe` dry checks,
  `ui shot/tap`, `smoke`, 9-minute monitor; Cash Shop crash fix verified).
- [ ] Live device run of the new native Python monitor (`bd2 monitor --minutes 9`) — unit-tested
  with fake adb; phone was disconnected during the 2026-12-29 follow-up.
- [x] Real validation of `bd2 build --skip-py-build` (reproduced release hash
  `15115d716c611ef2ba37cd76f93158ecb06a749538fc7a3851cbcea0251d51e7`) and `bd2 release --publish`
  (matching-asset skip live; probe upload/digest/rename/delete live on the release).
- [ ] Real validation of `bd2 base rebuild --apply`, `bd2 tables stage --apply`, and a full
  non-skip Gradle build.
- [x] Unit/regression tests for `bd2tool` (`tests/test_bd2tool.py`, 23 tests, no proprietary
  artifacts/network) covering dump normalization, config/secret redaction, synthetic APK verify,
  monitor helpers/loops, GitHub release create/update/skip/failure, build config scripts, release dry-run.
- [ ] Optional golden fixture for `bd2 profile remap` with synthetic dump/ELF (needs proprietary-free
  fixture design; remap already covered by live 2.41.12 -> 2.41.13 validation).
- [x] Project audit + Blood feasibility pilot (`docs/AUDIT_2026-12-29.md`,
  `tools/blood/bd2guard`; optional, not wired into `bd2tool`).

## Update Tooling

- [ ] Auto-apply registry `field_hooks[].suggested_js` and `registry_script_hooks` remap
  info into `patcher/make_patch13.js` (currently reports suggestions; manual edit).
- [ ] Generate `bd2tool/registry.json` script/field hooks automatically for a new version
  from the remap report + new dump.
- [ ] Auto-derive event dummy filter RVA/entry bytes from new dump; keep dummy event IDs
  data-driven from EventTable/registry.
- [ ] Extract/refresh `analysis/export` and `bd2embedded` tables automatically from new APK
  splits (`tables diff`/`stage` exist; extraction from raw split assets still manual).
- [ ] Generate `live_ops.json` schedule/hub overrides from new reference data where possible.
- [ ] Automated release script (`bd2 release --publish`) supports create/update with verified direct
  upload; add optional commit/tag creation and notes template generation.
- [ ] Optional self-hosted CI for profile validation and APK integrity checks (no
  proprietary artifacts in public runners).

## Server / Runtime

- [ ] Audit RPC/schema coverage against 2.41.13 endpoint list; document unsupported/new endpoints.
- [ ] Add server migration tests for save state across embedded version updates.
- [ ] Verify admin UI exclusion and secret handling in embedded bundle.
- [ ] Add config validation for embedded `server.json` / `live_ops.json` at startup.
- [ ] `server check`: add repo-server vs workspace-server drift detection (currently counts/syntax only).

## Documentation / Repo

- [ ] Add release notes template and update-version runbook (`docs/UPDATE_COMPATIBILITY.md` + `AGENTS.md` cover most).
- [ ] Document base APK decode/manifest-patch/rebuild procedure in detail.
- [ ] Keep changelog and compatibility matrix current per release.

## Done

- [x] Full embedded Python server via Chaquopy.
- [x] Loopback HTTP + gateway routing with Frida/IL2CPP patch layer.
- [x] Prestige ticket purchase crash fix (async main-thread completion).
- [x] Event story schedule and gacha exchange crash fixes.
- [x] Dummy event banner filter (events 1038/1039).
- [x] Clear extracted `analysis` tables on `PYEMBED_VERSION` sync.
- [x] Entry-byte guard for the raw-RVA event dummy filter.
- [x] Public GitHub repository and v2.41.13 release.
- [x] Unified agent CLI + MCP server, hook registry, preflight, deterministic remapper, playbooks.
- [x] Audit follow-up: portable repo-relative workspace config, config-driven build scripts,
  native Python crash monitor, digest-verified direct release upload (create/update/skip),
  apksigner `env:` secrets, regression tests, documented Blood pilot.
