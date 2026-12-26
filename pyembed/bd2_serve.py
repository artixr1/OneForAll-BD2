# -*- coding: utf-8 -*-
"""Android runner for the full BD2SelfHost Python server (loopback only)."""
from __future__ import annotations

import builtins
import os
import sys
import threading
import time
import traceback


def _install_lazy_open():
    import lazy_tables
    real_open = builtins.open

    def lazy_open(file, *args, **kwargs):
        try:
            if isinstance(file, (str, bytes, os.PathLike)):
                p = os.fspath(file)
                if isinstance(p, bytes):
                    p = p.decode("utf-8", "replace")
                if not os.path.exists(p):
                    lazy_tables.ensure_export_file(p)
        except Exception:
            pass
        return real_open(file, *args, **kwargs)

    builtins.open = lazy_open


def run_server():
    """Start HTTP (15055 + 15056) + TCP/UDP realtime gateway, then return."""
    _install_lazy_open()
    import app as app_mod
    import gamedata
    from config import config
    from domain import slots
    from state.player import player
    from state.store import store
    from templates import templates
    from routes import ROUTES

    load_routes = app_mod.load_routes
    load_routes()
    try:
        gamedata.validate_startup()
    except Exception as e:
        print(f"[bd2_serve] gamedata.validate_startup: {e}")
    app_mod.REC = None
    active = slots.get_active_slot()
    user = store.user_for_account(active)
    player.seed(templates.obj("LoginUser"))
    print(f"[bd2_serve] active slot=#{active['id']} owner={user['OwnerIndex']} user={user['UserId']} routes={len(ROUTES)}")

    from http.server import ThreadingHTTPServer
    for port in (15055, 15056):
        srv = ThreadingHTTPServer(("127.0.0.1", port), app_mod.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, name=f"BD2Http{port}", daemon=True).start()
        print(f"[bd2_serve] HTTP listening on 127.0.0.1:{port}")

    if bool(config.get("tcp_gateway.enabled", True)):
        try:
            import tcp_gateway
            tcp_gateway.start_in_background()
        except Exception as e:
            print(f"[bd2_serve] tcp_gateway start failed: {e}")
    try:
        from domain import update_check
        update_check.warm_async()
    except Exception:
        pass
    print("[bd2_serve] ready", flush=True)
