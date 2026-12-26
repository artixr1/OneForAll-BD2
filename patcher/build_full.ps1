param(
    [string]$BaseUrl = 'http://127.0.0.1:15055',
    [string]$OutApk  = 'D:\bd2-re\local-android\bd2-2.41.13-full.apk',
    [string]$KeyAlias = 'bd2local',
    [string]$KsPass = $env:BD2_KS_PASS,
    [string]$KeyPass = $env:BD2_KEY_PASS,
    [switch]$SkipPyBuild,
    [switch]$NoInstall
)
$ErrorActionPreference = 'Stop'
if (-not $KsPass -or -not $KeyPass) { throw 'Set BD2_KS_PASS and BD2_KEY_PASS environment variables before building.' }
$root = 'D:\bd2-re'
$work = Join-Path $root 'local-android\build13'
$py   = Join-Path $root 'selfhost-pkg\x\BD2SelfHost\runtime\python\python.exe'
$bt   = Join-Path $root 'tools\android\bt\android-14'
$jdk  = Join-Path $root 'local-android\gradle-env\jdk\jdk-17.0.21.1+2'
$ks   = Join-Path $root 'local-android\local-bd2.jks'
$adb  = Join-Path $root 'adb\platform-tools\adb.exe'
$pyproj = Join-Path $root 'local-android\pyembed'
$pyapk  = Join-Path $pyproj 'app\build\outputs\apk\debug\app-debug.apk'

node (Join-Path $root 'local-android\make_patch13.js') $BaseUrl $work
if ($LASTEXITCODE -ne 0) { throw 'make_patch13 failed' }

if (-not $SkipPyBuild) {
    & $py (Join-Path $pyproj 'prepare_py.py')
    if ($LASTEXITCODE -ne 0) { throw 'prepare_py failed' }
    $env:JAVA_HOME = $jdk
    $env:ANDROID_HOME = 'D:\android-sdk'
    $env:ANDROID_SDK_ROOT = 'D:\android-sdk'
    Push-Location $pyproj
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & (Join-Path $root 'local-android\gradle-env\gradle\gradle-8.9\bin\gradle.bat') --no-daemon --console=plain assembleDebug
    $gradleRc = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    Pop-Location
    if ($gradleRc -ne 0) { throw 'gradle assembleDebug failed' }
}
if (-not (Test-Path $pyapk)) { throw "missing pyembed apk $pyapk" }

& $py (Join-Path $root 'tools\merge_apk_full.py') (Join-Path $work 'base-built.apk') $pyapk (Join-Path $work 'merged-unsigned.apk')
if ($LASTEXITCODE -ne 0) { throw 'merge_apk_full failed' }

& (Join-Path $bt 'zipalign.exe') -p -f 4 (Join-Path $work 'merged-unsigned.apk') (Join-Path $work 'merged-aligned.apk')
if ($LASTEXITCODE -ne 0) { throw 'zipalign failed' }

$env:JAVA_HOME = $jdk
& (Join-Path $bt 'apksigner.bat') sign --ks $ks --ks-key-alias $KeyAlias --ks-pass "pass:$KsPass" --key-pass "pass:$KeyPass" --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true --out $OutApk (Join-Path $work 'merged-aligned.apk')
if ($LASTEXITCODE -ne 0) { throw 'apksigner failed' }

Write-Host "Built $OutApk (server_url=$BaseUrl)"
if (-not $NoInstall) {
    & $adb install -r $OutApk
    if ($LASTEXITCODE -ne 0) { throw 'adb install failed' }
}
