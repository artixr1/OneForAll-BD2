# Architecture

## Overview

OneForAll BD2 merges three layers into a single signed Android APK:

1. **Official Brown Dust 2 client** (`UnityPlayerActivity`, IL2CPP game code, assets, OBB-like split payloads).
2. **Embedded server runtime** — Chaquopy CPython 3.12 plus the BD2SelfHost Python server, started inside the same app process.
3. **Client patch layer** — bootstrap DEX, Frida gadget/script payload, patched manifest, and an IL2CPP profile that pins every hooked method.

No external PC or network service is required at runtime.

## Runtime Startup

```text
Launcher
  -> dev.bd2patch.BootstrapActivity
       -> PyBridge.start()
            -> bd2boot.py
                 -> install/sync pyserver.zip into files/bd2py/server
                 -> seed save state only if no bd2.sqlite3 exists
                 -> start bd2_serve.py (BD2SelfHost)
                      -> HTTP 127.0.0.1:15055 / 15056
                      -> TCP+UDP gateway 127.0.0.1:9900
       -> Frida/IL2CPP patch activation
            -> verify profile methods/guards against libil2cpp.so
            -> install hooks (routing, purchase, event/UI guards, archive unlock)
  -> UnityPlayerActivity (official client)
       -> game requests routed to loopback server
```

If any pinned profile method, guard, or required feature fails validation, activation fails closed rather than running with wrong offsets.

## Components

### Bootstrap and Manifest

- `dev.bd2patch.BootstrapActivity` replaces the exported launcher entry; `UnityPlayerActivity` remains present but non-exported.
- `classes4.dex` contains the bootstrap/py bridge classes.
- `libbd2patch.so` / `libbd2patch.config.so` provide the Frida runtime and bootstrap integration.
- The manifest is rebuilt from the decoded official base with the patched launcher layout.

### Embedded Server (`pyembed/` + `server/`)

- `prepare_py.py` stages the Python server into `pyembed/app/src/main/python/bd2bootdata`:
  - copies server modules, config, data profiles/templates;
  - injects `gateway_local.py` routing into `app.py`;
  - injects `lazy_tables.py` lookup into `gamedata/_core.py`;
  - copies a clean seed database snapshot (never the live save);
  - packs everything into `pyserver.zip`.
- `bd2boot.py` runs inside Chaquopy, extracts the server tree, and starts it.
  - `state/` and `logs/` survive server version syncs.
  - `analysis/` (extracted tables) is removed on version sync so tables are re-extracted from the newly installed APK.
- `gateway_local.py` serves the local Neon SDK/auth shim before normal RPC dispatch.
- `lazy_tables.py` materializes JSONL game tables on demand from APK zip entries under:
  - `assets/bd2embedded/tables/...`
  - `assets/bd2embedded/packtables/packN/...`

### Client Patch Layer (`patcher/` + `tools/`)

- `tools/parse_dump.js` converts Il2CppDumper `dump.cs` output into structured `dump.json`.
- `tools/align.js` and `tools/build_profile13.js` align the previous profile's methods to the new `dump.json`/`libil2cpp.so`, producing a versioned `profile13.json`.
- `tools/verify_profile13.js` and `tools/verify_apk13.py` validate profile RVAs/bytes, manifest hashes, and APK integrity offline.
- `patcher/make_patch13.js` takes the base Frida script (`apk/x/lib/arm64-v8a/libbd2patch.script.so`) and:
  - swaps in the new profile/config;
  - updates manifest/library hashes and metadata hash;
  - applies version-specific script fixes (purchase callback async completion, UI field remaps, event dummy filter);
  - writes patched script + manifest into `build13/`.
- `patcher/build_full.ps1` orchestrates profile generation, Python staging, Chaquopy Gradle build, APK merge, zipalign, signing, and `adb install -r`.

### APK Merge

`tools/merge_apk_full.py` produces the final universal APK from:

1. `build13/base-built.apk` — patched base (manifest, resources, classes1–3, base assets).
2. `official-<version>/split_base_assets.apk` — main Unity assets and data.
3. `official-<version>/split_config.arm64_v8a.apk` — official arm64 native libraries.
4. Chaquopy debug APK — `classes5.dex`, Python runtime libs, `assets/chaquopy/...`.
5. Embedded tables — common tables and pack tables as zip entries.
6. Patch payload — bootstrap DEX, patch libs, patched script, manifest.

Signing uses the local keystore (`local-android/local-bd2.jks`) with APK Signature Scheme v2/v3, preserving upgrade compatibility across builds.

## Data Flow

- Client network requests are intercepted by the Frida patch layer and redirected to `127.0.0.1:15055`.
- BD2SelfHost reads/writes the on-device SQLite save and emits game-table lookups lazily from the APK.
- Local purchases call into the client's platform purchase callback, which is deferred to the Unity main thread to mirror asynchronous billing and avoid UI re-entrancy crashes.
- Event UI reads client-side `EventTable` rows plus server `EventScheduleInfo`; the dummy filter removes the two placeholder event rows from the visible EventUI list without breaking hub schedule references.

## State and Upgrade Behavior

- Save state: `/data/user/0/com.neowizgames.game.browndust2/files/bd2py/server/state/bd2.sqlite3`.
- Embedded version marker: `.embed_version` inside `files/bd2py/`.
- Bumping `PYEMBED_VERSION` in `bd2boot.py` triggers server/config/data sync and table cache reset while preserving save state.
- Reinstalling an APK signed with the same key preserves app data.
