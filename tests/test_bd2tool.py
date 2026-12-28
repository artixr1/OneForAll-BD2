"""Stdlib regression tests for bd2tool (no proprietary artifacts or network needed).

Run: py -X utf8 -m unittest discover -s tests -v
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bd2tool import cmds_ops, config as config_mod, dump as dump_mod, github_release, monitor  # noqa: E402
from bd2tool.config import Config, resolve_config_path  # noqa: E402


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def make_synthetic_apk(directory: str, version_code: int = 241013) -> tuple[str, dict]:
    """Build a minimal structurally-valid APK accepted by verify_apk()."""
    apk = os.path.join(directory, "synthetic.apk")
    libs = {
        "libil2cpp.so": b"ELF-il2cpp",
        "libbd2patch.so": b"ELF-patch",
        "libbd2patch.config.so": b"config",
        "libbd2patch.script.so": b"",
    }
    meta = b"metadata"
    dex = b"dex-bootstrap"
    script_cfg = {
        "package": "com.neowizgames.game.browndust2",
        "version_code": version_code,
        "server_url": "http://127.0.0.1:15055",
        "profile": {"id": "synthetic", "methods": {}, "native_guards": []},
    }
    script = ("globalThis.BD2_CONFIG = " + json.dumps(script_cfg) + ";\n"
              "// getEventListBytes Il2Cpp.mainThread.schedule BD2Archive\n").encode("utf-8")
    libs["libbd2patch.script.so"] = script
    manifest = {
        "package": "com.neowizgames.game.browndust2",
        "version_code": version_code,
        "patch_version": "test",
        "server_url": "http://127.0.0.1:15055",
        "metadata_sha256": _sha(meta),
        "bootstrap_dex": {"sha256": _sha(dex)},
        "library_files": [{"name": n, "sha256": _sha(b)} for n, b in libs.items()],
        "profile": {
            "id": "synthetic",
            "native_sha256": _sha(libs["libil2cpp.so"]),
            "metadata_sha256": _sha(meta),
            "required_features": ["routing"],
            "methods": {"a": {"rva": 1}},
            "native_guards": [],
        },
    }
    with zipfile.ZipFile(apk, "w") as z:
        z.writestr("assets/bd2patch/manifest.json", json.dumps(manifest))
        for n, b in libs.items():
            z.writestr("lib/arm64-v8a/" + n, b)
        z.writestr("assets/bin/Data/Managed/Metadata/global-metadata.dat", meta)
        z.writestr("classes4.dex", dex)
    return apk, manifest


class DumpNormalizationTests(unittest.TestCase):
    def test_type_normalization(self):
        self.assertEqual(dump_mod.normalize_type("System.Collections.Generic.List`1<System.String>"),
                         "System.Collections.Generic.List<System.String>")
        self.assertEqual(dump_mod.normalize_type("Dictionary<int, string>"), "Dictionary<System.Int32,System.String>")
        self.assertEqual(dump_mod.simple_type("System.Collections.Generic.List<System.String>"), "List<String>")

    def test_param_and_skeleton(self):
        self.assertEqual(dump_mod.dump_param_type("out Dictionary<int, string> map = null"), "Dictionary<int, string>")
        self.assertEqual(dump_mod.param_type_norm("ref int count"), "System.Int32")
        self.assertEqual(dump_mod.obf_skeleton("abc\u4e2d\u6587def"), "abc~def")

    def test_type_full_name(self):
        self.assertEqual(dump_mod.type_full_name({"name": "Outer.Inner", "ns": ""}, {"Outer": "NS"}), "NS.Outer/Inner")
        self.assertEqual(dump_mod.type_full_name({"name": "Plain", "ns": "A.B"}), "A.B.Plain")


class ConfigTests(unittest.TestCase):
    def test_resolve_relative_and_bare_paths(self):
        self.assertEqual(resolve_config_path("node"), "node")
        self.assertEqual(resolve_config_path(""), "")
        abs_p = str(ROOT / "x")
        self.assertEqual(resolve_config_path(abs_p), abs_p)
        rel = resolve_config_path("..\\adb\\platform-tools\\adb.exe")
        self.assertEqual(Path(rel), (ROOT.parent / "adb" / "platform-tools" / "adb.exe").resolve())

    def test_default_config_is_repo_relative(self):
        raw = json.loads((ROOT / "bd2tool" / "workspace.default.json").read_text(encoding="utf-8"))
        for k, v in raw["paths"].items():
            self.assertFalse(v.lower().startswith("d:\\bd2-re"), f"{k} is still machine-absolute: {v}")
        cfg = Config()
        self.assertTrue(os.path.isabs(cfg.path("profile")))
        self.assertTrue(cfg.path("profile").endswith(os.path.join("build13", "profile13.json")))

    def test_build_export_has_no_secrets(self):
        cfg = Config()
        cfg.data = copy.deepcopy(cfg.data)
        cfg.data["settings"]["ks_pass"] = "super-secret"
        cfg.data["settings"]["key_pass"] = "another-secret"
        cfg.data["settings"]["auth_token"] = "tok"
        exported = cfg.build_export()
        flat = json.dumps(exported).lower()
        self.assertNotIn("super-secret", flat)
        self.assertNotIn("another-secret", flat)
        self.assertNotIn("auth_token", flat)
        self.assertEqual(cfg.redacted()["settings"]["ks_pass"], "***")

    def test_env_overrides(self):
        with mock.patch.dict(os.environ, {"BD2_PATH_OUT_APK": "C:\\tmp\\out.apk", "BD2_KEY_ALIAS": "alias2",
                                          "BD2_PATH_NODE": "node"}):
            cfg = Config()
            self.assertEqual(cfg.path("out_apk"), "C:\\tmp\\out.apk")
            self.assertEqual(cfg.setting("key_alias"), "alias2")
            self.assertEqual(cfg.path("node"), "node")


class VerifyApkTests(unittest.TestCase):
    def test_synthetic_apk_valid_and_tamper_detected(self):
        cfg = Config()
        with tempfile.TemporaryDirectory() as td:
            apk, manifest = make_synthetic_apk(td)
            res = cmds_ops.verify_apk(cfg, apk)
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["script"]["contains_dummy_filter_guard"])
            self.assertTrue(res["script"]["contains_async_purchase"])
            self.assertTrue(res["script"]["contains_archive_unlock"])

            bad = os.path.join(td, "bad.apk")
            with zipfile.ZipFile(apk) as zin, zipfile.ZipFile(bad, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename == "assets/bd2patch/manifest.json":
                        m = json.loads(data)
                        m["library_files"][0]["sha256"] = "0" * 64
                        data = json.dumps(m).encode()
                    zout.writestr(info, data)
            res_bad = cmds_ops.verify_apk(cfg, bad)
            self.assertFalse(res_bad["ok"])
            self.assertFalse(res_bad["library_files"][0]["ok"])

    def test_missing_apk(self):
        res = cmds_ops.verify_apk(Config(), os.path.join(tempfile.gettempdir(), "does-not-exist-bd2.apk"))
        self.assertFalse(res["ok"])


class MonitorTests(unittest.TestCase):
    def test_pure_helpers(self):
        self.assertEqual(monitor.pid_from_output("  12345 678\n"), "12345")
        self.assertEqual(monitor.pid_from_output(""), "")
        self.assertEqual(monitor.pid_from_output("not a pid"), "")
        self.assertTrue(monitor.is_hard("E/AndroidRuntime: FATAL EXCEPTION: main"))
        self.assertTrue(monitor.is_interest("E/libsigchain( 100): signal 11 (SIGSEGV)"))
        self.assertTrue(monitor.is_interest("I/python.stdout( 100): err=1 boom"))
        self.assertFalse(monitor.is_interest("I/python.stdout( 100): err=0 (session)"))
        self.assertEqual(monitor.parse_dropbox_line("2026-12-27 21:00:00 data_app_crash (text)"),
                         ("2026-12-27 21:00:00", "data_app_crash"))
        self.assertIsNone(monitor.parse_dropbox_line("2026-12-27 21:00:00 system_app_anr"))
        txt = ("2026-12-27 21:00:00 data_app_crash entry one\n"
               "2026-12-27 21:01:00 data_app_crash entry two\n")
        self.assertEqual(monitor.select_dropbox_block(txt, "2026-12-27 21:00:00", "data_app_crash"),
                         "2026-12-27 21:00:00 data_app_crash entry one")
        self.assertEqual(monitor.select_dropbox_block(txt, "2026-12-27 21:01:00", "data_app_crash"),
                         "2026-12-27 21:01:00 data_app_crash entry two")
        self.assertTrue(monitor.line_belongs("E/Unity( 42): x", {"42"}, "com.x.game"))
        self.assertTrue(monitor.line_belongs("I/python.stderr( 7): boom", set(), "com.x.game"))
        self.assertFalse(monitor.line_belongs("I/Other( 9): unrelated", {"42"}, "com.x.game"))

    def _cfg(self, td: str) -> Config:
        cfg = Config()
        cfg.data = copy.deepcopy(cfg.data)
        cfg.data["paths"]["crash_log"] = os.path.join(td, "monitor.log")
        cfg.data["paths"]["crash_events"] = os.path.join(td, "events.log")
        return cfg

    def test_process_gone_is_hard_event(self):
        class FakeAdb:
            adb = __file__

            def __init__(self):
                self.pid_calls = 0

            def shell_text(self, *args, **kwargs):
                if args and args[0] == "pidof":
                    self.pid_calls += 1
                    return "100" if self.pid_calls == 1 else ""
                return ""

            def run(self, args, timeout=30):
                return {"ok": True, "stdout": ""}

            def shell(self, *args, timeout=30):
                return {"ok": True, "stdout": ""}

            def exit_info(self, *args, **kwargs):
                return []

        with tempfile.TemporaryDirectory() as td:
            cfg = self._cfg(td)
            res = monitor.run_monitor(cfg, minutes=0.02, adb=FakeAdb(), poll_seconds=0.02, dropbox_interval=60)
            self.assertFalse(res["ok"])
            self.assertEqual(res["rc"], 2)
            self.assertTrue(any("APP PROCESS GONE" in x for x in res["hard_events"]))
            events = Path(res["events_file"]).read_text(encoding="utf-8")
            self.assertIn("APP PROCESS GONE (previous pid=100)", events)
            self.assertEqual(res["monitor_engine"], "python")

    def test_hard_logcat_line_detected(self):
        class FakeAdb:
            adb = __file__

            def __init__(self):
                self.log_calls = 0

            def shell_text(self, *args, **kwargs):
                return "100" if args and args[0] == "pidof" else ""

            def run(self, args, timeout=30):
                self.log_calls += 1
                if self.log_calls == 1:
                    return {"ok": True, "stdout": ""}
                return {"ok": True, "stdout": "12-27 21:00:00.000 E/Unity( 100): FATAL EXCEPTION boom\n"}

            def shell(self, *args, timeout=30):
                return {"ok": True, "stdout": ""}

            def exit_info(self, *args, **kwargs):
                return [{"reason": "SIGNALED", "signal": "SIGSEGV", "status": 11}]

        with tempfile.TemporaryDirectory() as td:
            cfg = self._cfg(td)
            res = monitor.run_monitor(cfg, minutes=0.02, adb=FakeAdb(), poll_seconds=0.02, dropbox_interval=60)
            self.assertFalse(res["ok"])
            self.assertEqual(res["rc"], 2)
            self.assertTrue(any("FATAL EXCEPTION" in x for x in res["hard_events"]))
            self.assertEqual(res["recent_exits"][0]["signal"], "SIGSEGV")

    def test_clean_timeout(self):
        class FakeAdb:
            adb = __file__

            def shell_text(self, *args, **kwargs):
                return "100" if args and args[0] == "pidof" else ""

            def run(self, args, timeout=30):
                return {"ok": True, "stdout": ""}

            def shell(self, *args, timeout=30):
                return {"ok": True, "stdout": ""}

            def exit_info(self, *args, **kwargs):
                return []

        with tempfile.TemporaryDirectory() as td:
            cfg = self._cfg(td)
            res = monitor.run_monitor(cfg, minutes=0.005, adb=FakeAdb(), poll_seconds=0.02, dropbox_interval=60)
            self.assertTrue(res["ok"])
            self.assertEqual(res["rc"], 0)
            self.assertEqual(res["hard_event_count"], 0)
            self.assertIn("no hard crash event", res["summary"])


class FakeGitHub:
    def __init__(self):
        self.release = None
        self.assets: dict[int, dict] = {}
        self.next_id = 100
        self.calls: list[tuple[str, str]] = []
        self.upload_calls: list[str] = []
        self.fail_upload = False
        self.corrupt_digest = False

    def api(self, method, path, token, body):
        self.calls.append((method, path))
        if method == "GET" and path.endswith("/releases/tags/v1"):
            if not self.release:
                return 404, {"message": "Not Found"}
            return 200, {**self.release, "assets": list(self.assets.values())}
        if method == "POST" and path.endswith("/releases"):
            self.release = {"id": 7, "html_url": "https://example.invalid/release", "assets": [],
                            "tag_name": body.get("tag_name")}
            return 201, {**self.release, "assets": []}
        if "/releases/assets/" in path:
            aid = int(path.rsplit("/", 1)[-1])
            if method == "GET":
                return (200, self.assets[aid]) if aid in self.assets else (404, {"message": "Not Found"})
            if method == "PATCH":
                self.assets[aid]["name"] = body["name"]
                return 200, self.assets[aid]
            if method == "DELETE":
                self.assets.pop(aid, None)
                return 204, None
        return 404, {"message": f"unexpected {method} {path}"}

    def uploader(self, repo, release_id, name, file_path, token, timeout):
        self.upload_calls.append(name)
        if self.fail_upload:
            return 500, {"message": "upload boom"}
        data = Path(file_path).read_bytes()
        digest = _sha(data)
        if self.corrupt_digest:
            digest = "0" * 64
        aid = self.next_id
        self.next_id += 1
        asset = {"id": aid, "name": name, "size": len(data), "state": "uploaded",
                 "digest": "sha256:" + digest, "html_url": "https://example.invalid/asset"}
        self.assets[aid] = asset
        return 201, {**asset, "_elapsed_ms": 1, "_bytes_sent": len(data)}


class GitHubReleaseTests(unittest.TestCase):
    def test_asset_matches(self):
        self.assertTrue(github_release.asset_matches(
            {"state": "uploaded", "size": 10, "digest": "sha256:" + "a" * 64}, 10, "A" * 64))
        self.assertFalse(github_release.asset_matches(
            {"state": "uploaded", "size": 11, "digest": "sha256:" + "a" * 64}, 10, "a" * 64))
        self.assertFalse(github_release.asset_matches(None, 10, "a" * 64))

    def test_create_then_update_then_skip(self):
        gh = FakeGitHub()
        with tempfile.TemporaryDirectory() as td:
            fpath = os.path.join(td, "app.apk")
            Path(fpath).write_bytes(b"v1-bytes")
            r1 = github_release.publish_release("o/r", "v1", "Title", "notes", fpath, _sha(b"v1-bytes"),
                                                token="t", api=gh.api, uploader=gh.uploader)
            self.assertTrue(r1["ok"], r1)
            self.assertTrue(r1["release_created"])
            self.assertEqual(len(gh.upload_calls), 1)
            self.assertTrue(gh.upload_calls[0].startswith("OneForAll-BD2-v1.apk.new-"))
            final = [a for a in gh.assets.values() if a["name"] == "OneForAll-BD2-v1.apk"]
            self.assertEqual(len(final), 1)
            self.assertEqual(final[0]["size"], len(b"v1-bytes"))

            r2 = github_release.publish_release("o/r", "v1", "Title", "notes", fpath, _sha(b"v1-bytes"),
                                                token="t", api=gh.api, uploader=gh.uploader)
            self.assertTrue(r2["ok"], r2)
            self.assertTrue(r2["upload"]["skipped"])
            self.assertEqual(len(gh.upload_calls), 1)

            Path(fpath).write_bytes(b"v2-bytes-longer")
            r3 = github_release.publish_release("o/r", "v1", "Title", "notes", fpath, _sha(b"v2-bytes-longer"),
                                                token="t", api=gh.api, uploader=gh.uploader)
            self.assertTrue(r3["ok"], r3)
            self.assertTrue(r3["upload"]["replaced_existing"])
            self.assertEqual(len(gh.upload_calls), 2)
            self.assertEqual([a["name"] for a in gh.assets.values()], ["OneForAll-BD2-v1.apk"])
            self.assertEqual(list(gh.assets.values())[0]["digest"], "sha256:" + _sha(b"v2-bytes-longer"))

    def test_upload_failure_keeps_existing_asset(self):
        gh = FakeGitHub()
        with tempfile.TemporaryDirectory() as td:
            fpath = os.path.join(td, "app.apk")
            Path(fpath).write_bytes(b"v1-bytes")
            self.assertTrue(github_release.publish_release("o/r", "v1", "T", "n", fpath, _sha(b"v1-bytes"),
                                                           token="t", api=gh.api, uploader=gh.uploader)["ok"])
            gh.fail_upload = True
            Path(fpath).write_bytes(b"v2")
            r = github_release.publish_release("o/r", "v1", "T", "n", fpath, _sha(b"v2"),
                                               token="t", api=gh.api, uploader=gh.uploader)
            self.assertFalse(r["ok"])
            self.assertEqual([a["name"] for a in gh.assets.values()], ["OneForAll-BD2-v1.apk"])

    def test_digest_mismatch_cleans_temp_asset(self):
        gh = FakeGitHub()
        with tempfile.TemporaryDirectory() as td:
            fpath = os.path.join(td, "app.apk")
            Path(fpath).write_bytes(b"v1-bytes")
            self.assertTrue(github_release.publish_release("o/r", "v1", "T", "n", fpath, _sha(b"v1-bytes"),
                                                           token="t", api=gh.api, uploader=gh.uploader)["ok"])
            gh.corrupt_digest = True
            Path(fpath).write_bytes(b"v2")
            r = github_release.publish_release("o/r", "v1", "T", "n", fpath, _sha(b"v2"),
                                               token="t", api=gh.api, uploader=gh.uploader)
            self.assertFalse(r["ok"])
            self.assertIn("digest mismatch", r["error"])
            self.assertEqual([a["name"] for a in gh.assets.values()], ["OneForAll-BD2-v1.apk"])

    def test_missing_token(self):
        with mock.patch.object(github_release, "resolve_token", return_value=None):
            r = github_release.publish_release("o/r", "v1", "T", "n", __file__, "0" * 64)
        self.assertFalse(r["ok"])
        self.assertIn("token", r["error"].lower())


class BuildParameterizationTests(unittest.TestCase):
    def test_scripts_accept_explicit_build_config(self):
        cfg = {"package": "com.example", "game_version": "9.9.9", "version_code": 999,
               "paths": {"server_source": "S1", "pyembed_project": "P1", "official_dir": "O1",
                         "apk_x": "A1", "build_dir": "B1", "stage_tables": "ST1", "analysis_export": "E1",
                         "dec_base_manifest": "M1", "community_manifest": "M2"},
               "settings": {}}
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "build-config.json")
            Path(cfg_path).write_text(json.dumps(cfg), encoding="utf-8")
            env = {**os.environ, "BD2_BUILD_CONFIG": cfg_path}
            for script in ("pyembed/prepare_py.py", "tools/merge_apk_full.py", "tools/patch_manifest13.py"):
                proc = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / script), "--check-config"],
                                      capture_output=True, text=True, env=env, timeout=30)
                self.assertEqual(proc.returncode, 0, f"{script}: {proc.stderr}")
                self.assertEqual(json.loads(proc.stdout), cfg, script)

    def test_prepare_py_has_no_hardcoded_host_paths_or_version(self):
        text = (ROOT / "pyembed" / "prepare_py.py").read_text(encoding="utf-8")
        self.assertNotIn("D:\\\\bd2-re", text)
        self.assertNotIn('"2.41.13"', text)
        self.assertIn('ws["game_version"]', text)

    def test_make_patch_has_no_hardcoded_host_paths(self):
        text = (ROOT / "patcher" / "make_patch13.js").read_text(encoding="utf-8")
        self.assertNotIn("D:/bd2-re", text)
        self.assertNotIn("241013", text)
        proc = subprocess.run(["node", "--check", str(ROOT / "patcher" / "make_patch13.js")],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_cmd_build_dry_run_redacts_env(self):
        cfg = Config()
        cfg.data = copy.deepcopy(cfg.data)
        cfg.data["settings"]["ks_pass"] = "secret-ks"
        cfg.data["settings"]["key_pass"] = "secret-key"
        res = cmds_ops.cmd_build(cfg, skip_py_build=True, dry_run=True)
        self.assertTrue(res["ok"], res)
        plan = json.dumps(res["steps"])
        self.assertNotIn("secret-ks", plan)
        self.assertNotIn("secret-key", plan)
        sign = next(s for s in res["steps"] if s["name"] == "sign")
        self.assertIn("env:BD2_KS_PASS", sign["cmd"])
        self.assertIn("env:BD2_KEY_PASS", sign["cmd"])
        self.assertEqual(sign["env"]["BD2_KS_PASS"], "***")
        self.assertEqual(sign["env"]["BD2_BUILD_CONFIG"], res["build_config"])


class ReleaseDryRunTest(unittest.TestCase):
    def test_release_dry_run(self):
        cfg = Config()
        cfg.data = copy.deepcopy(cfg.data)
        with tempfile.TemporaryDirectory() as td:
            apk, _ = make_synthetic_apk(td)
            cfg.data["paths"]["out_apk"] = apk
            cfg.data["paths"]["release_dir"] = os.path.join(td, "releases")
            res = cmds_ops.cmd_release(cfg, tag="v9.9.9", repo="owner/repo")
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["dry_run"])
            self.assertEqual(res["sha256"], cmds_ops.sha256_file(apk))
            self.assertIn("upload", res["planned"])


if __name__ == "__main__":
    unittest.main()
