# Patch the decoded official manifest to bootstrap-launcher layout (mirrors community manifest).
# Workspace paths come from BD2_BUILD_CONFIG (set by `bd2 build`/`bd2 base rebuild`) or the repo config.
import io
import json
import os
import re
import sys


def _deep_merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config():
    explicit = os.environ.get("BD2_BUILD_CONFIG")
    if explicit:
        with open(explicit, encoding="utf-8-sig") as f:
            return json.load(f)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.environ.get("BD2_REPO"),
        os.path.join(here, ".."),
        os.path.join(here, "..", ".."),
        os.path.join(here, "..", "OneForAll-BD2"),
        os.path.join(here, "..", "..", "OneForAll-BD2"),
    ]
    for cand in candidates:
        if not cand:
            continue
        cand = os.path.abspath(cand)
        cfg_dir = os.path.join(cand, "bd2tool")
        default = os.path.join(cfg_dir, "workspace.default.json")
        if not os.path.isfile(default):
            continue
        with open(default, encoding="utf-8-sig") as f:
            data = json.load(f)
        local = os.path.join(cfg_dir, "workspace.local.json")
        if os.path.isfile(local):
            with open(local, encoding="utf-8-sig") as f:
                data = _deep_merge(data, json.load(f))
        paths = data.setdefault("paths", {})
        for k in list(paths):
            env_val = os.environ.get("BD2_PATH_" + k.upper())
            if env_val:
                paths[k] = env_val
            v = paths[k]
            if isinstance(v, str) and v and not os.path.isabs(v) and (os.sep in v or "/" in v):
                paths[k] = os.path.normpath(os.path.join(cand, v.replace("\\", "/")))
        return data
    raise SystemExit("workspace config not found; run via `bd2 build` or set BD2_BUILD_CONFIG")


if "--check-config" in sys.argv[1:]:
    print(json.dumps(load_config(), indent=2))
    sys.exit(0)

P = load_config()["paths"]
off = P["dec_base_manifest"]
comm = P["community_manifest"]
s = io.open(off, encoding="utf-8").read()
c = io.open(comm, encoding="utf-8").read()

# extract community blocks
def block(text, start_pat):
    i = text.index(start_pat)
    j = text.index("</activity>", i) + len("</activity>")
    return text[i:j]
boot_block = block(c, '<activity android:configChanges=' if False else '<activity android:configChanges="density|fontScale|keyboard|keyboardHidden|layoutDirection|locale|mcc|mnc|navigation|orientation|screenLayout|screenSize|smallestScreenSize|touchscreen|uiMode" android:exported="true" android:hardwareAccelerated="true" android:label="@string/app_name" android:launchMode="singleTask" android:name="dev.bd2patch.BootstrapActivity"')
unity_comm = block(c, '<activity android:configChanges="density|fontScale|keyboard|keyboardHidden|layoutDirection|locale|mcc|mnc|navigation|orientation|screenLayout|screenSize|smallestScreenSize|touchscreen|uiMode" android:exported="false" android:hardwareAccelerated="true" android:label="@string/app_name" android:launchMode="singleTask" android:name="com.unity3d.player.UnityPlayerActivity"')

# official unity block (line-based)
i = s.index('<activity android:configChanges="density|fontScale|keyboard|keyboardHidden|layoutDirection|locale|mcc|mnc|navigation|orientation|screenLayout|screenSize|smallestScreenSize|touchscreen|uiMode" android:exported="true" android:hardwareAccelerated="true" android:label="@string/app_name" android:launchMode="singleTask" android:name="com.unity3d.player.UnityPlayerActivity"')
j = s.index("</activity>", i) + len("</activity>")
s = s[:i] + boot_block + "\n        " + unity_comm + s[j:]

# insert dev.bd2patch activities before </application>
extra = '''        <activity android:exported="false" android:name="dev.bd2patch.AccountLoginActivity"/>
        <activity android:exported="true" android:name="dev.bd2patch.AuthCallbackActivity">
            <intent-filter>
                <action android:name="android.intent.action.VIEW"/>
                <category android:name="android.intent.category.DEFAULT"/>
                <category android:name="android.intent.category.BROWSABLE"/>
                <data android:host="success" android:scheme="neo"/>
            </intent-filter>
            <intent-filter>
                <action android:name="android.intent.action.VIEW"/>
                <category android:name="android.intent.category.DEFAULT"/>
                <category android:name="android.intent.category.BROWSABLE"/>
                <data android:host="login" android:scheme="bd2uc"/>
            </intent-filter>
        </activity>
'''
k = s.rindex("    </application>")
s = s[:k] + extra + s[k:]

# strip split-only manifest attributes/meta
s = s.replace(' android:requiredSplitTypes="base__abi" android:splitTypes=""', '')
s = s.replace('        <meta-data android:name="com.android.vending.splits.required" android:value="true"/>\n', '')
s = re.sub(r'\s*<meta-data android:name="com\.android\.vending\.splits" android:resource="@xml/splits0"/>', '', s)

io.open(off, "w", encoding="utf-8", newline="\n").write(s)
print("patched manifest; length", len(s))
print("requiredSplitTypes left:", "requiredSplitTypes" in s, "| splits.required left:", "splits.required" in s, "| BootstrapActivity:", s.count("BootstrapActivity"))
