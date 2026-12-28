"""GitHub release publishing with direct streaming upload + digest verification.

`gh release upload` proved unreliable for ~544 MB APKs (timeouts after 900-2400 s, and
`--clobber` can leave a release without its asset). This module uploads directly to
`uploads.github.com` via stdlib `http.client` (token never on argv), verifies size/digest,
uploads replacements under a temporary name first, then swaps names via the API.
"""
from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from .util import run

API_BASE = "https://api.github.com"
UPLOAD_HOST = "uploads.github.com"
ASSET_CONTENT_TYPE = "application/vnd.android.package-archive"


def resolve_token(explicit: str | None = None) -> str | None:
    """Token from GH_TOKEN/GITHUB_TOKEN or `gh auth token` (never echoed/logged)."""
    if explicit:
        return explicit.strip()
    for env in ("GH_TOKEN", "GITHUB_TOKEN"):
        val = os.environ.get(env)
        if val and val.strip():
            return val.strip()
    res = run(["gh", "auth", "token"], timeout=20)
    tok = (res.get("stdout") or "").strip()
    return tok if res.get("ok") and tok else None


def _parse_body(raw: bytes | str | None):
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    raw = raw.strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return raw


def default_api(method: str, path: str, token: str, body=None, timeout: int = 90) -> tuple[int, object]:
    """Call api.github.com; returns (http_status, parsed_json_or_text)."""
    url = API_BASE + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "bd2tool",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, _parse_body(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _parse_body(exc.read())
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": f"{type(exc).__name__}: {exc}"}


def default_upload(repo: str, release_id: int, name: str, file_path: str, token: str,
                   timeout: int = 600, chunk_size: int = 1 << 20) -> tuple[int, object]:
    """Stream a release asset to uploads.github.com; returns (http_status, parsed_json_or_text)."""
    size = os.path.getsize(file_path)
    q = urllib.parse.urlencode({"name": name})
    path = f"/repos/{repo}/releases/{release_id}/assets?{q}"
    conn = http.client.HTTPSConnection(UPLOAD_HOST, timeout=timeout)
    t0 = time.monotonic()
    try:
        conn.putrequest("POST", path, skip_accept_encoding=True)
        conn.putheader("Authorization", f"Bearer {token}")
        conn.putheader("Accept", "application/vnd.github+json")
        conn.putheader("X-GitHub-Api-Version", "2022-11-28")
        conn.putheader("User-Agent", "bd2tool")
        conn.putheader("Content-Type", ASSET_CONTENT_TYPE)
        conn.putheader("Content-Length", str(size))
        conn.endheaders()
        sent = 0
        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                conn.send(chunk)
                sent += len(chunk)
        resp = conn.getresponse()
        raw = resp.read()
        status = resp.status
        obj = _parse_body(raw)
        if isinstance(obj, dict):
            obj = {**obj, "_elapsed_ms": int((time.monotonic() - t0) * 1000), "_bytes_sent": sent}
        return status, obj
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": f"{type(exc).__name__}: {exc}", "_elapsed_ms": int((time.monotonic() - t0) * 1000)}
    finally:
        conn.close()


def asset_matches(asset: dict | None, size: int, sha256: str) -> bool:
    if not isinstance(asset, dict):
        return False
    digest = (asset.get("digest") or "").lower()
    return (asset.get("state") == "uploaded" and asset.get("size") == size
            and digest == f"sha256:{sha256}".lower())


def _asset_error(status: int, obj) -> str:
    if isinstance(obj, dict):
        if "message" in obj:
            return f"HTTP {status}: {obj.get('message')}"
        if "error" in obj:
            return f"HTTP {status}: {obj.get('error')}"
    return f"HTTP {status}: {str(obj)[:300]}"


def publish_release(repo: str, tag: str, title: str, notes_text: str, apk_path: str,
                    sha256: str, target: str = "main", token: str | None = None,
                    upload_timeout: int = 600, api=None, uploader=None) -> dict:
    """Create or update a GitHub release and ensure its APK asset is uploaded and verified.

    `api(method, path, token, body) -> (status, obj)` and
    `uploader(repo, release_id, name, file_path, token, timeout) -> (status, obj)`
    are injectable for tests.
    """
    api = api or default_api
    uploader = uploader or default_upload
    token = token or resolve_token()
    if not token:
        return {"ok": False, "error": "GitHub token not found (set GH_TOKEN/GITHUB_TOKEN or run `gh auth login`)."}
    size = os.path.getsize(apk_path)
    asset_name = f"OneForAll-BD2-{tag}.apk"
    sha_l = sha256.lower()
    result: dict = {"ok": False, "asset_name": asset_name, "bytes": size, "sha256": sha_l}

    # 1) find or create the release
    status, rel = api("GET", f"/repos/{repo}/releases/tags/{tag}", token, None)
    created = False
    if status == 404:
        status, rel = api("POST", f"/repos/{repo}/releases", token, {
            "tag_name": tag, "target_commitish": target, "name": title, "body": notes_text,
            "draft": False, "prerelease": False,
        })
        if status not in (200, 201) or not isinstance(rel, dict) or not rel.get("id"):
            return {**result, "error": "failed to create release: " + _asset_error(status, rel), "status": status}
        created = True
    elif status != 200 or not isinstance(rel, dict) or not rel.get("id"):
        return {**result, "error": "failed to query release: " + _asset_error(status, rel), "status": status}
    release_id = int(rel["id"])
    result["release_id"] = release_id
    result["release_created"] = created

    assets = rel.get("assets") or []
    current = next((a for a in assets if a.get("name") == asset_name), None)
    if asset_matches(current, size, sha_l):
        result.update({"ok": True, "upload": {"skipped": True, "reason": "asset already uploaded with matching size/digest"},
                       "asset": current, "release_url": rel.get("html_url")})
        return result

    # 2) upload under a temporary name first so a failed upload never removes the working asset
    temp_name = f"{asset_name}.new-{sha_l[:8]}"
    for a in assets:
        if a.get("name") == temp_name and a.get("id"):
            api("DELETE", f"/repos/{repo}/releases/assets/{a['id']}", token, None)

    up_status, up = uploader(repo, release_id, temp_name, apk_path, token, upload_timeout)
    if up_status not in (200, 201) or not isinstance(up, dict):
        return {**result, "error": "upload failed: " + _asset_error(up_status, up), "status": up_status, "upload": up}
    new_id = up.get("id")
    if not new_id or up.get("state") != "uploaded" or up.get("size") != size:
        return {**result, "error": "uploaded asset failed verification", "status": up_status, "upload": up,
                "expected_size": size}
    up_digest = (up.get("digest") or "").lower()
    if up_digest and up_digest != f"sha256:{sha_l}":
        api("DELETE", f"/repos/{repo}/releases/assets/{new_id}", token, None)
        return {**result, "error": f"uploaded asset digest mismatch: {up_digest}", "status": up_status, "upload": up}

    # verify server-side metadata (digest is computed asynchronously on some accounts)
    v_status, v_obj = api("GET", f"/repos/{repo}/releases/assets/{new_id}", token, None)
    verified = isinstance(v_obj, dict) and v_obj.get("state") == "uploaded" and v_obj.get("size") == size
    v_digest = ((v_obj or {}).get("digest") or "").lower() if isinstance(v_obj, dict) else ""
    if v_digest and v_digest != f"sha256:{sha_l}":
        verified = False
    if not verified:
        api("DELETE", f"/repos/{repo}/releases/assets/{new_id}", token, None)
        return {**result, "error": "server-side asset verification failed: " + _asset_error(v_status, v_obj),
                "status": v_status}

    # 3) swap: remove old asset(s) with the final name, then rename the verified temp asset
    for a in assets:
        if a.get("name") == asset_name and a.get("id"):
            d_status, d_obj = api("DELETE", f"/repos/{repo}/releases/assets/{a['id']}", token, None)
            if d_status not in (200, 204, 404):
                return {**result, "error": "failed to delete previous asset: " + _asset_error(d_status, d_obj),
                        "status": d_status, "new_asset_id": new_id}
    p_status, p_obj = api("PATCH", f"/repos/{repo}/releases/assets/{new_id}", token, {"name": asset_name})
    if p_status != 200 or not isinstance(p_obj, dict) or p_obj.get("name") != asset_name:
        return {**result, "error": "failed to finalize asset name: " + _asset_error(p_status, p_obj),
                "status": p_status, "new_asset_id": new_id, "new_asset_name": temp_name}

    # 4) final read-back from the release
    f_status, final_rel = api("GET", f"/repos/{repo}/releases/tags/{tag}", token, None)
    final_asset = None
    if f_status == 200 and isinstance(final_rel, dict):
        final_asset = next((a for a in (final_rel.get("assets") or []) if a.get("name") == asset_name), None)
    if not asset_matches(final_asset, size, sha_l):
        return {**result, "error": "final release asset verification failed (size/digest mismatch)",
                "upload": {"id": new_id, "previous": up, "temp_name": temp_name},
                "asset": final_asset, "release_url": (final_rel or {}).get("html_url") if isinstance(final_rel, dict) else None}

    result.update({
        "ok": True,
        "replaced_existing": bool(current),
        "asset": final_asset,
        "release_url": (final_rel or {}).get("html_url") if isinstance(final_rel, dict) else rel.get("html_url"),
        "upload": {
            "skipped": False, "http_status": up_status, "asset_id": new_id,
            "elapsed_ms": up.get("_elapsed_ms"), "bytes_sent": up.get("_bytes_sent", size),
            "temp_name": temp_name, "replaced_existing": bool(current),
        },
    })
    return result
