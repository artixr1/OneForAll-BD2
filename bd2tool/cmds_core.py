"""Core commands: env, doctor, logs, docs search, agent guide."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .config import Config, PKG_DIR, REPO_ROOT
from .util import Adb, run, sha256_file, human_mb

PROFILE13_UNICODE_SAFE = True

LOG_CATEGORIES: dict[str, str] = {
    "crash": r"FATAL EXCEPTION|Abort message|signal \d+ \(SIG|exited due to signal \d+|libsigchain.*signal \d+|Fatal signal \d+|reverting to SIG_DFL handler for signal \d+|am_crash|WIN DEATH|has died|Force finishing",
    "anr": r"ANR in ",
    "activation_failed": r"activation failed",
    "python_error": r"python\.stderr|Traceback \(most recent call last\)|\[bd2boot\] START FAILED|\[gateway_local\] error",
    "native_error": r"Assert&Exception|Data not found exception|NullReferenceException|CrashReporter Exception Catched|HandleException Catched|libsigchain.*#0[0-9] pc",
    "stale_ui": r"skipped stale UI callback",
    "event_filter_mismatch": r"BD2EventFilter: entry bytes mismatch|skipping dummy event filter",
    "dummy_event_hidden": r"hid dummy event mission row eventId=",
    "local_purchase_error": r"local purchase (callback error|schedule error|error)|BD2Patch: local purchase error",
    "local_purchase": r"BD2Patch: local purchase (start|scheduled|callback start|done)\b",
    "archive_error": r"BD2Archive: (list hook error|getHub hook error|setup error)",
    "archive_unlock": r"BD2Archive: enabled hub ",
    "atlas_missing": r"not found atlas",
    "server_started": r"\[bd2boot\] started|\[bd2_serve\]",
    "event_ui_enabled": r"EventUI\(Clone\) is Enable",
    "play_noise": r"Play Games Plugin|PlayCore|AssetPackServiceImpl|NeonMessageTokenResult",
}

CRITICAL_CATEGORIES = {
    "crash",
    "anr",
    "activation_failed",
    "python_error",
    "native_error",
    "event_filter_mismatch",
    "local_purchase_error",
    "archive_error",
    "stale_ui",
}


def classify_log_line(line: str) -> list[str]:
    return [name for name, rx in LOG_CATEGORIES.items() if re.search(rx, line)]


def _pkg_pids(adb: Adb, pkg: str) -> set[str]:
    pids = set()
    txt = adb.shell_text("pidof", pkg, timeout=15)
    for tok in re.split(r"\s+", txt.strip()):
        if tok.isdigit():
            pids.add(tok)
    return pids


def _line_belongs(line: str, pids: set[str], pkg: str) -> bool:
    if re.search(r"python\.(stdout|stderr)|BD2Patch|BD2Archive|BD2EventFilter|\[bd2boot\]|\[bd2_serve\]|\[gateway_local\]", line):
        return True
    if "browndust2" in line:
        return True
    for p in pids:
        if re.search(r"\(\s*" + re.escape(p) + r"\)", line):
            return True
    return False


def _summarize_matches(lines: list[str]) -> tuple[dict[str, list[str]], dict[str, int]]:
    matches: dict[str, list[str]] = {}
    counts: dict[str, int] = {}
    for ln in lines:
        for cat in classify_log_line(ln):
            counts[cat] = counts.get(cat, 0) + 1
            matches.setdefault(cat, []).append(ln)
    return matches, counts


def _tool_version(cmd: list[str], timeout: int = 10) -> str:
    res = run(cmd, timeout=timeout)
    text = (res.get("stdout") or "") + (res.get("stderr") or "")
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:200]
    return ""


# --------------------------------------------------------------------------
# env
# --------------------------------------------------------------------------
def cmd_env(cfg: Config) -> dict:
    paths = cfg.path_report()
    tool_checks: dict[str, dict] = {}
    checks = [
        ("adb", [cfg.path("adb"), "version"]),
        ("node", [cfg.path("node"), "--version"]),
        ("host_python", [sys.executable, "--version"]),
        ("runtime_python", [cfg.path("runtime_python"), "--version"]),
        ("java", [os.path.join(cfg.path("java_home"), "bin", "java.exe"), "-version"]),
    ]
    for name, cmd in checks:
        if not (os.path.isabs(cmd[0]) and os.path.exists(cmd[0])) and os.path.isabs(cmd[0]):
            tool_checks[name] = {"path": cmd[0], "exists": False, "version": "", "ok": False}
            continue
        res = run(cmd, timeout=15)
        tool_checks[name] = {
            "path": cmd[0],
            "exists": True,
            "ok": bool(res.get("ok") or res.get("rc") == 0),
            "version": _tool_version(cmd, timeout=15) if name in ("adb", "node", "host_python", "runtime_python") else (res.get("stdout", "") + res.get("stderr", "")).splitlines()[0][:200] if (res.get("stdout") or res.get("stderr")) else "",
        }

    adb = Adb(cfg)
    devices = adb.devices() if os.path.exists(adb.adb) else []

    signing = {
        "keystore_exists": os.path.exists(cfg.path("keystore")),
        "ks_pass_set": bool(cfg.setting("ks_pass")),
        "key_pass_set": bool(cfg.setting("key_pass")),
        "key_alias": cfg.setting("key_alias"),
    }

    missing_required = [k for k, v in paths.items() if v["exists"] is False and k in (
        "adb", "dump_json", "libil2cpp", "profile", "manifest_base", "script_base",
        "make_patch", "merge_apk", "base_built_apk", "server_source", "analysis_export",
        "stage_tables", "keystore", "zipalign", "apksigner", "apktool",
    )]

    out = {
        "ok": len(missing_required) == 0,
        "version": cfg.version(),
        "version_code": cfg.version_code(),
        "package": cfg.package(),
        "config_sources": [str(s) for s in cfg.sources],
        "config": cfg.redacted(),
        "paths": paths,
        "missing_required": missing_required,
        "tools": tool_checks,
        "signing": signing,
        "devices": devices,
        "device_selected": cfg.serial() or (devices[0]["serial"] if len(devices) == 1 else ""),
    }
    if missing_required:
        out["warnings"] = [f"missing required path: {k}" for k in missing_required]
        out["hint"] = "Run `bd2 env` after restoring the workspace artifacts (official splits, build outputs, keystore)."
    return out


# --------------------------------------------------------------------------
# doctor
# --------------------------------------------------------------------------
def cmd_doctor(cfg: Config, log_lines: int = 800) -> dict:
    adb = Adb(cfg)
    pkg = cfg.package()
    issues: list[dict] = []
    checks: dict = {}

    # adb / device
    adb_ok = os.path.exists(adb.adb)
    devices = adb.devices() if adb_ok else []
    online = [d for d in devices if d.get("state") == "device"]
    checks["adb"] = {"ok": adb_ok and bool(online), "path": adb.adb, "devices": devices}
    if not adb_ok:
        issues.append({"severity": "fail", "code": "adb_missing", "message": "adb binary not found", "hint": "Check paths.adb in bd2tool config."})
    elif not online:
        issues.append({"severity": "fail", "code": "no_device", "message": "no online adb device", "hint": "Connect the phone / authorize USB debugging, then run `bd2 doctor`."})

    if online:
        info = adb.package_info(pkg)
        pid = adb.pidof(pkg)
        checks["package"] = info
        checks["pid"] = pid
        if not info.get("installed"):
            issues.append({"severity": "fail", "code": "not_installed", "message": f"{pkg} is not installed", "hint": "Install the release APK with `bd2 install`."})
        else:
            if info.get("version_code") != cfg.version_code():
                issues.append({"severity": "warn", "code": "version_mismatch", "message": f"installed versionCode {info.get('version_code')} != expected {cfg.version_code()}", "hint": "Verify the installed APK matches the tool's game_version."})
        if not pid:
            issues.append({"severity": "warn", "code": "not_running", "message": "app process is not running", "hint": "Launch the game, or use `bd2 smoke` to launch and check boot."})

        # listening ports (best effort)
        port_map = {cfg.setting("http_port", 15055): "http", 15056: "http-alt", cfg.setting("gateway_port", 9900): "gateway"}
        ports = {p: {"name": name, "listening": None} for p, name in port_map.items()}
        tcp = adb.shell("cat", "/proc/net/tcp", "/proc/net/tcp6", timeout=20)
        if tcp.get("ok") and (tcp.get("stdout") or "").strip():
            listening = set()
            for line in tcp.get("stdout", "").splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[3] == "0A" and ":" in parts[1]:
                    try:
                        listening.add(int(parts[1].rsplit(":", 1)[1], 16))
                    except ValueError:
                        pass
            for p in ports:
                ports[p]["listening"] = p in listening
            if pid:
                if not ports.get(cfg.setting("http_port", 15055), {}).get("listening"):
                    issues.append({"severity": "warn", "code": "http_port_closed", "message": "loopback HTTP port not listening", "hint": "Check `bd2 logs --cat python_error`; the embedded server may have failed to start."})
                if not ports.get(cfg.setting("gateway_port", 9900), {}).get("listening"):
                    issues.append({"severity": "warn", "code": "gateway_port_closed", "message": "gateway port 9900 not listening", "hint": "Check `bd2 logs --cat python_error`."})
        checks["ports"] = ports

        # on-device state path (expected to be unreadable on non-debuggable builds)
        state_path = f"/data/user/0/{pkg}/files/bd2py/server/state/bd2.sqlite3"
        stat = adb.shell("ls", "-l", state_path, timeout=15)
        checks["device_save"] = {
            "path": state_path,
            "readable": bool(stat.get("ok") and "bd2.sqlite3" in stat.get("stdout", "")),
            "note": "non-debuggable app; expected unreadable without root. Use logs to verify save preservation (e.g. Guest_32000001)." if not (stat.get("ok") and "bd2.sqlite3" in stat.get("stdout", "")) else "",
        }
        checks["device_embed_version"] = {"value": "unknown (not logged/readable via adb)"}

        # logcat signals
        lc = adb.logcat(lines=log_lines)
        lines = lc.get("lines", [])
        app_lines = [ln for ln in lines if _line_belongs(ln, set(pid.split()) if pid else set(), pkg)]
        matches, counts = _summarize_matches(app_lines)
        checks["log_scan"] = {"lines_scanned": len(lines), "app_lines": len(app_lines), "counts": counts}
        checks["log_tail"] = app_lines[-25:]

        severity_map = {
            "crash": ("fail", "App crash/abort detected in recent logcat.", "Run `bd2 logs --cat crash` and inspect dropbox."),
            "anr": ("warn", "ANR detected.", "Run `bd2 logs --cat anr`."),
            "activation_failed": ("fail", "Patch activation failed (fail-closed profile/guard mismatch).", "Run `bd2 profile verify` and `bd2 preflight`."),
            "python_error": ("fail", "Python server error/traceback detected.", "Run `bd2 logs --cat python_error`."),
            "native_error": ("warn", "Native managed exception markers in logcat.", "Run `bd2 logs --cat native_error`."),
            "event_filter_mismatch": ("warn", "Dummy event filter guard skipped (entry bytes changed).", "Re-derive filter RVA/bytes via `bd2 hooks verify` / `bd2 preflight`."),
            "stale_ui": ("warn", "Stale UI callback skipped (field remap needed).", "Check `bd2 hooks list` / banner field preflight."),
            "local_purchase_error": ("warn", "Local purchase hook error.", "Run `bd2 logs --cat local_purchase_error`."),
            "archive_error": ("warn", "Archive hub hook error.", "Run `bd2 logs --cat archive_error`."),
        }
        # only recent lines matter (avoid resurrecting ancient crashes)
        recent_window = app_lines[-250:]
        recent_matches, recent_counts = _summarize_matches(recent_window)
        checks["recent_counts"] = recent_counts
        for cat, (sev, msg, hint) in severity_map.items():
            # event filter mismatch only matters if it is in the recent log tail
            if recent_counts.get(cat):
                issues.append({"severity": sev, "code": cat, "message": msg, "hint": hint, "count": recent_counts[cat]})

        # Android ApplicationExitInfo (distinguishes real crashes from user closes)
        exits = adb.exit_info(pkg, limit=5)
        checks["recent_exits"] = exits
        if exits:
            top = exits[0]
            if top.get("reason") == "SIGNALED" and top.get("signal") in ("SIGSEGV", "SIGABRT", "SIGBUS", "SIGILL"):
                issues.append({"severity": "warn", "code": "recent_native_crash",
                               "message": f"latest app exit: {top.get('signal')} (pid {top.get('pid')}, {top.get('timestamp')})",
                               "hint": "Run `bd2 logs --grep 'libsigchain|exited due to signal|SIGSEGV'` for the crash stack."})

        # startup markers
        started = [ln for ln in app_lines if re.search(r"\[bd2boot\] started|\[bd2_serve\]", ln)]
        checks["server_started_seen"] = bool(started)
        if pid and not started:
            issues.append({"severity": "info", "code": "no_start_marker", "message": "no [bd2boot] started marker in this logcat buffer", "hint": "Normal after log rotation; confirm via `bd2 logs --grep '\\[bd2boot\\]'`."})

    # local artifacts
    artifacts = {}
    for key in ("profile", "manifest_base", "base_built_apk", "out_apk"):
        try:
            p = cfg.path(key)
        except KeyError:
            continue
        if os.path.exists(p) and os.path.isfile(p):
            artifacts[key] = {"path": p, "bytes": os.path.getsize(p)}
        else:
            artifacts[key] = {"path": p, "exists": False}
    checks["local_artifacts"] = artifacts
    try:
        out_apk = cfg.path("out_apk")
        if os.path.exists(out_apk):
            artifacts["out_apk"]["sha256"] = sha256_file(out_apk)
    except Exception:  # noqa: BLE001
        pass

    fails = [i for i in issues if i["severity"] == "fail"]
    warns = [i for i in issues if i["severity"] == "warn"]
    status = "fail" if fails else ("warn" if warns else "ok")
    return {"ok": status != "fail", "status": status, "package": pkg, "checks": checks, "issues": issues}


# --------------------------------------------------------------------------
# logs
# --------------------------------------------------------------------------
def cmd_logs(cfg: Config, lines: int = 400, grep: str | None = None, categories: list[str] | None = None,
             app_only: bool = True, dropbox: bool = False, max_results: int = 200) -> dict:
    adb = Adb(cfg)
    pkg = cfg.package()
    pid = adb.pidof(pkg)
    lc = adb.logcat(lines=lines, grep=grep)
    if not lc.get("ok") and lc.get("rc") not in (0, None):
        return {"ok": False, "error": lc.get("stderr") or "adb logcat failed", "lines": []}
    raw = lc.get("lines", [])
    pids = set(pid.split()) if pid else set()
    lines_out = [ln for ln in raw if _line_belongs(ln, pids, pkg)] if app_only else raw
    matches, counts = _summarize_matches(lines_out)
    if categories:
        wanted = set(categories)
        lines_out = [ln for ln in lines_out if wanted & set(classify_log_line(ln))]
        matches = {k: v for k, v in matches.items() if k in wanted}
        counts = {k: v for k, v in counts.items() if k in wanted}
    out = {
        "ok": True,
        "pid": pid,
        "lines_scanned": len(raw),
        "lines_returned": len(lines_out),
        "counts": counts,
        "categories_present": sorted(matches.keys()),
        "lines": lines_out[-max_results:],
        "truncated": len(lines_out) > max_results,
        "recent_exits": adb.exit_info(pkg, limit=5),
    }
    if dropbox:
        entries = adb.dropbox_entries()
        relevant = []
        for e in entries[-15:]:
            if "browndust2" in e["line"] or e["tag"].startswith("data_app_"):
                body = adb.dropbox_print(e["tag"])
                if "browndust2" in body:
                    relevant.append({"timestamp": e["timestamp"], "tag": e["tag"], "excerpt": body[:4000]})
        out["dropbox_relevant"] = relevant
        out["dropbox_entries_seen"] = len(entries)
    return out


# --------------------------------------------------------------------------
# docs / guide
# --------------------------------------------------------------------------
def _doc_files() -> list[Path]:
    files: list[Path] = []
    for name in ("README.md", "CHANGELOG.md", "SECURITY.md", "AGENTS.md", "LICENSE"):
        p = REPO_ROOT / name
        if p.is_file():
            files.append(p)
    for sub in ("docs", str(PKG_DIR / "playbooks")):
        d = REPO_ROOT / sub if not os.path.isabs(sub) else Path(sub)
        if d.is_dir():
            files += sorted(p for p in d.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".json", ".txt"))
    seen, out = set(), []
    for p in files:
        rp = str(p.resolve())
        if rp not in seen:
            seen.add(rp)
            out.append(p)
    return out


def cmd_docs_list() -> dict:
    out = []
    for p in _doc_files():
        title = ""
        try:
            with open(p, encoding="utf-8-sig", errors="replace") as f:
                for ln in f:
                    if ln.startswith("#"):
                        title = ln.strip("# \r\n")
                        break
        except Exception:  # noqa: BLE001
            pass
        out.append({"path": str(p.relative_to(REPO_ROOT)).replace("\\", "/"), "bytes": p.stat().st_size, "title": title})
    return {"ok": True, "count": len(out), "files": out}


def cmd_docs_search(query: str, limit: int = 40, files_only: bool = False) -> dict:
    terms = [t.lower() for t in re.findall(r"[A-Za-z0-9_.\-/]+", query)]
    if not terms:
        return {"ok": False, "error": "empty query"}
    hits = []
    for p in _doc_files():
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        rel = str(p.relative_to(REPO_ROOT)).replace("\\", "/")
        if files_only:
            name_hit = any(t in rel.lower() for t in terms)
            body_hit = all(t in text.lower() for t in terms)
            if name_hit or body_hit:
                hits.append({"file": rel})
            continue
        for i, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            if all(t in low for t in terms):
                hits.append({"file": rel, "line": i, "text": line.strip()[:300]})
                if len(hits) >= limit * 3:
                    break
        if len(hits) >= limit * 3:
            break
    if len(hits) < limit:
        # fallback: any-term matches, ranked by number of terms matched
        scored = []
        for p in _doc_files():
            try:
                text = p.read_text(encoding="utf-8-sig", errors="replace")
            except Exception:  # noqa: BLE001
                continue
            rel = str(p.relative_to(REPO_ROOT)).replace("\\", "/")
            for i, line in enumerate(text.splitlines(), 1):
                low = line.lower()
                n = sum(1 for t in terms if t in low)
                if n:
                    scored.append((n, {"file": rel, "line": i, "text": line.strip()[:300]}))
        scored.sort(key=lambda x: -x[0])
        existing = {(h.get("file"), h.get("line")) for h in hits}
        for n, h in scored:
            if (h["file"], h["line"]) not in existing:
                hits.append({**h, "partial": True})
                if len(hits) >= limit:
                    break
    return {"ok": True, "query": query, "terms": terms, "count": len(hits), "hits": hits[:limit]}


def cmd_guide() -> dict:
    p = REPO_ROOT / "AGENTS.md"
    text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
    return {"ok": True, "path": str(p), "content": text}
