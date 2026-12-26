import zipfile, hashlib, json, re
z = zipfile.ZipFile(r"D:\bd2-re\local-android\bd2-2.41.13-local.apk")
def sha(name):
    h = hashlib.sha256()
    with z.open(name) as f:
        while True:
            b = f.read(1 << 20)
            if not b: break
            h.update(b)
    return h.hexdigest()
m = json.loads(z.read("assets/bd2patch/manifest.json").decode("utf-8"))
print("manifest package", m["package"], "version_code", m["version_code"], "server", m["server_url"])
for e in m["library_files"]:
    n = "lib/arm64-v8a/" + e["name"]
    got = sha(n)
    print(" ", e["name"], "OK" if got == e["sha256"] else "MISMATCH " + got)
print("  global-metadata.dat", "OK" if sha("assets/bin/Data/Managed/Metadata/global-metadata.dat") == m["metadata_sha256"] else "MISMATCH")
print("  classes4.dex", "OK" if sha("classes4.dex") == m["bootstrap_dex"]["sha256"] else "MISMATCH")
print("  profile.native_sha256 == libil2cpp:", m["profile"]["native_sha256"] == [e["sha256"] for e in m["library_files"] if e["name"] == "libil2cpp.so"][0])
print("  profile.metadata_sha256 == manifest.metadata_sha256:", m["profile"]["metadata_sha256"] == m["metadata_sha256"])
print("  required_features:", m["profile"]["required_features"])
script = z.read("lib/arm64-v8a/libbd2patch.script.so").decode("utf-8")
line1 = script.split("\n", 1)[0]
cfg = json.loads(line1[len("globalThis.BD2_CONFIG = "):-1])
print("script cfg package/version/server/uc:", cfg["package"], cfg["version_code"], cfg["server_url"], cfg["user_center"])
print("script profile id:", cfg["profile"]["id"], "methods:", len(cfg["profile"]["methods"]), "guards:", len(cfg["profile"]["native_guards"]))
print("script sha matches lib:", hashlib.sha256(script.encode("utf-8")).hexdigest() == [e["sha256"] for e in m["library_files"] if e["name"] == "libbd2patch.script.so"][0])
print("entries:", len(z.namelist()), "testzip:", z.testzip())
