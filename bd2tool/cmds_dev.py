"""Development & test commands: disassembly, dump search, xref, server checks, save ops, RPC probe, UI, smoke."""
from __future__ import annotations

import json
import os
import re
import socket
import sqlite3
import struct
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import Config, REPO_ROOT
from .dump import Dump
from .elf import Elf
from .util import Adb, read_json, sha256_file, write_json
from .cmds_core import cmd_doctor, classify_log_line, _summarize_matches, _line_belongs


# --------------------------------------------------------------------------
# Disassembly / dump search / xref
# --------------------------------------------------------------------------
def _load_symbols(path: str) -> dict[int, str]:
    with open(path, encoding="utf-8-sig") as f:
        sj = json.load(f)
    addr2name: dict[int, str] = {}
    for key in ("ScriptMethod", "ScriptMetadataMethod"):
        for m in sj.get(key, []):
            addr = m.get("Address")
            if addr is not None:
                addr2name.setdefault(int(addr), m.get("Name") or m.get("Name") or "?")
    return addr2name


def cmd_dis(cfg: Config, rva: int | str | None = None, method: str | None = None, class_filter: str | None = None,
            size: int = 1600, only_calls: bool = False, max_insns: int = 400, no_symbols: bool = False) -> dict:
    try:
        from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"capstone unavailable: {exc}"}
    elf = Elf(cfg.path("libil2cpp"))
    label = ""
    if isinstance(rva, str):
        try:
            rva = int(rva, 16) if not rva.lower().startswith("0x") else int(rva, 16)
        except ValueError:
            return {"ok": False, "error": f"invalid rva: {rva}"}
    if method:
        try:
            profile = read_json(cfg.path("profile"))
            if method in profile.get("methods", {}):
                spec = profile["methods"][method]
                rva = int(spec["rva"])
                label = f"{method}: {spec.get('class')}.{spec.get('name')}"
        except Exception:  # noqa: BLE001
            profile = {}
        if rva is None:
            dump = Dump(cfg.path("dump_json"))
            q = method.lower()
            exact, partial = [], []
            for t in dump.types:
                fname = dump.full_name(t)
                if class_filter and class_filter.lower() not in fname.lower():
                    continue
                for m in t.get("methods", []):
                    nm = m.get("name") or ""
                    if not m.get("rva"):
                        continue
                    if nm == method:
                        exact.append({"class": fname, "name": nm, "rva": m["rva"], "params": m.get("params", [])})
                    elif q in nm.lower() or (class_filter is None and q in fname.lower()):
                        partial.append({"class": fname, "name": nm, "rva": m["rva"], "params": m.get("params", [])})
            cands = exact or partial
            if not cands:
                return {"ok": False, "error": f"method not found in dump: {method} (class filter: {class_filter})"}
            # dedupe by rva
            uniq = {}
            for c in cands:
                uniq.setdefault(c["rva"], c)
            cands = list(uniq.values())
            if len(cands) > 1:
                # prefer exact-name + UpdateData-style uniqueness only when one remains
                return {"ok": False, "error": "ambiguous method; refine with --class", "candidates": cands[:15]}
            c = cands[0]
            rva = int(c["rva"])
            label = f"{c['class']}.{c['name']}"
    if rva is None:
        return {"ok": False, "error": "provide --rva or --method"}
    if not elf.is_mapped(int(rva), 4):
        return {"ok": False, "error": f"rva 0x{int(rva):x} not mapped in libil2cpp"}

    syms: dict[int, str] = {}
    if not no_symbols:
        try:
            syms = _load_symbols(cfg.path("script_json"))
        except Exception:  # noqa: BLE001
            syms = {}
    sorted_addrs = sorted(syms)

    blob = elf.read(int(rva), min(size, 65536))
    cs = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    lines = []
    count = 0
    import bisect
    for ins in cs.disasm(blob, int(rva)):
        count += 1
        extra = ""
        if ins.mnemonic in ("bl", "b") and ins.op_str.startswith("#"):
            try:
                tgt = int(ins.op_str[1:], 16)
                nm = syms.get(tgt)
                if nm:
                    extra = f"  ; -> {nm[:120]} @0x{tgt:x}"
                else:
                    idx = bisect.bisect_right(sorted_addrs, tgt) - 1
                    if idx >= 0 and tgt - sorted_addrs[idx] < 0x80:
                        extra = f"  ; ~ {syms[sorted_addrs[idx]][:100]}+0x{tgt - sorted_addrs[idx]:x}"
            except Exception:  # noqa: BLE001
                pass
        if only_calls and not extra and ins.mnemonic != "ret":
            continue
        lines.append(f"0x{ins.address:08x}: {ins.mnemonic:<8} {ins.op_str}{extra}")
        if ins.mnemonic == "ret" and count > 3:
            break
        if len(lines) >= max_insns:
            break
    return {"ok": True, "rva": int(rva), "rva_hex": hex(int(rva)), "label": label, "insns": count,
            "symbols_loaded": bool(syms), "lines": lines, "text": "\n".join(lines)}


