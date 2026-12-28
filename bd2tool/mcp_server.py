"""Minimal dependency-free MCP stdio server exposing bd2tool commands as tools.

Transport: newline-delimited JSON-RPC 2.0 over stdin/stdout (MCP stdio transport).
Run:  py -u -X utf8 bd2tool/mcp_server.py
"""
from __future__ import annotations

import json
import sys
import traceback

from . import __version__
from .config import load_config
from .util import dumps, ensure_utf8_stdio


def _schema(props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props or {}, "required": required or []}


def _s(desc: str, typ: str = "string") -> dict:
    return {"type": typ, "description": desc}


def _b(desc: str) -> dict:
    return {"type": "boolean", "description": desc}


def _i(desc: str) -> dict:
    return {"type": "integer", "description": desc}


def build_tools() -> list[dict]:
    T = []

    def add(name: str, description: str, props: dict | None = None, required: list[str] | None = None):
        T.append({"name": name, "description": description, "inputSchema": _schema(props, required)})

    add("bd2_guide", "Return the agent guide (AGENTS.md): commands, playbooks, workflow rules.")
    add("bd2_env", "Check workspace paths, tool availability, signing config presence, adb devices.")
    add("bd2_doctor", "Device + installed package + process + loopback ports + recent logcat health check.",
        {"lines": _i("logcat lines to scan (default 800)")})
    add("bd2_logs", "Filtered logcat triage (+ optional dropbox). Returns category counts and matching lines.",
        {"lines": _i("logcat lines (default 400)"), "grep": _s("regex filter"), "categories": _s("comma-separated categories e.g. crash,python_error"),
         "all": _b("include non-app lines"), "dropbox": _b("include dropbox crashes")})
    add("bd2_docs_list", "List project docs/playbooks.")
    add("bd2_docs_search", "Search project docs and playbooks for terms.",
        {"query": _s("search terms"), "limit": _i("max hits (default 40)"), "files_only": _b("return files only")}, ["query"])
    add("bd2_hooks_list", "List profile methods, native guards, version-pinned script hooks, field hooks, features.")
    add("bd2_hooks_show", "Show a hook by profile key / guard label / script hook id / field hook id.",
        {"key": _s("hook id/key")}, ["key"])
    add("bd2_hooks_verify", "Verify all profile methods/guards/registry hooks against the current dump+libil2cpp (read-only preflight).")
    add("bd2_preflight", "Check whether profile/guards/script hooks/field hooks match a target dump+ELF. Per-hook status OK/REMAP/CHANGED/UNKNOWN.",
        {"profile": _s("profile path"), "dump": _s("dump.json path"), "elf": _s("libil2cpp.so path"), "old_dump": _s("old dump.json path")})
    add("bd2_profile_verify", "Offline validate profile methods/native guards/aux structures against dump+libil2cpp.",
        {"profile": _s("profile path"), "dump": _s("dump.json path"), "elf": _s("libil2cpp.so path")})
    add("bd2_profile_remap", "Deterministic signature-driven profile remapper (old profile+old dump -> new dump+ELF). Fails closed on unresolved; writes only if clean.",
        {"out": _s("output profile JSON path"), "profile": _s("old profile JSON"), "dump": _s("new dump.json"), "elf": _s("new libil2cpp.so"),
         "old_dump": _s("old dump.json"), "old_elf": _s("old libil2cpp.so"), "version": _s("new version string e.g. 2.41.13"),
         "version_code": _i("new version code"), "metadata": _s("new global-metadata.dat"), "allow_partial": _b("write even with unresolved"),
         "dry_run": _b("analyze only (default true)")}, ["out"])
    add("bd2_tables_status", "Table staging/export status (counts, sizes, common sync).")
    add("bd2_tables_diff", "Diff two table export roots by jsonl content.",
        {"old": _s("old export root"), "new": _s("new export root"), "max_items": _i("max items per category"), "count_rows": _b("count rows for changed tables")}, ["old", "new"])
    add("bd2_tables_stage", "Refresh embedded-server/stage from server source + power tables (apply=false dry-run).",
        {"apply": _b("actually run prepare_data.py")})
    add("bd2_base_check", "Check base-built APK against official base (dex/entry/manifest).", {"apk": _s("base-built apk path")})
    add("bd2_base_rebuild", "Decode official base, patch manifest, rebuild base-built APK (apply=false dry-run).", {"apply": _b("actually run apktool steps")})
    add("bd2_apk_verify", "Verify final APK manifest hashes, libs, metadata, script config/guards.", {"apk": _s("apk path")})
    add("bd2_build", "Run full build pipeline (make_patch, pyembed gradle, merge, zipalign, sign) using workspace config (BD2_BUILD_CONFIG). dry_run defaults to true.",
        {"base_url": _s("server base url"), "out": _s("output apk path"), "skip_py_build": _b("skip prepare_py + gradle"), "install": _b("adb install -r after build"),
         "dry_run": _b("default true; set false to actually build")})
    add("bd2_install", "Install an APK via adb install -r (optionally launch).",
        {"apk": _s("apk path"), "launch": _b("launch after install")})
    add("bd2_release", "Verify APK, checksum, and (with publish=true) create/update GitHub release via verified direct upload (skips matching asset). publish defaults to false.",
        {"tag": _s("release tag e.g. v2.41.13"), "apk": _s("apk path"), "notes": _s("release notes markdown path"), "title": _s("release title"),
         "repo": _s("owner/name"), "publish": _b("default false; set true to upload")})
    add("bd2_dis", "Disassemble ARM64 at an RVA or by method name (profile key, dump method, class filter).",
        {"rva": _s("RVA as hex string"), "method": _s("profile method key or dump method name"), "class": _s("class substring filter for method lookup"),
         "size": _i("bytes to disassemble (default 1600)"), "calls": _b("only calls/ret"), "max_insns": _i("max lines"), "no_symbols": _b("skip script.json symbols")})
    add("bd2_dump_search", "Search dump.json types/methods/fields.",
        {"query": _s("substring"), "kind": _s("any|type|method|field"), "limit": _i("max per kind")}, ["query"])
    add("bd2_xref", "Find direct ARM64 B/BL calls to an RVA.", {"rva": _s("target RVA hex"), "limit": _i("max hits")}, ["rva"])
    add("bd2_server_check", "Offline embedded server checks: py_compile, JSON configs, counts, version markers.")
    add("bd2_live_ops_validate", "Validate live_ops.json structure + hub schedule refs + EventTable cross-check.", {"path": _s("live_ops.json path")})
    add("bd2_save_inspect", "Inspect PC-side server-state SQLite DB (tables, row counts, integrity, hash).", {"db": _s("db path")})
    add("bd2_save_query", "Query rows from a table in the server-state DB.",
        {"table": _s("table name"), "limit": _i("max rows"), "db": _s("db path")}, ["table"])
    add("bd2_save_backup", "Backup server-state SQLite DB via sqlite backup API.", {"db": _s("db path"), "out": _s("backup path")})
    add("bd2_save_restore", "Restore server-state SQLite DB from backup (creates safety backup).",
        {"backup": _s("backup path"), "db": _s("db path")}, ["backup"])
    add("bd2_rpc_probe", "Probe app loopback HTTP/gateway via adb forward (diagnostic only).",
        {"path": _s("HTTP path e.g. /"), "port": _i("http port"), "timeout": {"type": "number", "description": "seconds"}})
    add("bd2_monitor", "Run native Python crash monitor (logcat+dropbox+PID, honors workspace config/serial) for N minutes and summarize hard events.", {"minutes": _i("duration minutes (default 9)")})
    add("bd2_smoke", "Automated smoke test: package/version, launch, loopback ports, log assertions.",
        {"launch": _b("launch app if not running (default true)"), "wait": _i("startup wait seconds"), "monitor_seconds": _i("optional monitor run")})
    add("bd2_ui_size", "Device screen size/density.")
    add("bd2_ui_shot", "Capture screenshot PNG to a path.", {"out": _s("output png path")})
    add("bd2_ui_tap", "Tap at coordinates (device physical pixels, or screenshot coords with shot_width).",
        {"x": _i("x"), "y": _i("y"), "shot_width": _i("scale x/y from a screenshot of this width")}, ["x", "y"])
    add("bd2_ui_swipe", "Swipe between two device coordinates.",
        {"x1": _i("start x"), "y1": _i("start y"), "x2": _i("end x"), "y2": _i("end y"), "ms": _i("duration ms")}, ["x1", "y1", "x2", "y2"])
    add("bd2_ui_key", "Send Android keyevent.", {"key": _s("key name or code")}, ["key"])
    add("bd2_launch", "Launch the game via monkey and wait for pid.", {"wait": _i("seconds to wait")})
    return T


