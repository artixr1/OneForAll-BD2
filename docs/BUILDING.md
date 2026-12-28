# Building

## Important

The build is **not fully self-contained in this repository**. Official game binaries and generated artifacts are intentionally excluded. A build workstation needs the local workspace layout described below.

## Prerequisites

- Windows with PowerShell 7+ (or Windows PowerShell 5.1) and `adb` from Android platform-tools.
- Node.js (for `make_patch13.js`, profile tools).
- Python 3.x with standard library (for merge/profile helpers).
- Java 17 and Gradle 8.9, Android SDK/build-tools with `zipalign` and `apksigner`.
- Local Chaquopy-enabled Gradle project (`pyembed/`) with caches warmed.
- A local Android signing keystore.
- Official 2.41.13 APK splits and matching extracted metadata/dumps:
  - `base.apk`, `split_base_assets.apk`, `split_config.arm64_v8a.apk`
  - decoded base tree for manifest patching
  - `libil2cpp.so`, `global-metadata.dat`
  - Il2CppDumper output (`dump.cs`, `dump.json`, `script.json`)
- Bootstrap artifacts: `classes4.dex`, `libbd2patch.so`, `libbd2patch.config.so`, base Frida script `libbd2patch.script.so`.
- Prebuilt pyembed debug APK from the Chaquopy project.
- Exported game tables (`analysis/export`) and local embedded table staging.

## Expected Local Workspace

Scripts resolve paths from `bd2tool/workspace.default.json` (repo-relative `..\...`
paths resolved against the repo root) merged with `bd2tool/workspace.local.json` and
`BD2_PATH_*` env overrides. `bd2 build` exports a secret-free resolved
`build_dir/build-config.json` and passes it as `BD2_BUILD_CONFIG`; the Python/Node
helper scripts also discover the repo config on their own (`--check-config` prints
what they resolved). On this machine the workspace root is `D:\bd2-re`:

```text
D:\bd2-re\
  adb\platform-tools\adb.exe
  apk\x\                         # bootstrap/script base assets, base profile
  official-2.41.13\              # official splits, libil2cpp, metadata, dumps
  selfhost-pkg\x\BD2SelfHost\    # server source, python runtime, exported tables
  tools\                         # merge/profile tools
  local-android\
    local-bd2.jks                # local signing key (not committed)
    gradle-env\                  # Gradle/JDK cache (not committed)
    pyembed\                     # Chaquopy Android project
    build13\                     # generated build workspace (not committed)
    build_full.ps1               # thin wrapper around `bd2 build`
    make_patch13.js
  OneForAll-BD2\                 # this repo (bd2tool/workspace*.json live here)
```

To move the workspace, keep the directory layout and put the repo at
`<workspace>\OneForAll-BD2` (or override individual keys with `BD2_PATH_<KEY>` /
`workspace.local.json`). Only external host tools (`android_home`, `java_home`, etc.)
may need explicit overrides.

## Standard Full Build (server + client patch)

Signing credentials are read from environment variables and are not stored in the repository:

```powershell
$env:BD2_KS_PASS = '<keystore password>'
$env:BD2_KEY_PASS = '<key password>'
powershell -NoProfile -ExecutionPolicy Bypass -File D:\bd2-re\local-android\build_full.ps1
```

`build_full.ps1` is a thin wrapper around `bd2 build` (same pipeline; credentials may
also come from `workspace.local.json`). `bd2 build` runs:

1. `node make_patch13.js http://127.0.0.1:15055 <build_dir>`
2. `prepare_py.py` (client version from workspace `game_version`)
3. Gradle `assembleDebug` in `pyembed`
4. `merge_apk_full.py <base-built.apk> <pyembed-debug.apk> <merged-unsigned.apk>`
5. `zipalign -p -f 4`
6. `apksigner sign` with v2/v3 (`--ks-pass env:BD2_KS_PASS`, `--key-pass env:BD2_KEY_PASS`)
7. `adb install -r` (only with `--install`)

Output:

`D:\bd2-re\local-android\bd2-2.41.13-full.apk`

> Note: the PowerShell pipeline may report exit code 1 after a successful install due to tool stderr output. Verify via `dumpsys package` timestamp/version and `adb shell pidof`.

## Patch-Only Rebuild

If the server bundle did not change:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File D:\bd2-re\local-android\build_full.ps1 -SkipPyBuild
```

## Server/Config Change Sync

Whenever files under `pyembed/`, `server/`, embedded tables, or `live_ops.json` change, bump:

```python
PYEMBED_VERSION = "bd2py-full-9"
```

in `pyembed/app/src/main/python/bd2boot.py`. On next launch, the phone syncs the updated `pyserver.zip`, clears extracted `analysis` tables, and keeps `state/` (save) intact.

## Base APK Rebuild

`build13/base-built.apk` is produced from the official base + patched manifest:

1. Decode official base APK with apktool.
2. Patch decoded `AndroidManifest.xml` for `dev.bd2patch.BootstrapActivity` layout (see `tools/patch_manifest13.py` for the 2.41.13 variant).
3. Rebuild decoded tree with apktool into `base-built.apk`.
4. Verify `classes.dex`, `classes2.dex`, `classes3.dex` match official base; `tools/basediff.py` and `tools/li_check.py` are diagnostic helpers.

This base step is currently manual and version-specific.

## Verification

```powershell
# Offline profile / guard / APK validation (preferred)
bd2 preflight
bd2 profile verify
bd2 apk verify

# Tooling regression tests (no proprietary artifacts/network)
py -X utf8 -m unittest discover -s tests -v

# On-device crash monitor (native Python; honors workspace config + BD2_SERIAL)
bd2 monitor --minutes 9
# legacy wrapper delegates to the same implementation:
powershell -NoProfile -ExecutionPolicy Bypass -File D:\bd2-re\local-android\crash_monitor.ps1 -DurationMinutes 9
```

## Release Packaging

Releases attach the signed APK to GitHub Releases; APKs are never committed.

```powershell
bd2 release                      # dry-run: verify APK + checksum + upload plan
bd2 release --publish --notes docs\RELEASE_NOTES_v2.41.13.md
```

`--publish` creates or updates `v<version>`, uploads the APK directly to
`uploads.github.com` (stdlib HTTP, no `gh release upload` timeout), verifies size/digest
server-side, and skips the upload when the release already has a matching asset.