def cmd_dump_search(cfg: Config, query: str, kind: str = "any", limit: int = 30,
                    dump_path: str | None = None) -> dict:
    if not query:
        return {"ok": False, "error": "empty query"}
    try:
        dump = Dump(dump_path or cfg.path("dump_json"))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"dump load failed: {exc}"}
    q = query.lower()
    types, methods, fields = [], [], []
    if kind in ("any", "type"):
        for t in dump.types:
            fn = dump.full_name(t)
            if q in fn.lower():
                types.append({"class": fn, "idx": dump.type_index(t), "methods": len(t.get("methods", [])), "fields": len(t.get("fields", []))})
                if len(types) >= limit:
                    break
    if kind in ("any", "method"):
        for t in dump.types:
            fn = dump.full_name(t)
            for m in t.get("methods", []):
                if q in (m.get("name") or "").lower():
                    methods.append({"class": fn, "name": m.get("name"), "rva": m.get("rva"),
                                    "rva_hex": hex(m["rva"]) if m.get("rva") else None,
                                    "ret": m.get("ret"), "params": m.get("params"), "static": bool(m.get("static"))})
                    if len(methods) >= limit:
                        break
            if len(methods) >= limit:
                break
    if kind in ("any", "field"):
        for t in dump.types:
            fn = dump.full_name(t)
            for f in t.get("fields", []):
                if f.get("name") and q in f["name"].lower():
                    fields.append({"class": fn, "field": f.get("name"), "type": (f.get("raw") or "").split(";")[0].rsplit(" ", 1)[0][:120],
                                   "offset": f.get("offset"), "raw": (f.get("raw") or "")[:160]})
                    if len(fields) >= limit:
                        break
            if len(fields) >= limit:
                break
    return {"ok": True, "query": query, "counts": {"types": len(types), "methods": len(methods), "fields": len(fields)},
            "types": types, "methods": methods, "fields": fields}


def cmd_xref(cfg: Config, rva: int | str, limit: int = 50) -> dict:
    if isinstance(rva, str):
        rva = int(rva, 16)
    elf = Elf(cfg.path("libil2cpp"))
    target = int(rva)
    hits = []
    scanned = 0
    for base, blob in elf.exec_segments():
        n = len(blob) // 4
        try:
            words = memoryview(blob[:n * 4]).cast("I")
        except Exception:  # noqa: BLE001
            continue
        for i in range(n):
            insn = words[i]
            op = insn & 0xFC000000
            if op == 0x14000000 or op == 0x94000000:  # B / BL
                imm = insn & 0x03FFFFFF
                if imm & 0x02000000:
                    imm -= 0x04000000
                addr = base + i * 4
                if addr + imm * 4 == target:
                    hits.append({"rva": addr, "rva_hex": hex(addr), "kind": "bl" if op == 0x94000000 else "b"})
                    if len(hits) >= limit:
                        scanned += i + 1
                        break
        scanned += n
        if len(hits) >= limit:
            break
    return {"ok": True, "target": target, "target_hex": hex(target), "count": len(hits), "hits": hits,
            "scanned_insns": scanned, "note": "B/BL direct branches only; ADRP/ADD or indirect references are not resolved."}