def call_tool(name: str, args: dict, cfg) -> dict:
    from . import cmds_core as core
    from . import cmds_dev as dev
    from . import cmds_ops as ops
    from . import cmds_update as upd
    from . import hooks as hk

    a = args or {}
    if name == "bd2_guide":
        return core.cmd_guide()
    if name == "bd2_env":
        return core.cmd_env(cfg)
    if name == "bd2_doctor":
        return core.cmd_doctor(cfg, log_lines=int(a.get("lines", 800)))
    if name == "bd2_logs":
        cats = a.get("categories")
        if isinstance(cats, str):
            cats = [c.strip() for c in cats.split(",") if c.strip()]
        return core.cmd_logs(cfg, lines=int(a.get("lines", 400)), grep=a.get("grep"), categories=cats,
                             app_only=not a.get("all", False), dropbox=bool(a.get("dropbox", False)))
    if name == "bd2_docs_list":
        return core.cmd_docs_list()
    if name == "bd2_docs_search":
        return core.cmd_docs_search(a["query"], limit=int(a.get("limit", 40)), files_only=bool(a.get("files_only", False)))
    if name == "bd2_hooks_list":
        return hk.hooks_list(cfg, profile_path=a.get("profile"))
    if name == "bd2_hooks_show":
        return hk.hooks_show(cfg, a["key"])
    if name == "bd2_hooks_verify":
        return upd.cmd_preflight(cfg)
    if name == "bd2_preflight":
        return upd.cmd_preflight(cfg, profile_path=a.get("profile"), dump_path=a.get("dump"), elf_path=a.get("elf"), old_dump_path=a.get("old_dump"))
    if name == "bd2_profile_verify":
        return upd.cmd_profile_verify(cfg, profile_path=a.get("profile"), dump_path=a.get("dump"), elf_path=a.get("elf"))
    if name == "bd2_profile_remap":
        return upd.cmd_profile_remap(cfg, out_path=a["out"], profile_path=a.get("profile"), dump_path=a.get("dump"), elf_path=a.get("elf"),
                                     old_dump_path=a.get("old_dump"), old_elf_path=a.get("old_elf"), version=a.get("version"),
                                     version_code=a.get("version_code"), metadata_path=a.get("metadata"), allow_partial=bool(a.get("allow_partial", False)),
                                     dry_run=bool(a.get("dry_run", True)))
    if name == "bd2_tables_status":
        return ops.cmd_tables_status(cfg)
    if name == "bd2_tables_diff":
        return ops.cmd_tables_diff(cfg, a["old"], a["new"], max_items=int(a.get("max_items", 100)), count_rows=bool(a.get("count_rows", False)))
    if name == "bd2_tables_stage":
        return ops.cmd_tables_stage(cfg, apply=bool(a.get("apply", False)))
    if name == "bd2_base_check":
        return ops.cmd_base_check(cfg, base_built_path=a.get("apk"))
    if name == "bd2_base_rebuild":
        return ops.cmd_base_rebuild(cfg, apply=bool(a.get("apply", False)))
    if name == "bd2_apk_verify":
        return ops.verify_apk(cfg, a.get("apk"))
    if name == "bd2_build":
        return ops.cmd_build(cfg, base_url=a.get("base_url"), out_apk=a.get("out"), skip_py_build=bool(a.get("skip_py_build", False)),
                             install=bool(a.get("install", False)), dry_run=bool(a.get("dry_run", True)))
    if name == "bd2_install":
        return ops.cmd_install(cfg, apk_path=a.get("apk"), launch=bool(a.get("launch", False)))
    if name == "bd2_release":
        return ops.cmd_release(cfg, tag=a.get("tag"), apk_path=a.get("apk"), notes_path=a.get("notes"), title=a.get("title"),
                               publish=bool(a.get("publish", False)), repo=a.get("repo"))
    if name == "bd2_dis":
        return dev.cmd_dis(cfg, rva=a.get("rva"), method=a.get("method"), class_filter=a.get("class"), size=int(a.get("size", 1600)),
                           only_calls=bool(a.get("calls", False)), max_insns=int(a.get("max_insns", 400)), no_symbols=bool(a.get("no_symbols", False)))
    if name == "bd2_dump_search":
        return dev.cmd_dump_search(cfg, a["query"], kind=a.get("kind", "any"), limit=int(a.get("limit", 30)))
    if name == "bd2_xref":
        return dev.cmd_xref(cfg, a["rva"], limit=int(a.get("limit", 50)))
    if name == "bd2_server_check":
        return dev.cmd_server_check(cfg)
    if name == "bd2_live_ops_validate":
        return dev.cmd_live_ops_validate(cfg, path=a.get("path"))
    if name == "bd2_save_inspect":
        return dev.cmd_save_inspect(cfg, db_path=a.get("db"))
    if name == "bd2_save_query":
        return dev.cmd_save_query(cfg, a["table"], limit=int(a.get("limit", 20)), db_path=a.get("db"))
    if name == "bd2_save_backup":
        return dev.cmd_save_backup(cfg, db_path=a.get("db"), out_path=a.get("out"))
    if name == "bd2_save_restore":
        return dev.cmd_save_restore(cfg, a["backup"], db_path=a.get("db"))
    if name == "bd2_rpc_probe":
        return dev.cmd_rpc_probe(cfg, path=a.get("path", "/"), http_port=a.get("port"), timeout=float(a.get("timeout", 5.0)))
    if name == "bd2_monitor":
        return ops.cmd_monitor(cfg, minutes=int(a.get("minutes", 9)))
    if name == "bd2_smoke":
        return dev.cmd_smoke(cfg, launch=bool(a.get("launch", True)), wait=int(a.get("wait", 45)), monitor_seconds=int(a.get("monitor_seconds", 0)))
    if name == "bd2_ui_size":
        return dev.cmd_ui_size(cfg)
    if name == "bd2_ui_shot":
        return dev.cmd_ui_shot(cfg, out_path=a.get("out"))
    if name == "bd2_ui_tap":
        return dev.cmd_ui_tap(cfg, int(a["x"]), int(a["y"]), shot_width=a.get("shot_width"))
    if name == "bd2_ui_swipe":
        return dev.cmd_ui_swipe(cfg, int(a["x1"]), int(a["y1"]), int(a["x2"]), int(a["y2"]), ms=int(a.get("ms", 300)))
    if name == "bd2_ui_key":
        return dev.cmd_ui_key(cfg, str(a["key"]))
    if name == "bd2_launch":
        return dev.cmd_launch(cfg, wait=int(a.get("wait", 20)))
    raise KeyError(f"unknown tool: {name}")


