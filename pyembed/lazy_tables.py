# -*- coding: utf-8 -*-
"""Lazy table extraction from the APK's assets/bd2embedded zip entries."""
from __future__ import annotations

import os
import threading
import zipfile

_LOCK = threading.RLock()


def _apk_path() -> str:
    return os.environ.get("BD2_TABLES_ZIP") or os.environ.get("BD2_APK_PATH") or ""


def _export_root() -> str:
    root = os.environ.get("BD2_EXPORT_DIR") or ""
    if not root:
        try:
            import gamedata._core as _core
            root = _core.EXPORT_ROOT
        except Exception:
            root = ""
    return os.path.abspath(root) if root else ""


def ensure_export_file(path) -> bool:
    """Extract a common/pack JSONL table from the APK zip on first use."""
    try:
        p = os.fspath(path)
    except Exception:
        return False
    if not p or p.endswith(".tmp") or os.path.exists(p):
        return False
    root = _export_root()
    apk = _apk_path()
    if not root or not apk or not os.path.isfile(apk):
        return False
    ap = os.path.abspath(p)
    if not (ap == root or ap.startswith(root + os.sep)):
        return False
    rel = os.path.relpath(ap, root).replace("\\", "/")
    if rel.startswith("common/"):
        member = "assets/bd2embedded/tables/" + rel[len("common/"):]
    elif rel.startswith("pack") and "/" in rel:
        member = "assets/bd2embedded/packtables/" + rel
    else:
        return False
    with _LOCK:
        if os.path.exists(ap):
            return True
        try:
            os.makedirs(os.path.dirname(ap), exist_ok=True)
            with zipfile.ZipFile(apk) as z:
                try:
                    data = z.read(member)
                except KeyError:
                    return False
            tmp = ap + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, ap)
            return True
        except Exception as e:
            print(f"[lazy_tables] extract failed {member}: {e}")
            return False