# --------------------------------------------------------------------------
# Server checks / live_ops validation
# --------------------------------------------------------------------------
def _iter_py_files(root: str, skip_dirs=("__pycache__", ".git", "analysis")):
    for rt, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(rt, f)


def cmd_server_check(cfg: Config, include_workspace: bool = True) -> dict:
    roots = [("repo_server", str(REPO_ROOT / "server"))]
    if include_workspace and os.path.isdir(cfg.path("server_source")):
        roots.append(("workspace_server", cfg.path("server_source")))
    syntax_errors = []
    py_count = 0
    for label, root in roots:
        for path in _iter_py_files(root):
            py_count += 1
            try:
                with open(path, encoding="utf-8-sig") as f:
                    src = f.read()
                compile(src, path, "exec")
            except Exception as exc:  # noqa: BLE001
                syntax_errors.append({"root": label, "file": os.path.relpath(path, root), "error": str(exc)})

    json_files = {}
    for label, root in roots:
        for rel in ("config/server.json", "config/live_ops.json", "data/schema.json",
                    "data/packet_codes.json", "data/client_contracts.json", "data/endpoints_missing.json"):
            p = os.path.join(root, rel)
            if os.path.exists(p):
                try:
                    with open(p, encoding="utf-8-sig") as f:
                        obj = json.load(f)
                    json_files.setdefault(rel, {})[label] = {"ok": True, "size": os.path.getsize(p),
                                                              "type": type(obj).__name__,
                                                              "keys": list(obj.keys())[:12] if isinstance(obj, dict) else len(obj)}
                except Exception as exc:  # noqa: BLE001
                    json_files.setdefault(rel, {})[label] = {"ok": False, "error": str(exc)}

    server_src = Path(cfg.path("server_source"))
    counts = {}
    for sub, pattern in (("routes", "*.py"), ("domain", "*.py"), ("projectors", "*.py")):
        d = server_src / sub
        counts[sub] = len(list(d.glob(pattern))) if d.is_dir() else 0
    for sub in ("data/profile", "data/templates"):
        d = server_src / sub
        counts[sub] = len([p for p in d.iterdir() if p.is_file()]) if d.is_dir() else 0
    missing_ep = None
    ep_path = server_src / "data" / "endpoints_missing.json"
    if ep_path.is_file():
        try:
            obj = json.loads(ep_path.read_text(encoding="utf-8-sig"))
            missing_ep = len(obj) if isinstance(obj, (list, dict)) else None
        except Exception:  # noqa: BLE001
            pass

    embed_version = None
    boot = REPO_ROOT / "pyembed" / "app" / "src" / "main" / "python" / "bd2boot.py"
    if boot.is_file():
        m = re.search(r'PYEMBED_VERSION\s*=\s*["\']([^"\']+)["\']', boot.read_text(encoding="utf-8", errors="replace"))
        if m:
            embed_version = m.group(1)

    prepare_version = None
    prep = REPO_ROOT / "pyembed" / "prepare_py.py"
    if prep.is_file():
        m = re.search(r'client_version["\']?\s*[=:]\s*["\']([^"\']+)["\']', prep.read_text(encoding="utf-8", errors="replace"))
        if m:
            prepare_version = m.group(1)
    if prepare_version is None:
        ws_prep = Path(cfg.path("prepare_py"))
        if ws_prep.is_file():
            m = re.search(r'client_version["\']?\s*[=:]\s*["\']([^"\']+)["\']', ws_prep.read_text(encoding="utf-8", errors="replace"))
            if m:
                prepare_version = m.group(1)

    prepare_version_source = "script"
    if prepare_version is None:
        # Current prepare_py.py sources client_version from workspace game_version.
        prepare_version = cfg.version()
        prepare_version_source = "workspace_config"
    warnings = []
    if prepare_version and prepare_version != cfg.version():
        warnings.append(f"prepare_py client_version {prepare_version} != configured game_version {cfg.version()}")
    return {
        "ok": not syntax_errors and all(v.get("ok", True) for rel in json_files.values() for v in rel.values()),
        "python_files_compiled": py_count,
        "syntax_errors": syntax_errors,
        "json_files": json_files,
        "counts": counts,
        "endpoints_missing_count": missing_ep,
        "pyembed_version": embed_version,
        "prepare_py_client_version": prepare_version,
        "prepare_py_version_source": prepare_version_source,
        "configured_version": cfg.version(),
        "warnings": warnings,
        "repo_server_vs_workspace": {
            "note": "workspace server_source is what gets packaged; repo server/ is the tracked copy. Sync repo -> workspace before builds.",
        },
    }


