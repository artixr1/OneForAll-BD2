"""bd2 unified CLI. Every command prints a single JSON object and exits 0/1 by `ok`."""
from __future__ import annotations

import argparse
import sys
import traceback

from .config import load_config
from .util import dumps, ensure_utf8_stdio


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="JSON output (always on; kept for compatibility)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bd2", description="OneForAll BD2 unified agent tooling (JSON output).")
    sub = parser.add_subparsers(dest="group", required=True)

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_text)
        _add_common(sp)
        return sp

    add("env", "Workspace/tool/device environment check")

    p = add("doctor", "Device + app + server + log health check")
    p.add_argument("--lines", type=int, default=800)

    p = add("logs", "Filtered logcat (+ optional dropbox) triage")
    p.add_argument("--lines", type=int, default=400)
    p.add_argument("--grep")
    p.add_argument("--cat", help="comma-separated categories, e.g. crash,python_error")
    p.add_argument("--all", action="store_true", help="do not filter to app-related lines")
    p.add_argument("--dropbox", action="store_true")

    p = add("guide", "Print agent guide (AGENTS.md)")

    g = add("docs", "Search project docs and playbooks")
    gs = g.add_subparsers(dest="sub", required=True)
    gs.add_parser("list")
    p = gs.add_parser("search")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--files-only", action="store_true")

    g = add("hooks", "Hook registry queries")
    gs = g.add_subparsers(dest="sub", required=True)
    p = gs.add_parser("list")
    p.add_argument("--profile")
    p = gs.add_parser("show")
    p.add_argument("key")
    gs.add_parser("verify")

    p = add("preflight", "Check whether profile/guards/hooks match a target dump/ELF")
    p.add_argument("--profile")
    p.add_argument("--dump")
    p.add_argument("--elf")
    p.add_argument("--old-dump")
    p.add_argument("--strict", action="store_true", help="exit 1 unless ready (all OK)")

    g = add("profile", "Profile verify / deterministic remap")
    gs = g.add_subparsers(dest="sub", required=True)
    p = gs.add_parser("verify")
    p.add_argument("--profile")
    p.add_argument("--dump")
    p.add_argument("--elf")
    p = gs.add_parser("remap")
    p.add_argument("--out", required=True)
    p.add_argument("--profile")
    p.add_argument("--dump")
    p.add_argument("--elf")
    p.add_argument("--old-dump")
    p.add_argument("--old-elf")
    p.add_argument("--version")
    p.add_argument("--version-code", type=int)
    p.add_argument("--metadata")
    p.add_argument("--allow-partial", action="store_true")
    p.add_argument("--dry-run", action="store_true")

    g = add("tables", "Game table staging/diff")
    gs = g.add_subparsers(dest="sub", required=True)
    gs.add_parser("status")
    p = gs.add_parser("diff")
    p.add_argument("--old", required=True)
    p.add_argument("--new", required=True)
    p.add_argument("--max-items", type=int, default=100)
    p.add_argument("--count-rows", action="store_true")
    p = gs.add_parser("stage")
    p.add_argument("--apply", action="store_true")

    g = add("base", "Base APK check/rebuild")
    gs = g.add_subparsers(dest="sub", required=True)
    p = gs.add_parser("check")
    p.add_argument("--apk")
    p = gs.add_parser("rebuild")
    p.add_argument("--apply", action="store_true")

    g = add("apk", "Final APK verification")
    gs = g.add_subparsers(dest="sub", required=True)
    p = gs.add_parser("verify")
    p.add_argument("--apk")

    p = add("build", "Run full patch + pyembed + merge + sign pipeline")
    p.add_argument("--base-url")
    p.add_argument("--out")
    p.add_argument("--skip-py-build", action="store_true")
    p.add_argument("--install", action="store_true")
    p.add_argument("--dry-run", action="store_true")

    p = add("install", "Install APK via adb install -r")
    p.add_argument("--apk")
    p.add_argument("--launch", action="store_true")

    p = add("release", "Verify + package + (optionally) publish GitHub release")
    p.add_argument("--tag")
    p.add_argument("--apk")
    p.add_argument("--notes")
    p.add_argument("--title")
    p.add_argument("--repo")
    p.add_argument("--publish", action="store_true", help="copy APK to releases/ and create/update GitHub release with verified direct upload")

    p = add("dis", "Disassemble a method/RVA with ARM64 capstone + symbol resolution")
    p.add_argument("--rva")
    p.add_argument("--method")
    p.add_argument("--class", dest="class_filter")
    p.add_argument("--size", type=int, default=1600)
    p.add_argument("--calls", action="store_true")
    p.add_argument("--max-insns", type=int, default=400)
    p.add_argument("--no-symbols", action="store_true")

    p = add("dump", "Search Il2CppDumper dump.json")
    gs = p.add_subparsers(dest="sub", required=True)
    q = gs.add_parser("search")
    q.add_argument("query")
    q.add_argument("--kind", choices=["any", "type", "method", "field"], default="any")
    q.add_argument("--limit", type=int, default=30)
    q.add_argument("--dump")

    p = add("xref", "Find direct B/BL references to an RVA")
    p.add_argument("rva")
    p.add_argument("--limit", type=int, default=50)

    g = add("server", "Embedded server offline checks")
    gs = g.add_subparsers(dest="sub", required=True)
    p = gs.add_parser("check")
    p.add_argument("--no-workspace", action="store_true")

    g = add("live-ops", "live_ops.json validation")
    gs = g.add_subparsers(dest="sub", required=True)
    p = gs.add_parser("validate")
    p.add_argument("--path")

    g = add("save", "Server-state SQLite inspect/backup/restore")
    gs = g.add_subparsers(dest="sub", required=True)
    p = gs.add_parser("inspect")
    p.add_argument("--db")
    p = gs.add_parser("query")
    p.add_argument("table")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--db")
    p = gs.add_parser("backup")
    p.add_argument("--db")
    p.add_argument("--out")
    p = gs.add_parser("restore")
    p.add_argument("backup")
    p.add_argument("--db")

    g = add("rpc", "Loopback server probe via adb forward (diagnostic)")
    gs = g.add_subparsers(dest="sub", required=True)
    p = gs.add_parser("probe")
    p.add_argument("--path", default="/")
    p.add_argument("--port", type=int)
    p.add_argument("--timeout", type=float, default=5.0)

    p = add("monitor", "Run crash monitor (logcat + dropbox)")
    p.add_argument("--minutes", type=int, default=9)

    p = add("smoke", "Automated smoke test (launch, ports, logs)")
    p.add_argument("--no-launch", action="store_true")
    p.add_argument("--wait", type=int, default=45)
    p.add_argument("--monitor-seconds", type=int, default=0)

    g = add("ui", "Device UI helpers (screenshot/tap/swipe/key/launch)")
    gs = g.add_subparsers(dest="sub", required=True)
    gs.add_parser("size")
    p = gs.add_parser("shot")
    p.add_argument("--out")
    p = gs.add_parser("tap")
    p.add_argument("x", type=int)
    p.add_argument("y", type=int)
    p.add_argument("--shot-width", type=int, help="interpret x/y in a screenshot of this width and scale to device")
    p = gs.add_parser("swipe")
    p.add_argument("x1", type=int)
    p.add_argument("y1", type=int)
    p.add_argument("x2", type=int)
    p.add_argument("y2", type=int)
    p.add_argument("--ms", type=int, default=300)
    p = gs.add_parser("key")
    p.add_argument("key")
    p = gs.add_parser("launch")
    p.add_argument("--wait", type=int, default=20)

    return parser


