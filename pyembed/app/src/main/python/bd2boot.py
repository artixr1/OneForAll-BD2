# -*- coding: utf-8 -*-
"""Chaquopy entry point: install the Python server tree into writable app
storage and start the full BD2SelfHost game server on loopback."""
from __future__ import annotations

import os
import shutil
import sys
import time
import traceback
import zipfile

PYEMBED_VERSION = "bd2py-full-9"


def _find_data_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    home = os.environ.get("HOME") or ""
    cands = [
        os.path.join(here, "bd2bootdata"),
        os.path.join(home, "chaquopy", "AssetFinder", "app", "bd2bootdata"),
        os.path.join(home, "bd2bootdata"),
    ]
    if home and os.path.isdir(home):
        for root, dirs, files in os.walk(home):
            if "pyserver.zip" in files and os.path.basename(root) == "bd2bootdata":
                cands.append(root)
                break
            if root.count(os.sep) - home.count(os.sep) > 5:
                dirs[:] = []
    for c in cands:
        if os.path.isfile(os.path.join(c, "pyserver.zip")):
            return c
    raise RuntimeError("bd2bootdata not found; tried=" + repr(cands))


def _extract_zip(zip_path, dst):
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(dst)


def _install(data_dir, base):
    srv_dst = os.path.join(base, "server")
    marker = os.path.join(base, ".embed_version")
    need_sync = True
    try:
        with open(marker, encoding="utf-8") as f:
            need_sync = f.read().strip() != PYEMBED_VERSION
    except Exception:
        pass
    if need_sync or not os.path.isfile(os.path.join(srv_dst, "bd2_serve.py")):
        os.makedirs(srv_dst, exist_ok=True)
        # Remove old code/config/data/templates AND extracted tables (analysis) so tables
        # are re-extracted from the newly installed APK. Keep only the player save state and logs.
        for entry in os.listdir(srv_dst):
            if entry in ("state", "logs"):
                continue
            p = os.path.join(srv_dst, entry)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                try:
                    os.remove(p)
                except OSError:
                    pass
        _extract_zip(os.path.join(data_dir, "pyserver.zip"), srv_dst)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(PYEMBED_VERSION)
    state_dir = os.path.join(srv_dst, "state")
    os.makedirs(state_dir, exist_ok=True)
    if not os.path.isfile(os.path.join(state_dir, "bd2.sqlite3")):
        seed = os.path.join(data_dir, "seed_state")
        for fn in ("bd2.sqlite3", "users.json"):
            p = os.path.join(seed, fn)
            if os.path.isfile(p):
                shutil.copy2(p, os.path.join(state_dir, fn))
    os.makedirs(os.path.join(srv_dst, "logs"), exist_ok=True)
    return srv_dst


def start(apk_path="", files_dir=""):
    try:
        t0 = time.time()
        if files_dir:
            os.environ["HOME"] = files_dir
        base = os.path.join(files_dir or os.environ.get("HOME", "."), "bd2py")
        os.makedirs(base, exist_ok=True)
        data_dir = _find_data_dir()
        apk = apk_path or ""
        if not apk or not os.path.isfile(apk):
            try:
                with open("/proc/self/maps", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if "base.apk" in line and "/data/app/" in line:
                            apk = line.strip().split()[-1]
                            break
            except Exception:
                pass
        srv = _install(data_dir, base)
        export_dir = os.path.join(srv, "analysis", "export")
        os.makedirs(export_dir, exist_ok=True)
        os.environ["BD2_APK_PATH"] = apk
        os.environ["BD2_TABLES_ZIP"] = apk
        os.environ["BD2_EXPORT_DIR"] = export_dir
        os.environ["BD2_LOGS_DIR"] = os.path.join(srv, "logs")
        os.environ["BD2_USERS_JSON"] = os.path.join(srv, "state", "users.json")
        os.environ["BD2_SERVER_CONFIG"] = os.path.join(srv, "config", "server.json")
        os.chdir(srv)
        if srv not in sys.path:
            sys.path.insert(0, srv)
        print(f"[bd2boot] data_dir={data_dir} srv={srv} apk={apk} files={files_dir}", flush=True)
        import bd2_serve
        bd2_serve.run_server()
        print(f"[bd2boot] started in {time.time() - t0:.1f}s", flush=True)
    except Exception:
        print("[bd2boot] START FAILED:\n" + traceback.format_exc(), flush=True)
        raise