def _find_table(cfg: Config, name: str) -> str | None:
    candidates = [Path(cfg.path("stage_tables")) / name]
    export = Path(cfg.path("analysis_export"))
    candidates.append(export / "common" / name)
    for p in candidates:
        if p.is_file():
            return str(p)
    if export.is_dir():
        for p in export.rglob(name):
            return str(p)
    return None


def _load_jsonl(path: str, fields: set[str] | None = None) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if fields:
                rows.append({k: obj.get(k) for k in fields})
            else:
                rows.append(obj)
    return rows


def cmd_live_ops_validate(cfg: Config, path: str | None = None) -> dict:
    p = path or str(REPO_ROOT / "server" / "config" / "live_ops.json")
    if not os.path.exists(p):
        return {"ok": False, "error": f"live_ops not found: {p}"}
    try:
        lo = read_json(p)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"invalid JSON: {exc}"}
    errors, warnings = [], []
    if not isinstance(lo, dict):
        return {"ok": False, "error": "live_ops root must be an object"}
    for key in ("version", "gacha", "events", "passes", "notices", "overrides", "content_open"):
        if key not in lo:
            errors.append(f"missing top-level key: {key}")
    events = lo.get("events") or {}
    schedules = events.get("schedules") or []
    hubs = events.get("hubs") or []
    if not isinstance(schedules, list):
        errors.append("events.schedules must be a list")
        schedules = []
    if not isinstance(hubs, list):
        errors.append("events.hubs must be a list")
        hubs = []
    sched_by_id = {}
    for i, row in enumerate(schedules):
        if not isinstance(row, dict):
            errors.append(f"schedules[{i}] not an object")
            continue
        for key in ("Id", "EventType", "EventId", "StartDate", "EndDate", "IsActive"):
            if key not in row:
                errors.append(f"schedules[{i}] missing {key}")
        sid = row.get("Id")
        if sid in sched_by_id:
            errors.append(f"duplicate schedule Id {sid}")
        sched_by_id[sid] = row
        try:
            if row.get("StartDate", 0) > row.get("EndDate", 0):
                errors.append(f"schedule {sid}: StartDate > EndDate")
        except Exception:  # noqa: BLE001
            errors.append(f"schedule {sid}: non-numeric dates")

    hub_refs = []
    for i, hub in enumerate(hubs):
        if not isinstance(hub, dict):
            errors.append(f"hubs[{i}] not an object")
            continue
        for key in ("Uid", "HubId", "IsActive"):
            if key not in hub:
                warnings.append(f"hubs[{i}] missing {key}")
        for si in hub.get("SettingInfo") or []:
            for uid in si.get("EventUid") or []:
                hub_refs.append((hub.get("Uid"), si.get("Slot"), si.get("HubContentType"), uid))
                # EventUid references schedule Id for event-content slots; check only when id looks like a schedule
                if isinstance(uid, int) and uid not in sched_by_id and si.get("HubContentType") in (3, 4, 5, 6):
                    errors.append(f"hub {hub.get('Uid')} slot {si.get('Slot')} references missing schedule Id {uid}")
                elif isinstance(uid, int) and uid not in sched_by_id:
                    warnings.append(f"hub {hub.get('Uid')} slot {si.get('Slot')} EventUid {uid} is not a schedule Id (content id)")

    # cross-check EventTable and dummy ids
    cross = {}
    ev_table = _find_table(cfg, "EventTable.jsonl")
    dummy_ids = [1038, 1039]
    if ev_table:
        rows = _load_jsonl(ev_table, {"Id", "EventId", "BannerResouceName"})
        event_ids = {r.get("EventId") for r in rows} | {r.get("Id") for r in rows}
        missing = sorted({r.get("EventId") for r in schedules if r.get("EventId") not in event_ids})
        cross["event_table"] = ev_table
        cross["event_table_rows"] = len(rows)
        cross["schedule_event_ids_missing_in_event_table"] = missing[:30]
        cross["dummy_rows_in_event_table"] = sorted([r.get("EventId") for r in rows if r.get("EventId") in dummy_ids])
        if missing:
            warnings.append(f"{len(missing)} schedule EventId(s) not present in EventTable (may be valid for non-table event types)")
    else:
        warnings.append("EventTable.jsonl not found; skipped EventTable cross-check")
    cross["dummy_schedule_ids_active"] = sorted([sid for sid, r in sched_by_id.items() if r.get("EventId") in dummy_ids and r.get("IsActive")])
    cross["hub_schedule_refs"] = len(hub_refs)
    return {
        "ok": not errors,
        "path": p,
        "errors": errors,
        "warnings": warnings,
        "counts": {"schedules": len(schedules), "active_schedules": sum(1 for r in schedules if r.get("IsActive")),
                   "hubs": len(hubs), "gacha_schedules": len((lo.get("gacha") or {}).get("schedules") or [])},
        "cross_check": cross,
        "hint": "Keep schedule Ids 84/85 (EventIds 1038/1039) active for hub lookups; the client dummy filter hides them from EventUI.",
    }