class McpServer:
    def __init__(self) -> None:
        self.tools = build_tools()
        self.tool_names = {t["name"] for t in self.tools}
        self.cfg = load_config()

    def handle(self, msg: dict) -> dict | None:
        method = msg.get("method")
        mid = msg.get("id")
        is_notification = "id" not in msg
        if method == "initialize":
            proto = (msg.get("params") or {}).get("protocolVersion") or "2025-06-18"
            return {
                "jsonrpc": "2.0", "id": mid,
                "result": {
                    "protocolVersion": proto,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "bd2tool", "version": __version__},
                    "instructions": "OneForAll BD2 tooling. Call bd2_guide first for workflow and playbooks. All results are JSON text.",
                },
            }
        if is_notification:
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": mid, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": mid, "result": {"tools": self.tools}}
        if method == "tools/call":
            params = msg.get("params") or {}
            name = params.get("name")
            args = params.get("arguments") or {}
            if name not in self.tool_names:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool: {name}"}}
            try:
                self.cfg = load_config(refresh=True)
                result = call_tool(name, args, self.cfg)
                is_error = not bool(result.get("ok", True))
                if args.get("_strict") and result.get("ready") is False:
                    is_error = True
                return {
                    "jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": dumps(result)}], "isError": is_error},
                }
            except Exception as exc:  # noqa: BLE001
                payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()}
                return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": dumps(payload)}], "isError": True}}
        if method in ("resources/list",):
            return {"jsonrpc": "2.0", "id": mid, "result": {"resources": []}}
        if method in ("prompts/list",):
            return {"jsonrpc": "2.0", "id": mid, "result": {"prompts": []}}
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}

    def serve(self) -> None:
        ensure_utf8_stdio()
        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception as exc:  # noqa: BLE001
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"parse error: {exc}"}}
            else:
                try:
                    resp = self.handle(msg)
                except Exception as exc:  # noqa: BLE001
                    resp = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(exc)}}
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=True) + "\n")
                sys.stdout.flush()


def main() -> None:
    McpServer().serve()


if __name__ == "__main__":
    main()
