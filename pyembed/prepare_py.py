# -*- coding: utf-8 -*-
"""Stage the full BD2SelfHost Python server into the Chaquopy project tree.

Output layout:
  src/main/python/bd2boot.py
  src/main/python/bd2bootdata/pyserver/...   (extracted at Python startup, <4MB)
  src/main/python/bd2bootdata/seed_state/... (only used on first launch)
  src/main/python/bd2bootdata/lazy_tables.py (patched into pyserver root)
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile

SKIP_DIRS = {"__pycache__"}
TOP_SKIP = {"admin.py", "admin_ui.html", "auth_ui.html"}


def _deep_merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config():
    """Resolved build config from BD2_BUILD_CONFIG (`bd2 build`) or the repo workspace config."""
    explicit = os.environ.get("BD2_BUILD_CONFIG")
    if explicit:
        with open(explicit, encoding="utf-8-sig") as f:
            return json.load(f)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.environ.get("BD2_REPO"),
        os.path.join(here, ".."),
        os.path.join(here, "..", ".."),
        os.path.join(here, "..", "OneForAll-BD2"),
        os.path.join(here, "..", "..", "OneForAll-BD2"),
    ]
    for cand in candidates:
        if not cand:
            continue
        cand = os.path.abspath(cand)
        cfg_dir = os.path.join(cand, "bd2tool")
        default = os.path.join(cfg_dir, "workspace.default.json")
        if not os.path.isfile(default):
            continue
        with open(default, encoding="utf-8-sig") as f:
            data = json.load(f)
        local = os.path.join(cfg_dir, "workspace.local.json")
        if os.path.isfile(local):
            with open(local, encoding="utf-8-sig") as f:
                data = _deep_merge(data, json.load(f))
        paths = data.setdefault("paths", {})
        for k in list(paths):
            env_val = os.environ.get("BD2_PATH_" + k.upper())
            if env_val:
                paths[k] = env_val
            v = paths[k]
            if isinstance(v, str) and v and not os.path.isabs(v) and (os.sep in v or "/" in v):
                paths[k] = os.path.normpath(os.path.join(cand, v.replace("\\", "/")))
        return data
    raise SystemExit("workspace config not found; run via `bd2 build` or set BD2_BUILD_CONFIG")


def copy_tree(src, dst, ignore=None):
    def _ignore(d, names):
        out = [n for n in names if n in SKIP_DIRS or n.endswith(".pyc")]
        if ignore:
            out += ignore(d, names)
        return out
    shutil.copytree(src, dst, ignore=_ignore, dirs_exist_ok=True)


def main():
    ws = load_config()
    P = ws["paths"]
    server_dir = P["server_source"]
    proj = P["pyembed_project"]
    data = os.path.join(proj, "app", "src", "main", "python", "bd2bootdata")
    stage_srv = os.path.join(proj, "_stage_pyserver")
    seed = os.path.join(data, "seed_state")
    game_version = ws["game_version"]
    if os.path.isdir(data):
        shutil.rmtree(data)
    if os.path.isdir(stage_srv):
        shutil.rmtree(stage_srv)
    os.makedirs(data)
    os.makedirs(stage_srv)
    os.makedirs(seed)

    # --- top-level python modules ---
    for fn in sorted(os.listdir(server_dir)):
        full = os.path.join(server_dir, fn)
        if not os.path.isfile(full) or not fn.endswith(".py") or fn in TOP_SKIP:
            continue
        shutil.copy2(full, os.path.join(stage_srv, fn))

    # --- package dirs ---
    for d in ("domain", "routes", "gamedata", "projectors", "store"):
        copy_tree(os.path.join(server_dir, d), os.path.join(stage_srv, d))
    os.makedirs(os.path.join(stage_srv, "state"))
    for fn in ("__init__.py", "player.py", "store.py"):
        shutil.copy2(os.path.join(server_dir, "state", fn), os.path.join(stage_srv, "state", fn))

    # --- data dir (no tables here; tables are lazily pulled from the APK) ---
    os.makedirs(os.path.join(stage_srv, "data"))
    for fn in os.listdir(os.path.join(server_dir, "data")):
        full = os.path.join(server_dir, "data", fn)
        if os.path.isdir(full):
            if fn == "__pycache__":
                continue
            copy_tree(full, os.path.join(stage_srv, "data", fn))
        elif fn.endswith(".json"):
            shutil.copy2(full, os.path.join(stage_srv, "data", fn))

    # --- config ---
    os.makedirs(os.path.join(stage_srv, "config"))
    with open(os.path.join(server_dir, "config", "server.json"), encoding="utf-8-sig") as f:
        cfg = json.load(f)
    cfg.setdefault("server", {})
    cfg["server"].update({
        "host": "127.0.0.1",
        "port": 15055,
        "tls": False,
        "region": 1,
        "chat_address": "127.0.0.1:9900",
    })
    cfg.setdefault("public", {})
    cfg["public"]["base_url"] = "http://127.0.0.1:15055/"
    cfg.setdefault("market", {})
    cfg["market"]["client_version"] = game_version
    cfg.setdefault("admin", {})
    cfg["admin"]["enabled"] = False
    cfg.setdefault("tcp_gateway", {})
    cfg["tcp_gateway"].update({"enabled": True, "host": "127.0.0.1", "port": 9900, "public_host": "127.0.0.1"})
    cfg.setdefault("update_check", {})
    cfg["update_check"]["enabled"] = False
    cfg.setdefault("logging", {})
    cfg["logging"]["dir"] = "logs"
    cfg["logging"]["record_bodies"] = False
    with open(os.path.join(stage_srv, "config", "server.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    shutil.copy2(os.path.join(server_dir, "config", "live_ops.json"), os.path.join(stage_srv, "config", "live_ops.json"))

    # --- clean state snapshot ---
    src_db = os.path.join(server_dir, "state", "bd2.sqlite3")
    dst_db = os.path.join(seed, "bd2.sqlite3")
    s = sqlite3.connect(src_db)
    d = sqlite3.connect(dst_db)
    with d:
        s.backup(d)
    s.close()
    d.execute("PRAGMA journal_mode=DELETE")
    d.close()
    shutil.copy2(os.path.join(server_dir, "state", "users.json"), os.path.join(seed, "users.json"))

    # --- gateway shim + Android runner ---
    shutil.copy2(os.path.join(proj, "gateway_local.py"), os.path.join(stage_srv, "gateway_local.py"))
    shutil.copy2(os.path.join(proj, "bd2_serve.py"), os.path.join(stage_srv, "bd2_serve.py"))
    shutil.copy2(os.path.join(proj, "lazy_tables.py"), os.path.join(stage_srv, "lazy_tables.py"))

    # --- patch app.py: local Neon/gateway routes before RPC dispatch ---
    app_path = os.path.join(stage_srv, "app.py")
    src = open(app_path, encoding="utf-8").read()
    marker = '        endpoint = self._endpoint(path)\n'
    if src.count(marker) != 1:
        raise SystemExit("app.py handle marker not unique")
    patch = '''        # ---- local Neon SDK / bootstrap gateway shim (phone-embedded build) ----
        try:
            import gateway_local
            gw = gateway_local.handle_gateway(method, self.path, self.headers, body)
            if gw is not None:
                gst, gct, gbody = gw
                return self._send(Response(gbody, {"Content-Type": gct}, status=gst))
        except Exception as _gw_exc:
            print(f"[gateway_local] error: {_gw_exc}")

'''
    src = src.replace(marker, patch + marker, 1)
    open(app_path, "w", encoding="utf-8").write(src)

    # --- patch gamedata/_core.py: lazy-extract table before existence check ---
    core_path = os.path.join(stage_srv, "gamedata", "_core.py")
    src = open(core_path, encoding="utf-8").read()
    old = 'def _load_jsonl(path: str) -> list[dict]:\n    if not os.path.exists(path):\n        return []\n'
    if src.count(old) != 1:
        raise SystemExit("_load_jsonl marker not unique")
    new = ('def _load_jsonl(path: str) -> list[dict]:\n'
           '    try:\n'
           '        import lazy_tables\n'
           '        lazy_tables.ensure_export_file(path)\n'
           '    except Exception:\n'
           '        pass\n'
           '    if not os.path.exists(path):\n'
           '        return []\n')
    src = src.replace(old, new, 1)
    open(core_path, "w", encoding="utf-8").write(src)

    # --- pack the server tree into a single data zip (Chaquopy treats nested
    # directories with __init__.py as Python packages and would not extract
    # them as plain files; a zip data file is always extracted intact) ---
    zip_path = os.path.join(data, "pyserver.zip")
    total = 0
    n = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root_dir, _dirs, files in os.walk(stage_srv):
            for fn in sorted(files):
                full = os.path.join(root_dir, fn)
                rel = os.path.relpath(full, stage_srv).replace("\\", "/")
                z.write(full, rel)
                n += 1
                total += os.path.getsize(full)
    shutil.rmtree(stage_srv, ignore_errors=True)
    print(f"staged pyserver files={n} raw={total/1048576:.2f} MB zip={os.path.getsize(zip_path)/1048576:.2f} MB db={os.path.getsize(dst_db)}")


if __name__ == "__main__":
    if "--check-config" in sys.argv[1:]:
        print(json.dumps(load_config(), indent=2))
    else:
        main()