# --------------------------------------------------------------------------
# Save DB operations (PC-side server state)
# --------------------------------------------------------------------------
def cmd_save_inspect(cfg: Config, db_path: str | None = None) -> dict:
    db = db_path or str(Path(cfg.path("server_state")) / "bd2.sqlite3")
    if not os.path.exists(db):
        return {"ok": False, "error": f"database not found: {db}",
                "note": "On-device save is at /data/user/0/<pkg>/files/bd2py/server/state/bd2.sqlite3 on the phone and is not readable via adb on non-debuggable builds."}
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        counts = {}
        for t in tables:
            try:
                counts[t] = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            except Exception:  # noqa: BLE001
                counts[t] = None
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        con.close()
    return {
        "ok": integrity == "ok",
        "path": db, "bytes": os.path.getsize(db), "sha256": sha256_file(db),
        "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(db))),
        "integrity": integrity, "table_count": len(tables), "tables": counts,
    }


def cmd_save_query(cfg: Config, table: str, limit: int = 20, db_path: str | None = None) -> dict:
    db = db_path or str(Path(cfg.path("server_state")) / "bd2.sqlite3")
    if not os.path.exists(db):
        return {"ok": False, "error": f"database not found: {db}"}
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        exists = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if not exists:
            return {"ok": False, "error": f"table not found: {table}"}
        cur = con.execute(f'SELECT * FROM "{table}" LIMIT ?', (limit,))
        rows = []
        for r in cur:
            row = {}
            for k in r.keys():
                v = r[k]
                if isinstance(v, bytes):
                    row[k] = f"<blob {len(v)} bytes>"
                elif isinstance(v, str) and len(v) > 500:
                    row[k] = v[:500] + f"...({len(v)} chars)"
                else:
                    row[k] = v
            rows.append(row)
        cols = [d[0] for d in cur.description] if cur.description else []
        return {"ok": True, "table": table, "columns": cols, "row_count": len(rows), "rows": rows}
    finally:
        con.close()


