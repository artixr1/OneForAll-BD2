# Troubleshooting Playbooks

Concrete recipes for recurring OneForAll BD2 issues. Commands are CLI form; every command
is also available as an MCP tool (`bd2_*`). Start with `bd2 doctor` and `bd2 guide`.

---

## 1. Game crashes / closes / ANR

```powershell
bd2 doctor
bd2 logs --lines 800 --cat crash,anr,native_error,activation_failed,python_error --dropbox
bd2 monitor --minutes 9
```

Look for: `FATAL EXCEPTION`, `Abort message`, `signal N (SIG...)`, `exited due to signal N`,
`libsigchain(...)` signal stacks, `Assert&Exception`, `python.stderr`/`Traceback`, PID changes
(`APP PID CHANGED`), new dropbox entries for `com.neowizgames.game.browndust2`.

`bd2 doctor` / `bd2 logs` also report `recent_exits` from Android `ApplicationExitInfo`
(`dumpsys activity exit-info <pkg>`), which distinguishes real signal crashes
(`reason=SIGNALED status=11 -> SIGSEGV`, `6 -> SIGABRT`, ...) from user closes
(`USER REQUESTED / REMOVE TASK / FORCE STOP`) and package updates. For the native signal
stack, read the full logcat buffer:

```powershell
adb logcat -d -b all -v time | Select-String 'libsigchain.*signal|exited due to signal'
```

`libsigchain` frames show the faulting `pc` offsets inside `libil2cpp.so`; map them with
`bd2 dump search` / `bd2 dis --rva 0x<pc>` and resolve call sites from the disassembly.

Then classify:
- `BD2Patch: activation failed` -> playbook 2.
- Python traceback -> playbook 3.
- `NullReferenceException` / `Assert&Exception` in a known UI -> inspect the corresponding
  hooked method (`bd2 hooks list`, `bd2 dis --method ...`) and recent patch changes.
- `not found atlas` -> playbook 4 (dummy event) or missing UI asset.
- Crash immediately after clicking a purchase -> playbook 6.
- Crash when opening/closing gacha exchange -> playbook 7.

Reproduce with logcat tail: `bd2 logs --cat crash --lines 200`, then `bd2 ui shot`.

---

## 2. "activation failed" (patch layer refused to install)

The profile is fail-closed: every method/guard must match class, signature, RVA and entry
bytes, and required features must resolve.

```powershell
bd2 hooks verify                 # same engine as preflight on current workspace
bd2 preflight | ConvertFrom-Json | Select-Object ok, ready, unresolved
bd2 profile verify
```

- `entry_bytes_mismatch` / `guard FAIL`: profile is pinned to a different `libil2cpp.so`
  than the workspace target, or the method prologue changed.
- `class_not_found`: stale namespace path (the remapper/verify tolerates stale paths only
  when the old RVA still lands on a matching method, e.g. `NeonHttp/Data`).
- `script_hooks` / `field_hooks` non-OK: update `patcher/make_patch13.js` and
  `bd2tool/registry.json` (playbook 4/5 show how).
- On a new game version: run `bd2 preflight` then `bd2 profile remap` (see `AGENTS.md`).

After fixing, rebuild: `bd2 build --dry-run`, `bd2 build`, `bd2 install --launch`,
`bd2 smoke`.

---

## 3. Stuck on login / server not answering

```powershell
bd2 logs --cat python_error,server_started --lines 600
bd2 rpc probe --path /
bd2 server check
bd2 tables status
```

- `http_port_closed` / `gateway_port_closed` in doctor -> embedded Python failed. Check
  `[bd2boot] START FAILED`, traceback lines, or missing `pyserver.zip` in the APK
  (`bd2 apk verify`).
- `[gateway_local] error` -> local Neon/auth shim issue in `pyembed/gateway_local.py`.
- `bd2 server check` syntax errors -> fix server source, sync repo `server/` to workspace
  `server_source`, bump `PYEMBED_VERSION`, rebuild.
- Tables missing/stale -> `bd2 tables status`; refresh with `bd2 tables stage --apply`;
  bump `PYEMBED_VERSION` so the phone clears extracted `analysis` tables on next launch.
- `bd2 rpc probe` uses `adb forward` (diagnostic only); if HTTP answers, the server is alive.

---

## 4. Dummy event banner / magenta atlas / `not found atlas`

