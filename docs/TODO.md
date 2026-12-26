# TODO / Roadmap

## Next Priority

- [ ] **Preflight update-compatibility checker**
  - Input: new official APK directory/version + new Il2CppDumper output.
  - Output: per-hook status (`OK`, `REMAP`, `CHANGED`, `UNKNOWN`) for profile methods, guards, version-pinned RVAs, manifest layout, tables, and server protocol risks.
  - Must not require AI or modify the build.
- [ ] **Deterministic signature-driven profile remapper**
  - Resolve methods/fields by structural signatures instead of old names/RVAs.
  - Support obfuscated-name re-randomization via class/method skeleton, field types, call-graph and usage fingerprints.
  - Fail closed with an explicit remap report when ambiguous.
- [ ] **Version-parameterized build scripts**
  - Remove hardcoded `2.41.13` / `build13` / `official-2.41.13` paths.
  - Add a single version/config manifest for build inputs.
- [ ] **Automated smoke tests**
  - Boot/login, summon exchange, shop purchase, event list, event hub, mailbox.
  - Log assertions for activation feature list, stale UI callbacks, Python tracebacks, native crashes.

## Update Tooling

- [ ] Auto-remap `PackageUIBannerLoopScrollItem` owner field and other hardcoded script field names.
- [ ] Auto-derive event dummy filter RVA/entry bytes from new dump; make dummy-event handling data-driven from EventTable.
- [ ] Extract/refresh `analysis/export` and `bd2embedded` tables automatically from new APK splits.
- [ ] Generate `live_ops.json` schedule/hub overrides from new reference data where possible.
- [ ] Automated release script: checksum, tag, GitHub release, release notes.
- [ ] Optional self-hosted CI for profile validation and APK integrity checks (no proprietary artifacts in public runners).

## Server / Runtime

- [ ] Audit RPC/schema coverage against 2.41.13 endpoint list; document unsupported/new endpoints.
- [ ] Add server migration tests for save state across embedded version updates.
- [ ] Verify admin UI exclusion and secret handling in embedded bundle.
- [ ] Add config validation for embedded `server.json` / `live_ops.json` at startup.

## Documentation / Repo

- [ ] Add release notes template and update-version runbook.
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
- [x] Private GitHub repository and v2.41.13 release.
