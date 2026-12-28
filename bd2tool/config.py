"""Workspace configuration loading and path resolution."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
REPO_ROOT = PKG_DIR.parent

SECRET_KEYS = ("ks_pass", "key_pass", "password", "token")


def resolve_config_path(val: str) -> str:
    """Resolve repo-relative path values (e.g. '../adb/platform-tools/adb.exe').

    Bare command names (e.g. 'node', 'py') are returned unchanged; absolute paths are
    returned unchanged; relative paths containing a separator resolve against REPO_ROOT.
    """
    if not val:
        return val
    if os.path.isabs(val) or not (os.sep in val or "/" in val):
        return val
    return os.path.normpath(os.path.join(str(REPO_ROOT), val))


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _read_json(path: Path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


class Config:
    def __init__(self) -> None:
        default_path = PKG_DIR / "workspace.default.json"
        self.data = _read_json(default_path)
        self.sources = [str(default_path)]
        local_path = PKG_DIR / "workspace.local.json"
        if local_path.is_file():
            self.data = _deep_merge(self.data, _read_json(local_path))
            self.sources.append(str(local_path))
        self._apply_env()

    def _apply_env(self) -> None:
        paths = self.data.setdefault("paths", {})
        settings = self.data.setdefault("settings", {})
        if os.environ.get("BD2_SERIAL"):
            self.data["device_serial"] = os.environ["BD2_SERIAL"]
        # Signing credentials always come from env or the gitignored local config.
        if os.environ.get("BD2_KS_PASS"):
            settings["ks_pass"] = os.environ["BD2_KS_PASS"]
        if os.environ.get("BD2_KEY_PASS"):
            settings["key_pass"] = os.environ["BD2_KEY_PASS"]
        if os.environ.get("BD2_KEY_ALIAS"):
            settings["key_alias"] = os.environ["BD2_KEY_ALIAS"]
        # Optional generic path overrides: BD2_PATH_<UPPER_KEY>=...
        for k in list(paths.keys()):
            env_val = os.environ.get("BD2_PATH_" + k.upper())
            if env_val:
                paths[k] = env_val

    # -- generic accessors -------------------------------------------------
    def get(self, key: str, default=None):
        if key in self.data:
            return self.data[key]
        if key in self.data.get("settings", {}):
            return self.data["settings"][key]
        return self.data.get("paths", {}).get(key, default)

    def setting(self, key: str, default=None):
        return self.data.get("settings", {}).get(key, default)

    def path(self, key: str) -> str:
        val = self.data.get("paths", {}).get(key)
        if val is None:
            raise KeyError(f"unknown path key: {key}")
        return resolve_config_path(str(val))

    def build_export(self) -> dict:
        """Resolved, secret-free config passed to build scripts (via BD2_BUILD_CONFIG)."""
        return {
            "package": self.package(),
            "game_version": self.version(),
            "version_code": self.version_code(),
            "paths": {k: self.path(k) for k in sorted(self.data.get("paths", {}))},
            "settings": {
                k: v for k, v in self.data.get("settings", {}).items()
                if not any(s in k.lower() for s in SECRET_KEYS)
            },
        }

    def p(self, key: str) -> Path:
        return Path(self.path(key))

    def exists(self, key: str) -> bool:
        try:
            return self.p(key).exists()
        except KeyError:
            return False

    def version(self) -> str:
        return str(self.data.get("game_version", "0.0.0"))

    def version_code(self) -> int:
        return int(self.data.get("version_code", 0))

    def package(self) -> str:
        return str(self.data.get("package", "com.neowizgames.game.browndust2"))

    def serial(self) -> str:
        return str(self.data.get("device_serial") or "")

    def redacted(self) -> dict:
        def scrub(obj):
            if isinstance(obj, dict):
                out = {}
                for k, v in obj.items():
                    if any(s in k.lower() for s in SECRET_KEYS):
                        out[k] = "***" if v else ""
                    else:
                        out[k] = scrub(v)
                return out
            if isinstance(obj, list):
                return [scrub(x) for x in obj]
            return obj

        return scrub(copy.deepcopy(self.data))

    def path_report(self) -> dict:
        out = {}
        for key in sorted(self.data.get("paths", {})):
            val = self.path(key)
            exists = None
            # Commands like "node"/"py" are resolved through PATH, not as files.
            if os.path.isabs(val) or os.sep in val or "/" in val:
                exists = os.path.exists(val)
            out[key] = {"path": val, "exists": exists}
        return out


_cfg: Config | None = None


def load_config(refresh: bool = False) -> Config:
    global _cfg
    if _cfg is None or refresh:
        _cfg = Config()
    return _cfg


def repo_path(*parts: str) -> Path:
    return REPO_ROOT.joinpath(*parts)