def cmd_save_backup(cfg: Config, db_path: str | None = None, out_path: str | None = None) -> dict:
    db = db_path or str(Path(cfg.path("server_state")) / "bd2.sqlite3")
    if not os.path.exists(db):
        return {"ok": False, "error": f"database not found: {db}"}
    if not out_path:
        backup_dir = Path(cfg.data.get("workspace_root", str(Path(db).parent.parent.parent.parent))) / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        out_path = str(backup_dir / f"bd2-save-{time.strftime('%Y%m%d-%H%M%S')}.sqlite3")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    dst = sqlite3.connect(out_path)
    try:
        with dst:
            src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
    finally:
        src.close()
        dst.close()
    return {"ok": True, "source": db, "backup": out_path, "bytes": os.path.getsize(out_path), "sha256": sha256_file(out_path)}


def cmd_save_restore(cfg: Config, backup_path: str, db_path: str | None = None) -> dict:
    db = db_path or str(Path(cfg.path("server_state")) / "bd2.sqlite3")
    if not os.path.exists(backup_path):
        return {"ok": False, "error": f"backup not found: {backup_path}"}
    safety_backup = None
    if os.path.exists(db):
        safety_backup = db + ".before-restore-" + time.strftime("%Y%m%d-%H%M%S")
        src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        dst = sqlite3.connect(safety_backup)
        try:
            with dst:
                src.backup(dst)
        finally:
            src.close()
            dst.close()
    src = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True)
    dst = sqlite3.connect(db)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    return {"ok": True, "restored_from": backup_path, "db": db, "safety_backup": safety_backup,
            "sha256": sha256_file(db)}