Dummy event rows `1038`/`1039` (`EventMissionUIdummy`) must stay active in server
schedules 84/85 for event-hub lookups, but be filtered out of the client EventUI list.

```powershell
bd2 live-ops validate
bd2 hooks show eventDummyFilter
bd2 hooks verify
bd2 logs --grep "hid dummy|BD2EventFilter"
```

- `live-ops validate` must report schedules 84/85 active for EventIds 1038/1039 and all
  hub `EventUid` schedule refs present.
- `eventDummyFilter` registry hook must be `OK` (RVA `0x4F8DDF4`, 32-byte entry guard
  `ff8301d1fe6f01a9fa6702a9f85f03a9f65704a9f44f05a9537f02d0f92402f0`).
- If logs show `BD2EventFilter: entry bytes mismatch ... skipping dummy event filter`,
  the method moved/changed. Re-derive it:
  1. `bd2 preflight` shows `hook:eventDummyFilter` CHANGED/UNKNOWN (old dump structural match).
  2. Find the new getter: `bd2 dump search EventTable` or inspect the helper class from the
     old RVA with `bd2 dis --rva 0x4F8DDF4 --no-symbols` and `bd2 xref`.
  3. Update `getEventListRva` + `getEventListBytes` in `patcher/make_patch13.js` and
     `method.rva` / `method.entry_bytes` in `bd2tool/registry.json`.
- Keep `dummy_event_ids` (`[1038, 1039]`) in registry in sync with the script's
  `dummyEventIds`.

---

## 5. Shop / package banner blank or crash on click (`bannerUpdateOwner`)

`PackageUIBannerLoopScrollItem` owns a `PackageUI` field at offset `0x118` whose name is
re-randomized each update. A stale name makes the Frida stale-UI guard skip `UpdateData`,
leaving banners zeroed.

```powershell
bd2 hooks show bannerUpdateOwner
bd2 hooks verify
bd2 dump search PackageUIBannerLoopScrollItem --kind type
```

`preflight` reports `field_hooks.bannerUpdateOwner`:
- `OK`: name matches registry `expected_js`.
- `REMAP`: it returns `actual_name` + `suggested_js`. Update:
  - `bannerOwner13` in `patcher/make_patch13.js`, and
  - `expected_js` in `bd2tool/registry.json`.
Then `bd2 hooks verify` must be green; rebuild and install.

If logs contain `skipped stale UI callback`, run `bd2 logs --cat stale_ui` to find which
UI field/guard is stale.

---

## 6. Purchase closes app / rewards missing

Local purchases synthesize a Play Billing result; the completion callback must run
asynchronously on the Unity main thread (`Il2Cpp.mainThread.schedule`), otherwise the
shop popup re-enters mid-click and aborts.

```powershell
bd2 logs --cat local_purchase,local_purchase_error --lines 300
bd2 apk verify   # script.contains_async_purchase must be true
bd2 hooks list | ConvertFrom-Json | Select-Object -ExpandProperty script_hooks
```

Expected log sequence: `BD2Patch: local purchase start` -> `scheduled` ->
`callback start` -> `done`. Errors show `local purchase callback error` with stack.

- `Price` stubs are `priceWithSymbol` / `priceOnly` registry hooks; `bd2 preflight` must
  report them OK. If CHANGED/UNKNOWN, update the RVAs/bytes in `make_patch13.js` near
  `profile.methods.priceWithSymbol = ...` and in `registry.json`.
- Server side: `shop_free=true`, direct rewards come from server purchase handlers. If
  rewards are missing, inspect server logs (`bd2 logs --grep "\[rewards\]|CashShopBuy"`)
  and the server purchase route.

---

## 7. Gacha exchange crash

The stale `ui("gachaTrade", ...)` wrapper was removed in `make_patch13.js` because the
new `GachaTradeUI.SetGachaTrade` takes a by-value struct and the wrapper threw before
calling the native method (leaving group id 0).

```powershell
bd2 apk verify      # script.profile.methods includes gachaTrade; script has no stale wrapper
bd2 profile verify  # gachaTrade method must be OK
```

If the crash returns on a new version, inspect `bd2 dis --method gachaTrade` and the
`gachaTradeGuard` regex in `make_patch13.js`; ensure the guard line is removed from the
base script body as expected.

