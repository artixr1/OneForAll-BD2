# Merge official 2.41.13 splits + bootstrap + full embedded Python (Chaquopy) into one APK
# usage: python merge_apk_full.py <base_built_apk> <debug_py_apk> <out_apk>
import os
import sys
import zipfile

base_built = sys.argv[1]
py_apk = sys.argv[2]
out_path = sys.argv[3]
off = r"D:\bd2-re\official-2.41.13"
comm = r"D:\bd2-re\apk\x"
b13 = r"D:\bd2-re\local-android\build13"
stage_tables = r"D:\bd2-re\local-android\embedded-server\stage\tables"
export_root = r"D:\bd2-re\selfhost-pkg\x\BD2SelfHost\analysis\export"

extra_files = [
    (os.path.join(comm, "classes4.dex"), "classes4.dex"),
    (os.path.join(comm, "lib", "arm64-v8a", "libbd2patch.so"), "lib/arm64-v8a/libbd2patch.so"),
    (os.path.join(comm, "lib", "arm64-v8a", "libbd2patch.config.so"), "lib/arm64-v8a/libbd2patch.config.so"),
    (os.path.join(b13, "libbd2patch.script.so"), "lib/arm64-v8a/libbd2patch.script.so"),
    (os.path.join(b13, "manifest.json"), "assets/bd2patch/manifest.json"),
]


def is_sig(name):
    if name == "stamp-cert-sha256":
        return True
    if name in ("META-INF/MANIFEST.MF", "META-INF/BNDLTOOL.SF", "META-INF/BNDLTOOL.RSA"):
        return True
    if name.startswith("META-INF/") and name.upper().endswith((".SF", ".RSA", ".DSA", ".EC")):
        return True
    return False


written = {}
out = zipfile.ZipFile(out_path, "w", allowZip64=True)


def write_bytes(name, data, compress_type=zipfile.ZIP_DEFLATED, level=6, external_attr=None):
    if name in written:
        raise RuntimeError("duplicate entry " + name)
    zi = zipfile.ZipInfo(name, date_time=(2026, 12, 26, 0, 0, 0))
    zi.compress_type = compress_type
    if compress_type == zipfile.ZIP_DEFLATED and level is not None:
        zi._compresslevel = level
    zi.external_attr = external_attr if external_attr is not None else (0o644 << 16)
    out.writestr(zi, data)
    written[name] = len(data)


def copy_entry(src_zip, info, newname=None, compresslevel=None):
    name = newname or info.filename
    if name in written:
        raise RuntimeError("duplicate entry " + name)
    data = src_zip.read(info.filename)
    zi = zipfile.ZipInfo(name, date_time=info.date_time)
    zi.compress_type = info.compress_type
    zi.external_attr = info.external_attr
    if compresslevel is not None:
        zi._compresslevel = compresslevel
    out.writestr(zi, data)
    written[name] = len(data)


# 1) base-built entries (manifest, resources.arsc, res, classes 1-3, assets/bin)
with zipfile.ZipFile(base_built) as z:
    for info in z.infolist():
        n = info.filename
        if n.endswith("/") or is_sig(n):
            continue
        copy_entry(z, info)

# 2) split_base_assets entries
with zipfile.ZipFile(os.path.join(off, "split_base_assets.apk")) as z:
    for info in z.infolist():
        n = info.filename
        if n.endswith("/") or n == "AndroidManifest.xml" or is_sig(n) or n.startswith("META-INF/"):
            continue
        copy_entry(z, info, compresslevel=1 if info.compress_type == 8 else None)

# 3) split_config.arm64_v8a entries (official libs)
with zipfile.ZipFile(os.path.join(off, "split_config.arm64_v8a.apk")) as z:
    for info in z.infolist():
        n = info.filename
        if not n.startswith("lib/arm64-v8a/") or n.endswith("/") or is_sig(n):
            continue
        copy_entry(z, info, compresslevel=1 if info.compress_type == 8 else None)

# 4) Chaquopy runtime pieces from the debug pyembed APK: classes5.dex + libs + assets/chaquopy
py_count = 0
with zipfile.ZipFile(py_apk) as z:
    for info in z.infolist():
        n = info.filename
        if n.endswith("/"):
            continue
        if n == "classes.dex":
            write_bytes("classes5.dex", z.read(n), zipfile.ZIP_DEFLATED, 6)
            py_count += 1
        elif n.startswith("lib/arm64-v8a/"):
            if n in written:
                raise RuntimeError("chaquopy lib collides with existing entry " + n)
            write_bytes(n, z.read(n), zipfile.ZIP_DEFLATED, 1)
            py_count += 1
        elif n.startswith("assets/chaquopy/"):
            write_bytes(n, z.read(n), zipfile.ZIP_DEFLATED, 6)
            py_count += 1
print("chaquopy entries:", py_count)

# 5) common table JSONL (lazily extracted by the embedded Python server from the APK)
table_count = 0
if os.path.isdir(stage_tables):
    for fn in sorted(os.listdir(stage_tables)):
        if not fn.endswith(".jsonl"):
            continue
        full = os.path.join(stage_tables, fn)
        write_bytes("assets/bd2embedded/tables/" + fn, open(full, "rb").read(), zipfile.ZIP_DEFLATED, 6)
        table_count += 1
print("common tables:", table_count)

# 6) per-pack table JSONL (field/quest/story tables, lazily extracted on demand)
pack_count = 0
for d in sorted(os.listdir(export_root)):
    if not (d.startswith("pack") and d[4:].isdigit()):
        continue
    pdir = os.path.join(export_root, d)
    if not os.path.isdir(pdir):
        continue
    for root_dir, dirs, files in os.walk(pdir):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        for fn in sorted(files):
            if not fn.endswith(".jsonl"):
                continue
            full = os.path.join(root_dir, fn)
            rel = os.path.relpath(full, export_root).replace("\\", "/")
            write_bytes("assets/bd2embedded/packtables/" + rel, open(full, "rb").read(), zipfile.ZIP_DEFLATED, 6)
            pack_count += 1
print("pack tables:", pack_count)

# 7) extras (patched bootstrap dex, patch libs/script/manifest)
for path, name in extra_files:
    if name in written:
        raise RuntimeError("extra collides with existing entry " + name)
    ct = zipfile.ZIP_DEFLATED
    lvl = 1 if name.endswith(".so") else 6
    write_bytes(name, open(path, "rb").read(), ct, lvl)

out.close()
print("merged entries:", len(written), "out size MB:", round(os.path.getsize(out_path) / 1e6, 1))
for k in ["AndroidManifest.xml", "resources.arsc", "classes.dex", "classes4.dex", "classes5.dex",
          "lib/arm64-v8a/libil2cpp.so", "lib/arm64-v8a/libpython3.12.so", "lib/arm64-v8a/libchaquopy_java.so",
          "lib/arm64-v8a/libbd2patch.so", "lib/arm64-v8a/libbd2patch.script.so",
          "assets/bd2patch/manifest.json", "assets/chaquopy/app.imy",
          "assets/bin/Data/Managed/Metadata/global-metadata.dat"]:
    print("  ", k, written.get(k, "MISSING"))
