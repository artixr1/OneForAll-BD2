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

The current scripts assume a workspace rooted at `D:\bd2-re`:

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
    build_full.ps1
    make_patch13.js
```

These paths are hardcoded in the current scripts and are part of the version-update work list.

## Standard Full Build (server + client patch)

Signing credentials are read from environment variables and are not stored in the repository:

```powershell
$env:BD2_KS_PASS = '<keystore password>'
$env:BD2_KEY_PASS = '<key password>'
powershell -NoProfile -ExecutionPolicy Bypass -File D:\bd2-re\local-android\build_full.ps1
```

This runs:

1. `node make_patch13.js http://127.0.0.1:15055 D:\bd2-re\local-android\build13`
2. `python pyembed\prepare_py.py`
3. Gradle `assembleDebug` in `pyembed`
4. `python tools\merge_apk_full.py build13\base-built.apk <pyembed-debug.apk> build13\merged-unsigned.apk`
5. `zipalign -p -f 4`
6. `apksigner sign` with v2/v3
7. `adb install -r`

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
# Offline profile validation against new dump/ELF
node D:\bd2-re\tools\verify_profile13.js

# APK manifest/hash/entry validation
python D:\bd2-re\tools\verify_apk13.py

# On-device crash monitor
powershell -NoProfile -ExecutionPolicy Bypass -File D:\bd2-re\local-android\crash_monitor.ps1 -DurationMinutes 9
```

## Release Packaging

Releases attach the signed APK to GitHub Releases; APKs are never committed.

```powershell
Copy-Item D:\bd2-re\local-android\bd2-2.41.13-full.apk D:\bd2-re\releases\OneForAll-BD2-v2.41.13.apk
gh release create v2.41.13 D:\bd2-re\releases\OneForAll-BD2-v2.41.13.apk `
  --repo artixr1/OneForAll-BD2 `
  --title "OneForAll BD2 v2.41.13" `
  --notes-file docs\RELEASE_NOTES_v2.41.13.md
```
