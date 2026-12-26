# -*- coding: utf-8 -*-
"""Local Neon SDK / bootstrap gateway routes for the phone-embedded server.

The original PC setup ran a Node gateway in front of the Python game server.
On the phone the Python server binds the loopback port directly, so these
routes are handled here before normal RPC dispatch.
"""
from __future__ import annotations

import hashlib
import json
import time

MEMBER_ID = 32000001


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _make_token(member_id: int) -> str:
    ts = str(int(time.time()))
    digest = hashlib.sha1(f"{member_id}{ts}".encode()).hexdigest().upper()
    return f"{member_id}|0|0|0|{digest}|{ts}"


def _login_value(autologin: bool) -> dict:
    token = _make_token(MEMBER_ID)
    member = {"member_id": MEMBER_ID, "reg_path": "EMAIL", "reg_nation": "CN", "is_guest_login": False}
    if autologin:
        member["crt_dt"] = int(time.time())
    value = {"member_id": MEMBER_ID, "access_token": token, "member": member}
    if autologin:
        value["unreg_status"] = "N"
    return value


def _ok(value=None):
    return _json({"result_code": "000", "result_msg": "API_OK", "value": value})


def handle_gateway(method: str, raw_path: str, headers, body: bytes):
    """Return (status, content_type, body_bytes) or None for normal RPC paths."""
    path = (raw_path or "/").split("?", 1)[0]
    ct = "application/json; charset=utf-8"
    if method == "GET" and path.endswith("/ping"):
        return 200, "text/plain", b"pong"
    if path == "/serverinfo":
        return 200, ct, b'{"gatewayEnabled":false}'
    if path == "/patch/status":
        return 200, ct, _json({
            "enabled": True, "minimumVersion": "0.0.0", "currentVersion": "3.0.2",
            "requiredDllVersion": "3.0.2", "dllMismatch": False, "updateRequired": False,
            "downloadUrl": "/patch/download", "downloadDestination": "",
        })
    if path in ("/patch/update", "/patch/download"):
        return 200, "text/html; charset=utf-8", b"<html><body>local patch active</body></html>"

    tail = path.rstrip("/").rsplit("/", 1)[-1]
    if method == "POST" and tail == "sendAuthEmail":
        return 200, ct, _ok("SUCCESS")
    if method == "POST" and tail in ("emailpincode", "webtoken"):
        return 200, ct, _ok(_login_value(False))
    if method == "POST" and (
        "/autologin" in path
        or path.endswith("/firebase/login")
        or path.endswith("/weblogin/login")
        or tail in ("login", "autologin")
    ):
        return 200, ct, _ok(_login_value(True))
    if method == "POST" and (path.endswith("/neo/logout") or path.endswith("/weblogin/logout")):
        return 200, ct, _ok(True)
    if method == "GET" and path.endswith("/members/@self"):
        return 200, ct, _ok({
            "member_id": MEMBER_ID, "crt_dt": int(time.time()),
            "reg_path": "EMAIL", "reg_nation": "CN", "is_guest_login": False,
        })
    if method == "POST" and "/api/eula/" in path:
        return 200, ct, b'{"result_code":"000","result_msg":"API_OK"}'
    if method == "POST" and path.endswith("/api/members/analytics"):
        return 200, ct, b"{}"
    # Unknown Neon account / message bridge calls: acknowledge instead of
    # falling through into the game RPC dispatcher.
    if path.startswith("/Common/api/") or path.startswith("/Common/message/"):
        return 200, ct, _ok({} if path.startswith("/Common/api/") else True)
    return None