---

## 8. Event story crash / missing event schedule

```powershell
bd2 live-ops validate
bd2 logs --cat crash --grep "Event|Schedule|Data not found"
```

Check server `config/live_ops.json` (`events.schedules`, `events.hubs`):
- Every event-hub `EventUid` that references a schedule must exist in `schedules`.
- Schedule rows need `Id`, `EventType`, `EventId`, `StartDate`, `EndDate`, `IsActive`.
- Windows should cover the hub's `StartTime`/`EndTime` so events resolve inside the hub.
Fix `live_ops.json` (tracked `server/config/` + workspace server source), bump
`PYEMBED_VERSION`, rebuild/reinstall. `bd2 live-ops validate` should pass with no errors.

---

## 9. Save state: verification, backup, reset

- On-device save lives at
  `/data/user/0/com.neowizgames.game.browndust2/files/bd2py/server/state/bd2.sqlite3`.
  The app is non-debuggable, so adb cannot read it directly. Verify preservation via logs
  (e.g. `Guest_32000001` login) and by keeping the same signing key for `adb install -r`.
- PC-side seed/state DB can be inspected/backed up/restored:

```powershell
bd2 save inspect
bd2 save query <table> --limit 20
bd2 save backup
bd2 save restore <backup.sqlite3>     # creates *.before-restore-* safety copy
```

- Preserve save across updates: same `local-bd2.jks` / alias; never uninstall.
- Reset device save: not possible via adb without root/debuggable build; clear app data
  from Android settings (or `pm clear` if allowed) and relaunch to re-seed from
  `seed_state` (embedded `pyserver.zip`). PC-side seed: `server/state/bd2.sqlite3` +
  `prepare_data.py` / `prepare_py.py`.

---

## 10. New official update

Follow `AGENTS.md` "Update workflow" and `docs/UPDATE_COMPATIBILITY.md` checklist. Tool
shortcuts:

```powershell
bd2 env
bd2 preflight
bd2 profile remap --old-profile <old> --old-dump <old dump> --old-elf <old so> --dump <new dump> --elf <new so> --version <v> --version-code <n> --out <new profile> --dry-run
bd2 profile remap ... # without --dry-run when clean
bd2 tables diff --old <old export> --new <new export> --count-rows
bd2 base check
bd2 server check
bd2 live-ops validate
```

`profile remap` fails closed: if `unresolved` is non-empty nothing is written. Review
`review_required` (currently `network_range`, which is not signature-derivable) and
`field_hooks[].suggested_js`. See `docs/TOOLING.md` for the validated 2.41.12 -> 2.41.13
remap result.

---

## 11. Device UI navigation

```powershell
bd2 ui size
bd2 ui shot --out D:\bd2-re\local-android\shots\now.png
bd2 ui tap 300 140 --shot-width 600   # coords measured on a 600-wide screenshot
bd2 ui swipe 1000 600 400 600
bd2 ui key KEYCODE_BACK
bd2 launch
```

Device is landscape `2688x1216`; physical pixel scale from a 600-wide screenshot is
~`4.48x`. Always view the screenshot before tapping; coordinates are physical pixels
unless `--shot-width` is provided.

---

## 12. Build, install, release

```powershell
bd2 apk verify
bd2 build --dry-run
bd2 build --skip-py-build        # when server bundle unchanged
bd2 install --launch
bd2 smoke
bd2 monitor --minutes 9
bd2 release                      # dry-run planner + verification
bd2 release --publish --notes docs\RELEASE_NOTES_vX.md
```

Signing credentials come from `BD2_KS_PASS` / `BD2_KEY_PASS` env vars or
`bd2tool/workspace.local.json` (`settings.ks_pass`, `settings.key_pass`); `bd2 build`
writes a secret-free `build-config.json` into `build_dir` for the helper scripts.
`bd2 monitor` is a native Python watcher that honors workspace config/serial (no
PowerShell needed). `release --publish` refuses to upload if `bd2 apk verify` fails;
it copies the APK to `D:\bd2-re\releases\OneForAll-BD2-<tag>.apk`, creates or updates
the GitHub release, uploads directly to `uploads.github.com`, and verifies size + SHA-256
digest server-side. Re-running `--publish` is safe: a matching asset is skipped, and a
replacement is uploaded under a temporary name before the old asset is removed.
