# Patch official 2.41.13 decoded manifest to bootstrap-launcher layout (mirrors community manifest)
import re, sys, io
off = r"D:\bd2-re\official-2.41.13\dec_base\AndroidManifest.xml"
comm = r"D:\bd2-re\apk\dec\AndroidManifest.xml"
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
