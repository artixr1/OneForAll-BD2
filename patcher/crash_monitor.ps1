param(
    [int]$DurationMinutes = 10,
    [string]$Repo = ''
)
# Legacy entry point: delegates to the native Python monitor (`bd2 monitor`), which honors
# bd2tool/workspace*.json + BD2_SERIAL/BD2_PATH_* (no hardcoded paths/package here).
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
Push-Location $repoRoot
try {
    & py -X utf8 -m bd2tool monitor --minutes $DurationMinutes
    $rc = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($rc -ne 0) { exit 2 }
exit 0
