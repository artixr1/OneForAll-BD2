import zipfile
b = zipfile.ZipFile(r"D:\bd2-re\local-android\build13\base-built.apk")
o = zipfile.ZipFile(r"D:\bd2-re\official-2.41.13\com.neowizgames.game.browndust2-base.apk")
bn = {i.filename for i in b.infolist()}
on = {i.filename for i in o.infolist()}
miss = sorted(n for n in on - bn if not n.startswith("META-INF/"))
print("in official base not in base-built:", len(miss)); print(miss[:40])
extra = sorted(n for n in bn - on)
print("in base-built not official:", len(extra)); print(extra[:20])
# compare res entry counts
print("res counts", sum(1 for n in bn if n.startswith("res/")), sum(1 for n in on if n.startswith("res/")))
