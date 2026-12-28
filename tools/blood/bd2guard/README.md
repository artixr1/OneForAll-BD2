# bd2guard (Blood pilot)

Native, dependency-free pre-build guard verifier written in Blood (`0.0.25`, pre-alpha).
It checks a profile JSON + hook registry against `libil2cpp.so` without loading the 130 MB
IL2CPP dump:

- `native_sha256` matches the ELF SHA-256 (`std.crypto.sha256`, cross-checked against
  Python `hashlib` via the profile's hash).
- Every `methods.<key>.entry_bytes` matches the ELF bytes at `rva` (ELF64 `PT_LOAD`
  vaddr -> file offset).
- Every `native_guards[].bytes` matches the ELF at `rva`.
- Optional: every `registry.json` `script_hooks[].method.entry_bytes` matches the ELF at `rva`.
- Tolerates UTF-8 BOM in profile/registry JSON.

Output is a single JSON object (same shape style as `bd2tool`) and exit code 0 (`ok`) / 1.

## Build & test

```powershell
cd tools\blood\bd2guard
blood test
blood check
blood lint
blood build --release -o "$env:TEMP\bd2guard.exe"
```

## Run

```powershell
& "$env:TEMP\bd2guard.exe" `
  D:\bd2-re\local-android\build13\profile13.json `
  D:\bd2-re\official-2.41.13\x\libs\lib\arm64-v8a\libil2cpp.so `
  D:\bd2-re\OneForAll-BD2\bd2tool\registry.json
```

Validated 2026-12-29 against v2.41.13: `56/56` methods, `58/58` guards, `5/5` registry
script hooks, `elf_sha256_ok=true`, ~135 ms (vs ~2.8 s for `bd2 profile verify`, ~8.5 s
for `bd2 preflight`). A single flipped entry-byte hex digit is reported as
`{"kind":"method","id":"domain","reason":"entry bytes mismatch"}` with exit code 1.

Not wired into `bd2tool` yet (optional pilot; dual-maintenance avoided). Blood is
pre-alpha, so keep `bd2 profile verify` / `bd2 preflight` as the source of truth.