def dispatch(cfg, args) -> dict:
    from . import cmds_core as core
    from . import cmds_dev as dev
    from . import cmds_ops as ops
    from . import cmds_update as upd
    from . import hooks as hk

    g = args.group
    if g == "env":
        return core.cmd_env(cfg)
    if g == "doctor":
        return core.cmd_doctor(cfg, log_lines=args.lines)
    if g == "logs":
        cats = [c.strip() for c in args.cat.split(",") if c.strip()] if args.cat else None
        return core.cmd_logs(cfg, lines=args.lines, grep=args.grep, categories=cats,
                             app_only=not args.all, dropbox=args.dropbox)
    if g == "guide":
        return core.cmd_guide()
    if g == "docs":
        if args.sub == "list":
            return core.cmd_docs_list()
        return core.cmd_docs_search(args.query, limit=args.limit, files_only=args.files_only)
    if g == "hooks":
        if args.sub == "list":
            return hk.hooks_list(cfg, profile_path=args.profile)
        if args.sub == "show":
            return hk.hooks_show(cfg, args.key)
        return upd.cmd_preflight(cfg)
    if g == "preflight":
        return upd.cmd_preflight(cfg, profile_path=args.profile, dump_path=args.dump, elf_path=args.elf,
                                 old_dump_path=args.old_dump)
    if g == "profile":
        if args.sub == "verify":
            return upd.cmd_profile_verify(cfg, profile_path=args.profile, dump_path=args.dump, elf_path=args.elf)
        return upd.cmd_profile_remap(cfg, out_path=args.out, profile_path=args.profile, dump_path=args.dump,
                                     elf_path=args.elf, old_dump_path=args.old_dump, old_elf_path=args.old_elf,
                                     version=args.version, version_code=args.version_code,
                                     metadata_path=args.metadata, allow_partial=args.allow_partial, dry_run=args.dry_run)
    if g == "tables":
        if args.sub == "status":
            return ops.cmd_tables_status(cfg)
        if args.sub == "diff":
            return ops.cmd_tables_diff(cfg, args.old, args.new, max_items=args.max_items, count_rows=args.count_rows)
        return ops.cmd_tables_stage(cfg, apply=args.apply)
    if g == "base":
        if args.sub == "check":
            return ops.cmd_base_check(cfg, base_built_path=args.apk)
        return ops.cmd_base_rebuild(cfg, apply=args.apply)
    if g == "apk":
        return ops.verify_apk(cfg, args.apk)
    if g == "build":
        return ops.cmd_build(cfg, base_url=args.base_url, out_apk=args.out, skip_py_build=args.skip_py_build,
                             install=args.install, dry_run=args.dry_run)
    if g == "install":
        return ops.cmd_install(cfg, apk_path=args.apk, launch=args.launch)
    if g == "release":
        return ops.cmd_release(cfg, tag=args.tag, apk_path=args.apk, notes_path=args.notes, title=args.title,
                               publish=args.publish, repo=args.repo)
    if g == "dis":
        return dev.cmd_dis(cfg, rva=args.rva, method=args.method, class_filter=args.class_filter, size=args.size,
                           only_calls=args.calls, max_insns=args.max_insns, no_symbols=args.no_symbols)
    if g == "dump":
        return dev.cmd_dump_search(cfg, args.query, kind=args.kind, limit=args.limit, dump_path=args.dump)
    if g == "xref":
        return dev.cmd_xref(cfg, args.rva, limit=args.limit)
    if g == "server":
        return dev.cmd_server_check(cfg, include_workspace=not args.no_workspace)
    if g == "live-ops":
        return dev.cmd_live_ops_validate(cfg, path=args.path)
    if g == "save":
        if args.sub == "inspect":
            return dev.cmd_save_inspect(cfg, db_path=args.db)
        if args.sub == "query":
            return dev.cmd_save_query(cfg, args.table, limit=args.limit, db_path=args.db)
        if args.sub == "backup":
            return dev.cmd_save_backup(cfg, db_path=args.db, out_path=args.out)
        return dev.cmd_save_restore(cfg, args.backup, db_path=args.db)
    if g == "rpc":
        return dev.cmd_rpc_probe(cfg, path=args.path, http_port=args.port, timeout=args.timeout)
    if g == "monitor":
        return ops.cmd_monitor(cfg, minutes=args.minutes)
    if g == "smoke":
        return dev.cmd_smoke(cfg, launch=not args.no_launch, wait=args.wait, monitor_seconds=args.monitor_seconds)
    if g == "ui":
        if args.sub == "size":
            return dev.cmd_ui_size(cfg)
        if args.sub == "shot":
            return dev.cmd_ui_shot(cfg, out_path=args.out)
        if args.sub == "tap":
            return dev.cmd_ui_tap(cfg, args.x, args.y, shot_width=args.shot_width)
        if args.sub == "swipe":
            return dev.cmd_ui_swipe(cfg, args.x1, args.y1, args.x2, args.y2, ms=args.ms)
        if args.sub == "key":
            return dev.cmd_ui_key(cfg, args.key)
        return dev.cmd_launch(cfg, wait=args.wait)
    raise ValueError(f"unknown command group: {g}")


def run_cli(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config()
    try:
        result = dispatch(cfg, args)
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if "--debug" in (argv or sys.argv):
            result["traceback"] = traceback.format_exc()
    print(dumps(result))
    ok = bool(result.get("ok", False))
    if getattr(args, "strict", False) and not result.get("ready", False):
        ok = False
    return 0 if ok else 1


def main() -> None:
    sys.exit(run_cli())


if __name__ == "__main__":
    main()
