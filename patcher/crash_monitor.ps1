param(
    [int]$DurationMinutes = 10,
    [string]$LogFile = 'D:\bd2-re\local-android\crash_monitor.log',
    [string]$EventsFile = 'D:\bd2-re\local-android\crash_events.log'
)
$ErrorActionPreference = 'SilentlyContinue'
$adb = 'D:\bd2-re\adb\platform-tools\adb.exe'
$pkg = 'com.neowizgames.game.browndust2'
$deadline = (Get-Date).AddMinutes($DurationMinutes)

function W([string]$msg) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss.fff'), $msg
    Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
}
function E([string]$msg) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss.fff'), $msg
    Add-Content -LiteralPath $EventsFile -Value $line -Encoding UTF8
}
function Get-Pid {
    $p = (& $adb shell pidof $pkg 2>$null | Out-String).Trim()
    if ($p -match '^\d+') { return ($p -split '\s+')[0] } else { return '' }
}

# ---- snapshot existing dropbox entries so only new ones are reported ----
$knownDropbox = New-Object 'System.Collections.Generic.HashSet[string]'
$dropboxLines = & $adb shell dumpsys dropbox 2>$null
foreach ($dl in $dropboxLines) {
    if ($dl -match '^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} data_app_') { [void]$knownDropbox.Add($dl.Trim()) }
}
$lastDropboxCheck = [datetime]::MinValue

# ---- logcat filtering ----
$interest = 'FATAL EXCEPTION|AndroidRuntime|Abort message|signal [0-9]+ \(SIG|am_crash|am_anr|ANR in|Assert&Exception|Data not found exception|NullReferenceException|CrashReporter Exception Catched|HandleException Catched|python\.stderr|Traceback|Sending signal\. PID: \d+ SIG: 9|exited due to signal|libsigchain.*signal [0-9]+|Fatal signal [0-9]+|reverting to SIG_DFL handler for signal [0-9]+|err=[1-9-]|err=batch\[\d+items/[1-9]|\[rewards\].*(fail|error|错误|失败)|Exception occured|Unhandled|WIN DEATH|has died|Force finishing'
$seen = New-Object 'System.Collections.Generic.HashSet[string]'
$pids = New-Object 'System.Collections.Generic.HashSet[string]'
$lastPid = Get-Pid
if ($lastPid) { [void]$pids.Add($lastPid) }
# preload current tail into seen so historic lines do not trigger immediately
$pre = & $adb logcat -d -v brief -t 800 2>$null
foreach ($pl in $pre) { if ($pl) { [void]$seen.Add($pl) } }
E "===== monitor run started $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') pid=$lastPid ====="
W "monitor start pid=$lastPid duration=${DurationMinutes}m"

$hardEvent = $false
$hardReasons = New-Object 'System.Collections.Generic.List[string]'

while ((Get-Date) -lt $deadline) {
    $iterStart = Get-Date

    # 1) process pid tracking
    $curPid = Get-Pid
    if ($curPid -ne $lastPid) {
        if ($lastPid -and -not $curPid) {
            $msg = "APP PROCESS GONE (previous pid=$lastPid)"
            W $msg; E $msg
            $hardEvent = $true
            $hardReasons.Add($msg)
        } elseif ($lastPid -and $curPid) {
            $msg = "APP PID CHANGED $lastPid -> $curPid (previous process exited, app relaunched)"
            W $msg; E $msg
            $hardEvent = $true
            $hardReasons.Add($msg)
        } else {
            $msg = "APP STARTED pid=$curPid"
            W $msg
        }
        $lastPid = $curPid
        if ($curPid) { [void]$pids.Add($curPid) }
    }

    # 2) tail logcat
    $lines = & $adb logcat -d -v brief -t 800 2>$null
    $newEvents = New-Object 'System.Collections.Generic.List[string]'
    foreach ($ln in $lines) {
        if ([string]::IsNullOrEmpty($ln)) { continue }
        if ($ln -notmatch $interest) { continue }
        $belongs = $false
        if ($pids.Count -gt 0) {
            foreach ($p in $pids) {
                if ($ln -match "\(\s*$p\)") { $belongs = $true; break }
            }
        }
        if (-not $belongs) {
            if ($ln -match 'browndust2' -or $ln -match 'python\.std' -or $ln -match '\[bd2boot\]' -or $ln -match '\[bd2_serve\]') { $belongs = $true }
        }
        if (-not $belongs) { continue }
        if ($seen.Add($ln)) {
            W $ln
            E $ln
            $newEvents.Add($ln)
            if ($ln -match 'FATAL EXCEPTION|Abort message|signal [0-9]+ \(SIG|Assert&Exception|python\.stderr|Traceback|WIN DEATH|has died|ANR in com\.neowizgames|Sending signal\. PID: \d+ SIG: 9') {
                if ($pids.Contains($curPid) -or $ln -match 'python\.std' -or $ln -match 'browndust2' -or $ln -match '\[bd2boot\]' -or $ln -match '\[bd2_serve\]') {
                    $hardEvent = $true
                    $hardReasons.Add($ln)
                }
            }
        }
    }
    if ($seen.Count -gt 5000) { $seen.Clear() }

    # 3) dropbox new entries every ~5 seconds
    if (((Get-Date) - $lastDropboxCheck).TotalSeconds -ge 5 -or $hardEvent) {
        $lastDropboxCheck = Get-Date
        $dbLines = & $adb shell dumpsys dropbox 2>$null
        foreach ($dl in $dbLines) {
            $d = $dl.Trim()
            if ($d -match '^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} data_app_') {
                if ($knownDropbox.Add($d)) {
                    W "NEW DROPBOX ENTRY: $d"
                    if ($d -match '^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (data_app_\w+)') {
                        $ts = $Matches[1]; $tag = $Matches[2]
                        $txt = (& $adb shell dumpsys dropbox --print $tag 2>$null) -join "`n"
                        $blocks = $txt -split '(?m)^(?=\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} data_app_)'
                        $blk = $blocks | Where-Object { $_ -like "$ts $tag*" } | Select-Object -Last 1
                        if ($blk) {
                            Add-Content -LiteralPath $EventsFile -Value "===== DROPBOX $ts $tag =====" -Encoding UTF8
                            Add-Content -LiteralPath $EventsFile -Value $blk -Encoding UTF8
                            if ($blk -match 'browndust2') {
                                $hardEvent = $true
                                $hardReasons.Add("DROPBOX $ts $tag for browndust2")
                            }
                        }
                    }
                }
            }
        }
    }

    if ($hardEvent) { break }

    $elapsed = ((Get-Date) - $iterStart).TotalMilliseconds
    $sleep = 400 - [int]$elapsed
    if ($sleep -gt 0) { Start-Sleep -Milliseconds $sleep }
}

if ($hardEvent) {
    $out = @('=== HARD CRASH EVENT(S) DETECTED ===') + $hardReasons + @('--- tail of events ---') + (Get-Content -LiteralPath $EventsFile -Tail 80 -ErrorAction SilentlyContinue)
    W ("HARD EVENT DETECTED: " + ($hardReasons -join ' | '))
    $out | ForEach-Object { Write-Output $_ }
    exit 2
} else {
    $out = @("=== monitor ended: no hard crash event in ${DurationMinutes}m (pid=$lastPid) ===")
    W ("monitor timeout, pid=$lastPid")
    $out | ForEach-Object { Write-Output $_ }
    exit 0
}
