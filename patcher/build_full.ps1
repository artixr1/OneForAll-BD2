param(
    [string]$BaseUrl = '',
    [string]$OutApk  = '',
    [string]$KeyAlias = 'bd2local',
    [string]$KsPass = $env:BD2_KS_PASS,
    [string]$KeyPass = $env:BD2_KEY_PASS,
    [string]$Repo = '',
    [switch]$SkipPyBuild,
    [switch]$NoInstall
)
# Thin wrapper around `bd2 build` (canonical pipeline). All workspace paths/version come
# from bd2tool/workspace*.json + BD2_PATH_* env overrides; nothing is hardcoded here.
$ErrorActionPreference = 'Stop'

$candidates = @(
    $Repo,
    (Join-Path $PSScriptRoot '..'),
    (Join-Path $PSScriptRoot '..\OneForAll-BD2'),
    (Join-Path $PSScriptRoot '..\..\OneForAll-BD2')
)
$repoRoot = $null
foreach ($c in $candidates) {
    if ($c -and (Test-Path (Join-Path $c 'bd2tool\workspace.default.json'))) {
        $repoRoot = (Resolve-Path $c).Path
        break
    }
}
if (-not $repoRoot) { throw 'Cannot locate OneForAll-BD2 repo (pass -Repo <path>).' }

# Credentials: explicit params win; otherwise bd2 build uses BD2_KS_PASS/BD2_KEY_PASS or workspace.local.json.
if ($KsPass) { $env:BD2_KS_PASS = $KsPass }
if ($KeyPass) { $env:BD2_KEY_PASS = $KeyPass }
$env:BD2_KEY_ALIAS = $KeyAlias
$bd2Args = @('-X', 'utf8', '-m', 'bd2tool', 'build')
if ($BaseUrl) { $bd2Args += @('--base-url', $BaseUrl) }
if ($OutApk)  { $bd2Args += @('--out', $OutApk) }
if ($SkipPyBuild) { $bd2Args += '--skip-py-build' }
if (-not $NoInstall) { $bd2Args += '--install' }

Push-Location $repoRoot
try {
    & py @bd2Args
    $rc = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $rc