# --------------------------------------------------------------------------
# RPC / gateway probe via adb forward (diagnostic only)
# --------------------------------------------------------------------------
def cmd_rpc_probe(cfg: Config, path: str = "/", http_port: int | None = None, timeout: float = 5.0, probe_gateway: bool = True) -> dict:
    adb = Adb(cfg)
    port = int(http_port or cfg.setting("http_port", 15055))
    out: dict = {"ok": False, "http_port": port, "note": "Uses adb forward purely for diagnostics; runtime never needs it."}
    fwd = adb.run(["forward", "tcp:0", f"tcp:{port}"], timeout=15)
    local_port = (fwd.get("stdout") or "").strip().splitlines()[-1].strip() if fwd.get("ok") else ""
    if not local_port.isdigit():
        out["error"] = "adb forward failed"
        out["stderr"] = (fwd.get("stderr") or "").strip()[:500]
        return out
    try:
        url = f"http://127.0.0.1:{local_port}{path if path.startswith('/') else '/' + path}"
        req = urllib.request.Request(url, headers={"User-Agent": "bd2tool-probe"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read(20000)
                out["http"] = {"status": resp.status, "content_type": resp.headers.get("Content-Type"),
                               "bytes": len(body), "body_preview": body[:2000].decode("utf-8", errors="replace")}
                out["ok"] = True
        except urllib.error.HTTPError as exc:
            body = exc.read(4000)
            out["http"] = {"status": exc.code, "body_preview": body[:1500].decode("utf-8", errors="replace")}
            out["ok"] = True  # server answered
            out["note"] = "server reachable (non-2xx response)"
        except Exception as exc:  # noqa: BLE001
            out["error"] = f"HTTP request failed: {exc}"
        if probe_gateway:
            gport = int(cfg.setting("gateway_port", 9900))
            gfwd = adb.run(["forward", "tcp:0", f"tcp:{gport}"], timeout=15)
            glocal = (gfwd.get("stdout") or "").strip().splitlines()[-1].strip() if gfwd.get("ok") else ""
            if glocal.isdigit():
                try:
                    with socket.create_connection(("127.0.0.1", int(glocal)), timeout=timeout):
                        out["gateway"] = {"port": gport, "reachable": True}
                except Exception as exc:  # noqa: BLE001
                    out["gateway"] = {"port": gport, "reachable": False, "error": str(exc)}
                finally:
                    adb.run(["forward", "--remove", f"tcp:{glocal}"], timeout=10)
            else:
                out["gateway"] = {"port": gport, "reachable": False, "error": "adb forward failed"}
    finally:
        adb.run(["forward", "--remove", f"tcp:{local_port}"], timeout=10)
    return out


# --------------------------------------------------------------------------
# UI helpers
# --------------------------------------------------------------------------
def cmd_launch(cfg: Config, wait: int = 20) -> dict:
    adb = Adb(cfg)
    pkg = cfg.package()
    existing = adb.pidof(pkg)
    if existing:
        return {"ok": True, "already_running": True, "pid": existing}
    res = adb.shell("monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1", timeout=20)
    pid = ""
    deadline = time.time() + wait
    while time.time() < deadline:
        pid = adb.pidof(pkg)
        if pid:
            break
        time.sleep(1)
    return {"ok": bool(pid), "launched": bool(res.get("ok")), "pid": pid,
            "stdout": (res.get("stdout") or "")[-400:], "stderr": (res.get("stderr") or "")[-400:]}


def cmd_ui_size(cfg: Config) -> dict:
    adb = Adb(cfg)
    size = adb.wm_size()
    density = adb.shell_text("wm", "density", timeout=15)
    out = {"ok": bool(size), "width": size[0] if size else None, "height": size[1] if size else None, "density": density}
    if not size:
        out["error"] = "no online adb device or wm size unavailable"
    return out


def cmd_ui_shot(cfg: Config, out_path: str | None = None) -> dict:
    adb = Adb(cfg)
    if not out_path:
        d = Path(cfg.data.get("workspace_root", ".")) / "local-android" / "shots"
        d.mkdir(parents=True, exist_ok=True)
        out_path = str(d / f"shot-{time.strftime('%Y%m%d-%H%M%S')}.png")
    res = adb.screencap(out_path)
    if not res.get("ok"):
        return res
    data = Path(out_path).read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        res.update({"width": w, "height": h})
    return res


def cmd_ui_tap(cfg: Config, x: int, y: int, shot_width: int | None = None) -> dict:
    adb = Adb(cfg)
    tx, ty = int(x), int(y)
    if shot_width:
        size = adb.wm_size()
        if not size:
            return {"ok": False, "error": "cannot determine device size for scaling"}
        scale = size[0] / float(shot_width)
        tx, ty = int(round(tx * scale)), int(round(ty * scale))
    res = adb.tap(tx, ty)
    return {"ok": bool(res.get("ok")), "x": tx, "y": ty, "raw_x": int(x), "raw_y": int(y), "shot_width": shot_width,
            "stderr": (res.get("stderr") or "")[-300:]}


def cmd_ui_swipe(cfg: Config, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> dict:
    adb = Adb(cfg)
    res = adb.swipe(x1, y1, x2, y2, ms)
    return {"ok": bool(res.get("ok")), "stderr": (res.get("stderr") or "")[-300:]}


def cmd_ui_key(cfg: Config, key: str) -> dict:
    adb = Adb(cfg)
    res = adb.keyevent(key)
    return {"ok": bool(res.get("ok")), "key": key, "stderr": (res.get("stderr") or "")[-300:]}


# --------------------------------------------------------------------------
# Smoke test
# --------------------------------------------------------------------------
def cmd_smoke(cfg: Config, launch: bool = True, wait: int = 45, monitor_seconds: int = 0) -> dict:
    adb = Adb(cfg)
    pkg = cfg.package()
    steps: list[dict] = []
    issues: list[dict] = []

    doc = cmd_doctor(cfg, log_lines=800)
    steps.append({"name": "doctor", "ok": doc.get("status") != "fail", "status": doc.get("status")})
    for i in doc.get("issues", []):
        if i.get("severity") in ("fail", "warn") and i.get("code") not in ("not_running", "http_port_closed", "gateway_port_closed"):
            issues.append(i)

    info = adb.package_info(pkg)
    version_ok = info.get("installed") and info.get("version_code") == cfg.version_code()
    steps.append({"name": "package_version", "ok": bool(version_ok), "installed": info.get("installed"),
                  "version_name": info.get("version_name"), "version_code": info.get("version_code")})
    if info.get("installed") and not version_ok:
        issues.append({"severity": "warn", "code": "version_mismatch",
                       "message": f"installed {info.get('version_name')} ({info.get('version_code')}) != {cfg.version()} ({cfg.version_code()})"})

    pid = adb.pidof(pkg)
    launched = False
    if not pid and launch:
        lr = cmd_launch(cfg, wait=wait)
        launched = bool(lr.get("launched"))
        pid = lr.get("pid", "")
        steps.append({"name": "launch", "ok": bool(pid), "pid": pid, "waited": True})
    else:
        steps.append({"name": "process_running", "ok": bool(pid), "pid": pid})
    if not pid:
        issues.append({"severity": "fail", "code": "not_running", "message": "app failed to start or is not running",
                       "hint": "Run `bd2 logs --cat crash,python_error,activation_failed`."})

    # wait for embedded server to bind
    http_port = int(cfg.setting("http_port", 15055))
    gw_port = int(cfg.setting("gateway_port", 9900))
    ports = {http_port: False, gw_port: False}
    deadline = time.time() + (min(wait, 60) if pid else 0)
    while pid and time.time() < deadline:
        tcp = adb.shell("cat", "/proc/net/tcp", "/proc/net/tcp6", timeout=15)
        listening = set()
        if tcp.get("ok"):
            for line in (tcp.get("stdout") or "").splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[3] == "0A" and ":" in parts[1]:
                    try:
                        listening.add(int(parts[1].rsplit(":", 1)[1], 16))
                    except ValueError:
                        pass
        ports = {http_port: http_port in listening, gw_port: gw_port in listening}
        if all(ports.values()):
            break
        time.sleep(2)
    ports_ok = all(ports.values())
    steps.append({"name": "server_ports", "ok": ports_ok, "listening": {str(k): v for k, v in ports.items()}})
    if pid and not ports_ok:
        issues.append({"severity": "fail", "code": "server_ports_closed", "message": "embedded server ports not listening",
                       "hint": "Run `bd2 logs --cat python_error`."})

    # log assertions (recent app lines)
    lc = adb.logcat(lines=800)
    pids = set(pid.split()) if pid else set()
    app_lines = [ln for ln in lc.get("lines", []) if _line_belongs(ln, pids, pkg)]
    recent = app_lines[-200:]
    _, recent_counts = _summarize_matches(recent)
    critical = {c: recent_counts[c] for c in ("crash", "anr", "activation_failed", "python_error", "native_error",
                                              "event_filter_mismatch", "local_purchase_error", "archive_error") if recent_counts.get(c)}
    steps.append({"name": "log_assertions", "ok": not critical, "critical_counts": critical})
    if critical:
        issues.append({"severity": "fail", "code": "log_assertions", "message": "critical log patterns present",
                       "hint": "Run `bd2 logs --cat " + ",".join(critical.keys()) + "`."})

    soft = {c: recent_counts[c] for c in ("stale_ui", "dummy_event_hidden", "server_started") if recent_counts.get(c)}
    steps.append({"name": "soft_signals", "ok": True, "counts": soft})

    monitor_result = None
    if monitor_seconds and monitor_seconds > 0:
        from .cmds_ops import cmd_monitor
        monitor_result = cmd_monitor(cfg, minutes=max(1, int(round(monitor_seconds / 60.0))))

    fails = [i for i in issues if i["severity"] == "fail"]
    ok = not fails
    return {
        "ok": ok,
        "status": "pass" if ok else "fail",
        "launched_by_smoke": launched,
        "pid": pid,
        "steps": steps,
        "issues": issues,
        "log_counts_recent": recent_counts,
        "monitor": monitor_result,
        "note": "Automated smoke covers boot/server/log assertions. Interactive UI flows (summon exchange, shop purchase, event hub, mailbox) are listed in docs/PLAYBOOKS.md.",
    }
