"""Hook registry loading and resolution."""
from __future__ import annotations

import json
from pathlib import Path

from .config import Config, PKG_DIR

REGISTRY_PATH = PKG_DIR / "registry.json"


def load_registry(path: str | Path | None = None) -> dict:
    p = Path(path) if path else REGISTRY_PATH
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def make_patch_expected_fields(registry: dict) -> dict[str, str]:
    """Parse expected banner-owner unicode escapes from the registry."""
    out = {}
    for fh in registry.get("field_hooks", []):
        js = fh.get("expected_js", "")
        try:
            out[fh["id"]] = json.loads('"' + js.replace('"', '\\"') + '"')
        except Exception:  # noqa: BLE001
            out[fh["id"]] = fh.get("expected_name", "")
    return out


def load_profile(cfg: Config, path: str | None = None) -> dict:
    p = path or cfg.path("profile")
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def hooks_list(cfg: Config, profile_path: str | None = None) -> dict:
    profile = load_profile(cfg, profile_path)
    registry = load_registry()
    methods = []
    for key, spec in profile.get("methods", {}).items():
        methods.append({
            "key": key, "class": spec.get("class"), "name": spec.get("name"),
            "rva": spec.get("rva"), "rva_hex": hex(spec["rva"]) if spec.get("rva") else None,
            "entry_bytes": spec.get("entry_bytes"), "parameters": spec.get("parameters", []),
            "static": bool(spec.get("static")),
        })
    by_rva = {m["rva"]: m["key"] for m in methods if m.get("rva") is not None}
    guards = []
    for g in profile.get("native_guards", []):
        guards.append({**g, "rva_hex": hex(g["rva"]) if g.get("rva") else None,
                       "profile_method": by_rva.get(g.get("rva"))})
    script_hooks = []
    for h in registry.get("script_hooks", []):
        mspec = h.get("method", {})
        script_hooks.append({
            "id": h["id"], "feature": h.get("feature"), "required": h.get("required"),
            "class": mspec.get("class"), "name": mspec.get("name"), "parameters": mspec.get("parameters"),
            "static": mspec.get("static"), "rva": mspec.get("rva"),
            "rva_hex": hex(mspec["rva"]) if mspec.get("rva") else None,
            "entry_bytes": mspec.get("entry_bytes"), "description": h.get("description"), "source": h.get("source"),
        })
    field_hooks = []
    for fh in registry.get("field_hooks", []):
        field_hooks.append({k: v for k, v in fh.items() if k != "expected_name"})
    return {
        "ok": True,
        "version": profile.get("version_name"),
        "version_code": profile.get("version_code"),
        "profile_id": profile.get("id"),
        "features": profile.get("required_features", []),
        "counts": {"profile_methods": len(methods), "native_guards": len(guards),
                   "script_hooks": len(script_hooks), "field_hooks": len(field_hooks),
                   "behaviors": len(registry.get("behaviors", []))},
        "profile_methods": methods,
        "native_guards": guards,
        "script_hooks": script_hooks,
        "field_hooks": field_hooks,
        "behaviors": registry.get("behaviors", []),
        "data_driven": registry.get("data_driven", {}),
    }


def hooks_show(cfg: Config, key: str) -> dict:
    data = hooks_list(cfg)
    matches = []
    for m in data["profile_methods"]:
        if m["key"] == key:
            matches.append({"type": "profile_method", **m})
    for g in data["native_guards"]:
        if g.get("label") == key:
            matches.append({"type": "native_guard", **g})
    for h in data["script_hooks"]:
        if h["id"] == key:
            matches.append({"type": "script_hook", **h})
    for fh in data["field_hooks"]:
        if fh.get("id") == key:
            matches.append({"type": "field_hook", **fh})
    for b in data["behaviors"]:
        if b.get("id") == key:
            matches.append({"type": "behavior", **b})
    if not matches:
        # substring lookup
        for m in data["profile_methods"]:
            if key.lower() in m["key"].lower():
                matches.append({"type": "profile_method", **m})
    return {"ok": bool(matches), "key": key, "matches": matches,
            **({} if matches else {"error": "no hook matched", "hint": "Run `bd2 hooks list`."})}
