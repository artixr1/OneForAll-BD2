# OneForAll BD2 v2.41.13

First private release of OneForAll BD2 — a PC-free, on-device Brown Dust 2 local server and Android patch stack.

## Highlights

- Full embedded BD2SelfHost Python server running on-phone via Chaquopy (CPython 3.12).
- No PC, root, Shizuku, or `adb reverse` required.
- Full event story archive access with event-hub schedule fixes.
- Free shop/premium/charge store purchases with direct delivery (`shop_free=true`), including Prestige Lucky Draw Ticket package purchases.
- Free premium pass, unlimited limited items except battlepass, cleared prior purchase counts.
- Gacha exchange crash and Prestige ticket purchase crash fixed.
- Cash Shop / menu SIGSEGV fixed: the local-purchase price table is now permanently GC-rooted so
  IL2CPP's incremental GC cannot collect/reuse it while `PlatformManager` still references it.
- Magenta dummy event banners fixed for The Void Granhildr / Rodev's Star entries while preserving event-hub schedules.
- Update hardening: stale extracted tables are cleared on embed version sync; raw-RVA event filter is entry-byte guarded.

## Install

```powershell
adb install -r OneForAll-BD2-v2.41.13.apk
```

Uninstall the Play Store build first if signatures differ.

## Artifact

- File: `OneForAll-BD2-v2.41.13.apk`
- Size: 544,067,706 bytes (518.9 MiB)
- SHA-256: `15115D716C611EF2BA37CD76F93158ECB06A749538FC7A3851CBCEA0251D51E7`
- Package: `com.neowizgames.game.browndust2`
- Version: 2.41.13 (241013)

## Notes

- First launch extracts the embedded server and game tables; subsequent launches are faster.
- Save data lives on-device and is preserved across updates signed with the same key.
- Client patch compatibility for future game updates is documented in `docs/UPDATE_COMPATIBILITY.md`.
