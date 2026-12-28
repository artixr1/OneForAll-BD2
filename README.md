# OneForAll BD2

On-device, PC-free Brown Dust 2 local server and Android patch stack.

OneForAll BD2 embeds a full Python BD2SelfHost server inside the official Brown Dust 2 Android package using Chaquopy, then uses a version-pinned IL2CPP/Frida patch layer to redirect game traffic to `127.0.0.1` and enable local-play features. No root, Shizuku, or `adb reverse` is required.

> **Private project.** This repository contains integration and patching code only. Official game binaries, signing keys, generated tables, and save data are intentionally excluded.

## Current Release

| | |
| --- | --- |
| Version | **v2.41.13** |
| Package | `com.neowizgames.game.browndust2` |
| Version code | `241013` |
| Minimum Android | Android 8.0+ (validated on Android 16 / API 36, arm64-v8a) |
| APK size | 544,067,706 bytes (518.9 MiB) |
| SHA-256 | `15115D716C611EF2BA37CD76F93158ECB06A749538FC7A3851CBCEA0251D51E7` |
| Download | See the [v2.41.13 release](../../releases/tag/v2.41.13) |

## Features

- Full embedded BD2SelfHost Python server running on the phone via Chaquopy (CPython 3.12).
- Loopback HTTP (`127.0.0.1:15055` / `15056`) and TCP/UDP gateway (`9900`) — no PC stack.
- Complete event story archive access, including fixed event-hub schedule lookups.
- Local simulated purchases with direct reward delivery (`shop_free=true`), including the Prestige Lucky Draw Ticket package flow.
- Free premium pass; unlimited limited items except battlepass; prior purchase counts cleared.
- Local price stubs for the in-game shop UI.
- Asynchronous local-purchase completion on the Unity main thread (fixes prestige ticket purchase crash).
- Dummy event-mission rows filtered from EventUI (fixes magenta "dummy background" banners while keeping hub schedules intact).
- Crash monitor with logcat + dropbox + PID watcher (`bd2 monitor`, native Python; honors workspace config).
- Save state persists across APK updates signed with the same key.

## Installation

1. Use a 64-bit ARM Android device (validated on Nubia/RedMagic NX809J, Android 16).
2. If the official Play Store build is installed, uninstall it first (signature mismatch). Back up anything you need first.
3. Install the APK from the release page:
   ```powershell
   adb install -r OneForAll-BD2-v2.41.13.apk
   ```
4. Launch the app. On first start it extracts the embedded server and lazily materializes game tables from the APK.
5. No PC, root, Shizuku, or port forwarding is required after installation.

On first launch the embedded server seeds a local save at:

`/data/user/0/com.neowizgames.game.browndust2/files/bd2py/server/state/bd2.sqlite3`

## Architecture

```text
+---------------------------------------------------------------+
| Official Brown Dust 2 APK (patched manifest + bootstrap DEX)  |
|                                                               |
|  dev.bd2patch.BootstrapActivity                               |
|      |                                                        |
|      +--> Chaquopy / CPython 3.12                             |
|      |       bd2boot.py -> BD2SelfHost server                  |
|      |       HTTP 127.0.0.1:15055/15056, gateway 127.0.0.1:9900|
|      |                                                        |
|      +--> Frida/IL2CPP patch layer (libbd2patch)              |
|              URL routing, local purchases, archive unlock,     |
|              event/UI compatibility guards                    |
|                                                               |
|  UnityPlayerActivity (official game client)                   |
+---------------------------------------------------------------+
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full component and data-flow overview.

## Repository Layout

| Path | Purpose |
| --- | --- |
| `bd2tool/` | Unified agent CLI + MCP server, hook registry, workspace config |
| `patcher/` | APK build wrapper, Frida/IL2CPP patch generation, legacy crash-monitor wrapper |
| `pyembed/` | Chaquopy project, Python bootstrap, local gateway shim, lazy table extraction |
| `server/` | Embedded BD2SelfHost Python server source, config, schemas, templates |
| `tools/` | Profile alignment/verification, APK merge helpers, optional Blood pilot (`tools/blood/bd2guard`) |
| `tests/` | Stdlib regression tests (`py -X utf8 -m unittest discover -s tests -v`) |
| `docs/` | Architecture, build, update compatibility, tooling, playbooks, audit, roadmap |
| `AGENTS.md` | Agent-facing guide: command map, symptom→playbook routing, workflows |

## Unified Agent Tooling

`bd2tool` is a JSON-first CLI and MCP server covering troubleshooting, update
preflight, deterministic profile remapping, build/install/release, disassembly helpers,
server/save checks, and device smoke tests.

```powershell
py -X utf8 -m bd2tool env
py -X utf8 -m bd2tool doctor
py -X utf8 -m bd2tool preflight
py -X utf8 -m bd2tool logs --cat crash,python_error --dropbox
py -X utf8 -m bd2tool hooks list
py -X utf8 -m bd2tool profile remap --out <new-profile.json> --version <v> --version-code <n>
```

The same commands are exposed as MCP tools (`bd2_*`) when the `bd2` local MCP server is
registered in the client configuration. See [docs/TOOLING.md](docs/TOOLING.md),
[docs/PLAYBOOKS.md](docs/PLAYBOOKS.md), and [AGENTS.md](AGENTS.md).

## Build

The build requires local copies of the official APK splits, bootstrap native libraries, the Chaquopy debug APK, game table exports, and the local signing keystore. Those artifacts are not stored in this repository.

See [docs/BUILDING.md](docs/BUILDING.md).

## Update Compatibility

Client patches are pinned to 2.41.13 IL2CPP offsets and obfuscated names. A new game update requires re-running the profile alignment and re-checking version-pinned hooks. The server layer is largely version-independent.

See [docs/UPDATE_COMPATIBILITY.md](docs/UPDATE_COMPATIBILITY.md) for the compatibility audit and per-update checklist, and [docs/TODO.md](docs/TODO.md) for planned automation.

## Version History

See [CHANGELOG.md](CHANGELOG.md).

## Legal / Disclaimer

OneForAll BD2 is a private, personal-use interoperability project and is not affiliated with, endorsed by, or sponsored by Neowiz or the Brown Dust 2 development team. Brown Dust 2 and all related assets are the property of their respective owners. This repository does not distribute game binaries or assets; release APKs are private builds for personal use only and should not be redistributed.
