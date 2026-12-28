"""Native Python crash monitor (replaces the PowerShell crash_monitor.ps1 loop).

Honors workspace config (adb path, serial, package, log/events paths) and stops early on
crash/abort/ANR/dropbox entries or when the app process exits / PID changes.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from .config import Config
from .util import Adb

INTEREST_PATTERNS = (
    r"FATAL EXCEPTION|AndroidRuntime|Abort message|signal [0-9]+ \(SIG|am_crash|am_anr|ANR in|"
    r"Assert&Exception|Data not found exception|NullReferenceException|CrashReporter Exception Catched|"
    r"HandleException Catched|python\.stderr|Traceback|Sending signal\. PID: \d+ SIG: 9|"
    r"exited due to signal|libsigchain.*signal [0-9]+|Fatal signal [0-9]+|"
    r"reverting to SIG_DFL handler for signal [0-9]+|err=[1-9-]|err=batch\[\d+items/[1-9]|"
    r"\[rewards\].*(fail|error)|Exception occured|Unhandled|WIN DEATH|has died|Force finishing"
)
HARD_PATTERNS = (
    r"FATAL EXCEPTION|Abort message|signal [0-9]+ \(SIG|Assert&Exception|python\.stderr|Traceback|"
    r"WIN DEATH|has died|ANR in com\.neowizgames|Sending signal\. PID: \d+ SIG: 9"
)
_DROPBOX_RX = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (data_app_\w+)")
_DROPBOX_BLOCK_SPLIT = re.compile(r"(?m)^(?=\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} data_app_)")
_INTEREST_RX = re.compile(INTEREST_PATTERNS)
_HARD_RX = re.compile(HARD_PATTERNS)
_FALLBACK_RX = re.compile(r"browndust2|python\.std|\[bd2boot\]|\[bd2_serve\]")


def _now_ts() -> str:
    now = time.time()
    return time.strftime("%H:%M:%S", time.localtime(now)) + f".{int((now % 1) * 1000):03d}"


def pid_from_output(text: str) -> str:
    """First numeric PID from `pidof` output (tolerates multiple PIDs / whitespace)."""
    m = re.match(r"^\s*(\d+)", text or "")
    return m.group(1) if m else ""


def is_interest(line: str) -> bool:
    return bool(_INTEREST_RX.search(line))


def is_hard(line: str) -> bool:
    return bool(_HARD_RX.search(line))


def line_belongs(line: str, pids: set[str], package: str) -> bool:
    """Whether a logcat line belongs to the app (by PID, package or embedded-server tags)."""
    if any(re.search(r"\(\s*" + re.escape(p) + r"\)", line) for p in pids):
        return True
    if package and package in line:
        return True
    base = package.rsplit(".", 1)[-1] if package else ""
    if base and base in line:
        return True
    return bool(_FALLBACK_RX.search(line))


def parse_dropbox_line(line: str) -> tuple[str, str] | None:
    m = _DROPBOX_RX.match((line or "").strip())
    return (m.group(1), m.group(2)) if m else None


def select_dropbox_block(text: str, ts: str, tag: str) -> str | None:
    """Pick the last block matching `<timestamp> <tag>` from `dumpsys dropbox --print`."""
    blocks = _DROPBOX_BLOCK_SPLIT.split(text or "")
    prefix = f"{ts} {tag}"
    hit = None
    for blk in blocks:
        if blk.startswith(prefix):
            hit = blk
    return hit.rstrip("\n") if hit is not None else None


def _append(path: str, line: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")


class _Files:
    def __init__(self, log_file: str, events_file: str) -> None:
        self.log_file = log_file
        self.events_file = events_file

    def log(self, msg: str) -> None:
        _append(self.log_file, f"[{_now_ts()}] {msg}")

    def event(self, msg: str) -> None:
        _append(self.events_file, f"[{_now_ts()}] {msg}")

    def raw_event(self, text: str) -> None:
        _append(self.events_file, text)


def run_monitor(cfg: Config, minutes: float = 9, adb: Adb | None = None,
                poll_seconds: float = 0.4, dropbox_interval: float = 5.0) -> dict:
    """Poll logcat + dropbox + pid for `minutes`; return a JSON-serializable summary."""
    pkg = cfg.package()
    adb = adb or Adb(cfg)
    if not os.path.exists(adb.adb):
        return {"ok": False, "error": f"adb not found: {adb.adb}", "duration_minutes": minutes,
                "hard_event_count": 0, "hard_events": [], "events": [], "event_lines": 0,
                "recent_exits": []}
    log_file = cfg.path("crash_log")
    events_file = cfg.path("crash_events")
    files = _Files(log_file, events_file)
    events_before = 0
    if os.path.exists(events_file):
        with open(events_file, "rb") as f:
            events_before = sum(1 for _ in f)

    def get_pid() -> str:
        return pid_from_output(adb.shell_text("pidof", pkg, timeout=15))

    def logcat_tail() -> list[str]:
        res = adb.run(["logcat", "-d", "-v", "brief", "-t", "800"], timeout=25)
        return [ln for ln in (res.get("stdout") or "").splitlines() if ln]

    def dropbox_list() -> list[str]:
        res = adb.shell("dumpsys", "dropbox", timeout=30)
        return (res.get("stdout") or "").splitlines()

    deadline = time.monotonic() + max(0.0, minutes) * 60.0
    last_pid = get_pid()
    pids: set[str] = {last_pid} if last_pid else set()
    seen: set[str] = set(logcat_tail())
    known_dropbox: set[str] = set()
    for dl in dropbox_list():
        d = dl.strip()
        if parse_dropbox_line(d):
            known_dropbox.add(d)
    last_dropbox_check = float("-inf")
    files.event(f"===== monitor run started {time.strftime('%Y-%m-%d %H:%M:%S')} pid={last_pid} =====")
    files.log(f"monitor start pid={last_pid} duration={minutes}m")

    hard = False
    reasons: list[str] = []
    new_event_lines: list[str] = []
    start_pid = last_pid

    while time.monotonic() < deadline:
        iter_start = time.monotonic()

        # 1) process PID tracking
        cur_pid = get_pid()
        if cur_pid != last_pid:
            if last_pid and not cur_pid:
                msg = f"APP PROCESS GONE (previous pid={last_pid})"
                files.log(msg)
                files.event(msg)
                hard = True
                reasons.append(msg)
            elif last_pid and cur_pid:
                msg = f"APP PID CHANGED {last_pid} -> {cur_pid} (previous process exited, app relaunched)"
                files.log(msg)
                files.event(msg)
                hard = True
                reasons.append(msg)
            else:
                files.log(f"APP STARTED pid={cur_pid}")
            last_pid = cur_pid
            if cur_pid:
                pids.add(cur_pid)

        # 2) logcat tail
        for ln in logcat_tail():
            if not is_interest(ln):
                continue
            if not line_belongs(ln, pids, pkg):
                continue
            if ln in seen:
                continue
            seen.add(ln)
            files.log(ln)
            files.event(ln)
            new_event_lines.append(ln)
            if is_hard(ln) and ((cur_pid and cur_pid in pids) or _FALLBACK_RX.search(ln)):
                hard = True
                reasons.append(ln)
        if len(seen) > 5000:
            seen.clear()

        # 3) dropbox new entries every ~5 seconds (or when already failing)
        now_mono = time.monotonic()
        if now_mono - last_dropbox_check >= dropbox_interval or hard:
            last_dropbox_check = now_mono
            for dl in dropbox_list():
                d = dl.strip()
                parsed = parse_dropbox_line(d)
                if not parsed or d in known_dropbox:
                    continue
                known_dropbox.add(d)
                files.log(f"NEW DROPBOX ENTRY: {d}")
                ts, tag = parsed
                res = adb.shell("dumpsys", "dropbox", "--print", tag, timeout=30)
                blk = select_dropbox_block(res.get("stdout") or "", ts, tag)
                if blk is not None:
                    files.raw_event(f"===== DROPBOX {ts} {tag} =====")
                    files.raw_event(blk)
                    if "browndust2" in blk or pkg in blk:
                        hard = True
                        reasons.append(f"DROPBOX {ts} {tag} for browndust2")

        if hard:
            break
        elapsed = time.monotonic() - iter_start
        sleep_for = poll_seconds - elapsed
        if sleep_for > 0:
            time.sleep(min(sleep_for, max(0.0, deadline - time.monotonic())))

    if hard:
        summary = "HARD EVENT DETECTED: " + " | ".join(reasons)
        files.log(summary)
        rc = 2
    else:
        files.log(f"monitor timeout, pid={last_pid}")
        summary = f"monitor ended: no hard crash event in {minutes}m (pid={last_pid})"
        rc = 0

    try:
        recent_exits = adb.exit_info(pkg, limit=5)
    except Exception:  # noqa: BLE001
        recent_exits = []
    return {
        "ok": not hard,
        "rc": rc,
        "duration_minutes": minutes,
        "start_pid": start_pid,
        "final_pid": last_pid,
        "hard_event_count": len(reasons),
        "hard_events": reasons[:30],
        "event_lines": len(new_event_lines),
        "events": new_event_lines[-80:],
        "events_file": events_file,
        "log_file": log_file,
        "events_file_lines_before": events_before,
        "summary": summary,
        "recent_exits": recent_exits,
        "monitor_engine": "python",
    }
