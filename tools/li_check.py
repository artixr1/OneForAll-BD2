import zipfile, os
b = zipfile.ZipFile(r"D:\bd2-re\local-android\build13\base-built.apk")
print("base-built entries:", len(b.infolist()))
names = {i.filename for i in b.infolist()}
for n in ["AndroidManifest.xml","resources.arsc","classes.dex","classes2.dex","classes3.dex"]:
    i = b.getinfo(n) if n in names else None
    print("  ", n, (i.file_size, i.compress_type) if i else "MISSING")
s = zipfile.ZipFile(r"D:\bd2-re\official-2.41.13\split_config.arm64_v8a.apk")
print("config split entries:")
for i in s.infolist(): print("  ", i.filename, i.file_size, i.compress_type)
g = zipfile.ZipFile(r"D:\bd2-re\official-2.41.13\split_gpdeku.config.arm64_v8a.apk")
print("gpdeku config entries:", [(i.filename, i.file_size) for i in g.infolist()])
a = zipfile.ZipFile(r"D:\bd2-re\official-2.41.13\split_base_assets.apk")
import collections
ct = collections.Counter((i.compress_type) for i in a.infolist())
print("assets split compress types:", dict(ct), "total uncompressed MB:", round(sum(i.file_size for i in a.infolist())/1e6,1))
big = sorted(a.infolist(), key=lambda i:-i.file_size)[:8]
print("biggest assets:", [(i.filename, round(i.file_size/1e6,1), i.compress_type) for i in big])
