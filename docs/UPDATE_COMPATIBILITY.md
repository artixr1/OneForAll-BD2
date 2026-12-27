# Update Compatibility

This document records how the current patching stack behaves when a new Brown Dust 2 APK is released, and the manual/procedural steps required before a new build can be produced.

## Verdict

- **Server/Python layer:** largely update-safe. It does not depend on IL2CPP offsets; it only needs compatible client RPC/protobuf contracts and refreshed game tables.
- **Client patch layer:** pinned to 2.41.13 IL2CPP layout and obfuscated names. A new game build requires re-aligning the profile and re-checking version-specific Frida hooks.
- **Current tooling:** fail-closed and diagnosable, but not yet a one-command automatic updater.

## Compatibility Matrix

| Component | Update Compatibility | Required Action |
| --- | --- | --- |
| Chaquopy runtime / CPython 3.12 | High | Reuse; rebuild pyembed when server bundle changes |
| `bd2boot.py` embedded server sync | High | Bump `PYEMBED_VERSION` when files change |
| BD2SelfHost Python server | Medium-High | Re-test login/RPC; update routes/schema for new endpoints |
| Game tables (`analysis/export`, `bd2embedded`) | Medium | Re-export from new APK and re-embed |
| `live_ops.json` events/hubs | Low-Medium | Re-evaluate event/hub IDs, schedules, passes, overrides |
| Local APK signing key | High | Reuse same key to preserve save data across `adb install -r` |
| Bootstrap manifest/classes | Medium-High | Re-apply manifest patch; verify launcher layout still matches |
| Frida script base / bootstrap libs | Medium | Reuse unless Frida/Unity integration changes |
| `profile13.json` methods/guards | Low | Re-run dump/alignment to rebuild profile for new `libil2cpp.so` |
| `make_patch13.js` version hooks | Low | Re-derive RVAs and obfuscated field names for the new version |
| Event dummy filter (`0x4F8DDF4`) | Low | Re-derive method RVA/entry bytes or remove if no longer needed |

## Fail-Closed Behavior

- At startup, every profile method is validated for class, method name, parameter types, RVA, and entry bytes. Native guard byte patterns are also verified.
- Any mismatch triggers `activation failed`, preventing silent execution with wrong offsets.
- Required feature list is checked; missing features fail activation.
- Stale-UI wrappers log `skipped stale UI callback` if a remapped field is wrong; this can disable a feature or expose a crash path and must be audited each update.

## Pinned to 2.41.13

1. `patcher/build_full.ps1`: output name, work directory `build13`, external tool paths.
2. `pyembed/prepare_py.py`: `client_version = "2.41.13"`.
3. `patcher/make_patch13.js`:
   - requires `version_code === 241013`;
   - fixed RVAs for `GetProductMarketPriceWithSymbol` / `GetProductMarketPriceOnly`;
   - fixed obfuscated owner field name for `PackageUIBannerLoopScrollItem`;
   - `gachaTrade` guard regex;
   - event dummy filter RVA `0x4F8DDF4` + entry-byte guard + dummy event IDs `1038`/`1039`.
4. `tools/build_profile13.js`: hardcoded 2.41.13 hashes, native guard anchors, network range and return sites.
5. `tools/merge_apk_full.py`: hardcoded `official-2.41.13`, table staging paths.
6. `tools/patch_manifest13.py`: hardcoded decoded manifest paths and exact Unity activity attributes.

## Hardening Completed in v2.41.13

- **Stale table cache fix:** `bd2boot.py` no longer preserves `analysis/` during `PYEMBED_VERSION` sync. Old extracted tables are deleted and re-materialized from the newly installed APK; only `state/` and `logs/` are preserved.
- **Fail-safe event filter:** the dummy-event filter reads 32 bytes at the target RVA and only attaches if they exactly match 2.41.13 bytes; otherwise it logs a warning and skips the hook.

## Tooling Shortcuts

Use `bd2tool` (CLI `py -X utf8 -m bd2tool ...` or MCP `bd2_*` tools; see `docs/TOOLING.md`):

- `bd2 preflight` — per-hook status for a target dump/ELF (`OK`/`REMAP`/`CHANGED`/`UNKNOWN`).
- `bd2 profile remap --out <profile>` — deterministic remap from the previous profile/dump/ELF;
  fails closed when unresolved, writes only when clean.
- `bd2 tables diff` / `bd2 tables stage --apply` — table change review and staging.
- `bd2 base rebuild --apply` / `bd2 base check` — base APK rebuild and verification.
- `bd2 hooks list|show|verify` — registry coverage for script hooks and field hooks.
- `bd2 build` / `bd2 install --launch` / `bd2 smoke` / `bd2 monitor` / `bd2 release`.
- `bd2 live-ops validate` — structure and hub/schedule/EventTable reference checks.

## Update Checklist (Next APK)

1. Obtain new official splits and rebuild decoded base + patched manifest -> `base-built.apk`.
2. Run Il2CppDumper on new `libil2cpp.so` and `global-metadata.dat`.
3. Convert `dump.cs` to `dump.json`.
4. Map all profile methods/guards from the old profile to the new dump; regenerate `profile`.
5. Re-derive version-specific Frida hooks:
   - price method RVAs;
   - `PackageUIBannerLoopScrollItem` owner field;
   - event dummy filter RVA/bytes and dummy event IDs;
   - any `skipped stale UI callback` warnings.
6. Re-export common and pack tables from the new APK; refresh embedded table staging.
7. Update `client_version`, build paths/version constants, and `live_ops.json` schedule/hub overrides.
8. Bump `PYEMBED_VERSION`.
9. Build, install with `-r`, verify save state preserved.
10. Smoke test: login -> menu -> summon/gacha exchange -> shop purchase -> event tab -> event hub story/missions -> mail.
11. Run crash monitor (9 minutes) and inspect logcat for `activation failed`, `skipped stale UI`, `not found atlas`, `Assert&Exception`, `Data not found`.

## Toward a Non-AI Deterministic Updater

A rule-based patcher can automate routine updates without AI by matching methods/fields through metadata and structure (class skeleton, parameter/return types, field types, constants, call graph, normalized entry/body signatures), then regenerating the profile and running smoke tests. Novel protocol/flow changes still require new rules or manual work. See `docs/TODO.md`.
