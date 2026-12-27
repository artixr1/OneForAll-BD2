"""Shared helpers: subprocess execution, JSON/file IO, hashing, adb wrapper."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .config import Config


# --------------------------------------------------------------------------
# Process execution
# --------------------------------------------------------------------------
def run(cmd, timeout: int = 120, cwd=None, env=None, input_text: str | None = None) -> dict:
    """Run a command, capture output as UTF-8, never raise on non-zero exit."""
    exe = cmd[0]
    resolved = exe if os.path.isabs(exe) or os.sep in exe or "/" in exe else (shutil.which(exe) or exe)
    full_env = os.environ.copy()
    if env:
        full_env.update({k: str(v) for k, v in env.items() if v is not None})
    t0 = time.time()
    try:
        proc = subprocess.run(
            [resolved] + [str(c) for c in cmd[1:]],
            input=input_text.encode("utf-8") if input_text is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
            env=full_env,
        )
        out = proc.stdout.decode("utf-8", errors="replace")
        err = proc.stderr.decode("utf-8", errors="replace")
        return {
            "ok": proc.returncode == 0,
            "rc": proc.returncode,
            "stdout": out,
            "stderr": err,
            "duration_ms": int((time.time() - t0) * 1000),
        }
    except FileNotFoundError:
        return {"ok": False, "rc": 127, "stdout": "", "stderr": f"command not found: {exe}", "duration_ms": 0}
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = (exc.stderr or b"").decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {"ok": False, "rc": -1, "stdout": out, "stderr": f"timeout after {timeout}s", "duration_ms": int((time.time() - t0) * 1000)}


def run_bytes(cmd, timeout: int = 60) -> tuple[bool, bytes, str]:
    """Run a command and return raw stdout bytes (for screencap)."""
    exe = cmd[0]
    resolved = exe if os.path.isabs(exe) or os.sep in exe or "/" in exe else (shutil.which(exe) or exe)
    try:
        proc = subprocess.run([resolved] + [str(c) for c in cmd[1:]], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return proc.returncode == 0, proc.stdout, proc.stderr.decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return False, b"", str(exc)


# --------------------------------------------------------------------------
# JSON / files
# --------------------------------------------------------------------------
def read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(path, data) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def json_default(obj):
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, (set, tuple)):
        return list(obj)
    if isinstance(obj, bytes):
        return obj.hex()
    return str(obj)


def dumps(obj, pretty: bool = True) -> str:
    return json.dumps(obj, ensure_ascii=True, indent=2 if pretty else None, default=json_default)


def sha256_file(path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def human_mb(n) -> float:
    return round((n or 0) / 1e6, 2)


def mask(s: str, keep: int = 10) -> str:
    if not s:
        return ""
    return s[:keep] + "...(" + str(len(s)) + " chars)"


def ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


# --------------------------------------------------------------------------
# ADB wrapper
# --------------------------------------------------------------------------
_DEVICE_OPTS = {"shell", "logcat", "exec-out", "install", "forward", "pull", "push"}


class Adb:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.adb = cfg.path("adb")
        self.serial = cfg.serial()
        self._online_cache: tuple[float, bool] | None = None

    def base(self) -> list[str]:
        b = [self.adb]
        if self.serial:
            b += ["-s", self.serial]
        return b

    def has_online_device(self) -> bool:
        if not os.path.exists(self.adb):
            return False
        now = time.time()
        if self._online_cache and now - self._online_cache[0] < 2.0:
            return self._online_cache[1]
        devices = self.devices()
        if self.serial:
            online = any(d.get("serial") == self.serial and d.get("state") == "device" for d in devices)
        else:
            online = any(d.get("state") == "device" for d in devices)
        self._online_cache = (now, online)
        return online

    def run(self, args, timeout: int = 30) -> dict:
        args = list(args)
        if args and args[0] in _DEVICE_OPTS and not self.has_online_device():
            return {"ok": False, "rc": 1, "stdout": "", "stderr": "no online adb device", "duration_ms": 0}
        return run(self.base() + args, timeout=timeout)

    def shell(self, *args, timeout: int = 30) -> dict:
        return self.run(["shell"] + [str(a) for a in args], timeout=timeout)

    def shell_text(self, *args, timeout: int = 30) -> str:
        return self.shell(*args, timeout=timeout).get("stdout", "").strip()

    def devices(self) -> list[dict]:
        res = run([self.adb, "devices", "-l"], timeout=20)
        out = []
        for line in res.get("stdout", "").splitlines()[1:]:
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            extra = {}
            for tok in parts[2:]:
                if ":" in tok:
                    k, v = tok.split(":", 1)
                    extra[k] = v
            out.append({"serial": serial, "state": state, **extra})
        return out

    def pidof(self, package: str | None = None) -> str:
        pkg = package or self.cfg.package()
        txt = self.shell_text("pidof", pkg, timeout=15)
        m = re.match(r"^\d+", txt or "")
        return m.group(0) if m else ""

    def package_info(self, package: str | None = None) -> dict:
        pkg = package or self.cfg.package()
        info = {"package": pkg, "installed": False}
        res = self.shell("dumpsys", "package", pkg, timeout=25)
        text = res.get("stdout", "")
        if not text or "Unable to find package" in text:
            return info
        m = re.search(r"versionName=([^\s]+)", text)
        if m:
            info["installed"] = True
            info["version_name"] = m.group(1)
        m = re.search(r"versionCode=(\d+)", text)
        if m:
            info["version_code"] = int(m.group(1))
        m = re.search(r"lastUpdateTime=([^\n]+)", text)
        if m:
            info["last_update_time"] = m.group(1).strip()
        m = re.search(r"firstInstallTime=([^\n]+)", text)
        if m:
            info["first_install_time"] = m.group(1).strip()
        m = re.search(r"codePath=([^\s]+)", text)
        if m:
            info["code_path"] = m.group(1).strip()
        m = re.search(r"signatures=\[[^\]]*\]", text)
        return info

    def wm_size(self) -> tuple[int, int] | None:
        txt = self.shell_text("wm", "size", timeout=15)
        m = re.search(r"(\d+)x(\d+)", txt)
        return (int(m.group(1)), int(m.group(2))) if m else None

    def screencap(self, out_path: str, timeout: int = 40) -> dict:
        ok, data, err = run_bytes(self.base() + ["exec-out", "screencap", "-p"], timeout=timeout)
        if not ok or not data:
            return {"ok": False, "error": err or "empty screencap"}
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(data)
        return {"ok": True, "path": str(out_path), "bytes": len(data)}

    def tap(self, x: int, y: int) -> dict:
        return self.shell("input", "tap", x, y, timeout=15)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> dict:
        return self.shell("input", "swipe", x1, y1, x2, y2, ms, timeout=20)

    def keyevent(self, key: str) -> dict:
        return self.shell("input", "keyevent", key, timeout=15)

    def logcat(self, lines: int = 400, filterspecs: list[str] | None = None, grep: str | None = None, timeout: int = 30) -> dict:
        args = ["logcat", "-d", "-v", "time", "-t", str(lines)]
        if filterspecs:
            args += filterspecs
        res = self.run(args, timeout=timeout)
        out = res.get("stdout", "")
        all_lines = [ln for ln in out.splitlines() if ln.strip()]
        if grep:
            rx = re.compile(grep, re.IGNORECASE)
            all_lines = [ln for ln in all_lines if rx.search(ln)]
        return {"ok": res.get("ok", False), "rc": res.get("rc"), "lines": all_lines, "stderr": res.get("stderr", "")}

    _SIGNALS = {3: "SIGQUIT", 4: "SIGILL", 5: "SIGTRAP", 6: "SIGABRT", 7: "SIGBUS", 8: "SIGFPE",
                9: "SIGKILL", 11: "SIGSEGV", 15: "SIGTERM"}

    def exit_info(self, package: str | None = None, limit: int = 10) -> list[dict]:
        """Recent ApplicationExitInfo records (newest first): distinguishes real signal crashes from user closes."""
        pkg = package or self.cfg.package()
        txt = self.shell_text("dumpsys", "activity", "exit-info", pkg, timeout=25)
        if not txt or "ApplicationExitInfo" not in txt:
            return []
        parts = re.split(r"\n\s*ApplicationExitInfo #(\d+):", "\n" + txt)
        out = []
        for i in range(1, len(parts) - 1, 2):
            try:
                idx = int(parts[i])
            except ValueError:
                continue
            body = parts[i + 1]
            ts = re.search(r"timestamp=([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:.]+)", body)
            pid = re.search(r"pid=(\d+)", body)
            reason = re.search(r"reason=(\d+) \(([^)]+)\) subreason=(\d+) \(([^)]*)\) status=(\d+)", body)
            imp = re.search(r"importance=(\d+)", body)
            desc = re.search(r"description=([^\n]*?)(?:\s+(?:state|trace)=|$)", body)
            item = {"index": idx, "timestamp": ts.group(1) if ts else None, "pid": int(pid.group(1)) if pid else None}
            if reason:
                code = int(reason.group(5))
                item.update({
                    "reason_code": int(reason.group(1)), "reason": reason.group(2).strip(),
                    "subreason_code": int(reason.group(3)), "subreason": reason.group(4).strip(),
                    "status": code, "signal": self._SIGNALS.get(code) if reason.group(2).strip() == "SIGNALED" else None,
                })
            if imp:
                item["importance"] = int(imp.group(1))
            if desc and desc.group(1).strip() not in ("null", ""):
                item["description"] = desc.group(1).strip()[:200]
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def dropbox_entries(self, timeout: int = 30) -> list[dict]:
        txt = self.shell_text("dumpsys", "dropbox", timeout=timeout)
        out = []
        for line in txt.splitlines():
            m = re.match(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (data_app_\w+|system_app_\w+|SYSTEM_\w+)", line.strip())
            if m:
                out.append({"timestamp": m.group(1), "tag": m.group(2), "line": line.strip()})
        return out

    def dropbox_print(self, tag: str, timeout: int = 30) -> str:
        return self.shell_text("dumpsys", "dropbox", "--print", tag, timeout=timeout)
