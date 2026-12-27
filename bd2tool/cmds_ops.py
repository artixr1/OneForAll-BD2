"""Operations commands: tables, base APK, build, install, release, APK verify, crash monitor."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import zipfile
from pathlib import Path

from .config import Config, REPO_ROOT
from .util import Adb, human_mb, read_json, run, sha256_bytes, sha256_file, write_json


def _tail(text: str, n: int = 2500) -> str:
    text = text or ""
    return text[-n:]


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------
def _jsonl_stats(path: Path) -> dict:
    return {"bytes": path.stat().st_size, "sha256": sha256_file(path)}


def cmd_tables_status(cfg: Config) -> dict:
    stage = Path(cfg.path("stage_tables"))
    export = Path(cfg.path("analysis_export"))
    out: dict = {"ok": True, "stage_tables": {}, "export": {}}
    if stage.is_dir():
        files = sorted(f for f in stage.iterdir() if f.is_file() and f.suffix == ".jsonl")
        out["stage_tables"] = {
            "path": str(stage), "count": len(files),
            "size_mb": human_mb(sum(f.stat().st_size for f in files)),
            "largest": [{"name": f.name, "mb": human_mb(f.stat().st_size)} for f in sorted(files, key=lambda x: -x.stat().st_size)[:8]],
        }
    else:
        out["stage_tables"] = {"path": str(stage), "exists": False, "count": 0}
        out["ok"] = False
    if export.is_dir():
        packs = sorted(d for d in export.iterdir() if d.is_dir() and d.name.startswith("pack") and d.name[4:].isdigit())
        n_files = 0
        size = 0
        for d in packs:
            for rt, _dirs, fs in os.walk(d):
                for f in fs:
                    if f.endswith(".jsonl"):
                        n_files += 1
                        size += os.path.getsize(os.path.join(rt, f))
        common_dir = export / "common"
        common_count = len(list(common_dir.glob("*.jsonl"))) if common_dir.is_dir() else 0
        out["export"] = {
            "path": str(export), "packs": len(packs), "pack_files": n_files,
            "pack_size_mb": human_mb(size), "common_tables": common_count,
            "other_dirs": sorted(d.name for d in export.iterdir() if d.is_dir() and not d.name.startswith("pack"))[:20],
        }
        # stage should mirror export/common
        if stage.is_dir() and common_dir.is_dir():
            exp_names = {f.name for f in common_dir.glob("*.jsonl")}
            stg_names = {f.name for f in stage.glob("*.jsonl")}
            out["common_sync"] = {
                "export_count": len(exp_names), "stage_count": len(stg_names),
                "missing_in_stage": sorted(exp_names - stg_names)[:20],
                "stale_in_stage": sorted(stg_names - exp_names)[:20],
            }
    else:
        out["export"] = {"path": str(export), "exists": False}
        out["ok"] = False
    stage_dir = Path(cfg.path("stage_dir"))
    out["staged_config"] = {
        "stage_exists": stage_dir.is_dir(),
        "server_config": (stage_dir / "server.json").is_file(),
        "live_ops": (stage_dir / "live_ops.json").is_file(),
        "seed_db": (stage_dir / "bd2.sqlite3").is_file(),
    }
    if out.get("common_sync"):
        cs = out["common_sync"]
        if cs["missing_in_stage"] or cs["stale_in_stage"]:
            out["ok"] = False
            out["hint"] = "Run `bd2 tables stage --apply` (wraps embedded-server/prepare_data.py) to refresh staged tables/config."
    return out


def cmd_tables_diff(cfg: Config, old_root: str, new_root: str, max_items: int = 100, count_rows: bool = False) -> dict:
    old_p, new_p = Path(old_root), Path(new_root)
    if not old_p.is_dir() or not new_p.is_dir():
        return {"ok": False, "error": "both old_root and new_root must be directories"}

    def scan(root: Path) -> dict[str, Path]:
        return {str(p.relative_to(root)).replace("\\", "/"): p for p in root.rglob("*.jsonl")}

    old_map, new_map = scan(old_p), scan(new_p)
    added = sorted(set(new_map) - set(old_map))
    removed = sorted(set(old_map) - set(new_map))
    changed = []
    same = 0
    for rel in sorted(set(old_map) & set(new_map)):
        a, b = old_map[rel], new_map[rel]
        if a.stat().st_size == b.stat().st_size and sha256_file(a) == sha256_file(b):
            same += 1
            continue
        item = {"path": rel, "old_bytes": a.stat().st_size, "new_bytes": b.stat().st_size,
                "old_sha256": sha256_file(a), "new_sha256": sha256_file(b)}
        if count_rows:
            try:
                item["old_rows"] = sum(1 for _ in open(a, "rb"))
                item["new_rows"] = sum(1 for _ in open(b, "rb"))
            except Exception:  # noqa: BLE001
                pass
        changed.append(item)
    return {
        "ok": True, "old_root": str(old_p), "new_root": str(new_p),
        "counts": {"old_tables": len(old_map), "new_tables": len(new_map), "added": len(added),
                   "removed": len(removed), "changed": len(changed), "unchanged": same},
        "added": added[:max_items], "removed": removed[:max_items], "changed": changed[:max_items],
        "truncated": len(added) > max_items or len(removed) > max_items or len(changed) > max_items,
    }


def cmd_tables_stage(cfg: Config, apply: bool = False) -> dict:
    script = cfg.path("embed_data_script")
    if not os.path.exists(script):
        return {"ok": False, "error": f"staging script not found: {script}"}
    cmd = [cfg.path("runtime_python"), script]
    if not apply:
        return {"ok": True, "dry_run": True, "command": cmd,
                "note": "Rebuilds embedded-server/stage (tables/config/seed db) from current server source + export/common."}
    res = run(cmd, timeout=600)
    return {"ok": bool(res.get("ok")), "dry_run": False, "command": cmd, "rc": res.get("rc"),
            "stdout": _tail(res.get("stdout", "")), "stderr": _tail(res.get("stderr", ""))}


# --------------------------------------------------------------------------
# Base APK
# --------------------------------------------------------------------------
def cmd_base_check(cfg: Config, base_built_path: str | None = None) -> dict:
    base_built = base_built_path or cfg.path("base_built_apk")
    official_base = cfg.path("base_apk")
    if not os.path.exists(base_built):
        return {"ok": False, "error": f"base-built APK not found: {base_built}"}
    if not os.path.exists(official_base):
        return {"ok": False, "error": f"official base APK not found: {official_base}"}
    report: dict = {"ok": True, "base_built": base_built, "official_base": official_base}
    with zipfile.ZipFile(base_built) as bz, zipfile.ZipFile(official_base) as oz:
        bn = {i.filename: i for i in bz.infolist() if not i.filename.endswith("/")}
        on = {i.filename: i for i in oz.infolist() if not i.filename.endswith("/")}
        # apktool/aapt2 drops -vN qualifiers when rebuilding resources, so res/ entry names
        # legitimately differ between official base and base-built. Compare non-res entries strictly.
        def _stable(n):
            return not (n.startswith("META-INF/") or n.startswith("res/"))

        missing = sorted(n for n in set(on) - set(bn) if _stable(n))
        extra = sorted(n for n in set(bn) - set(on) if _stable(n))
        res_missing = sorted(n for n in set(on) - set(bn) if n.startswith("res/"))
        res_extra = sorted(n for n in set(bn) - set(on) if n.startswith("res/"))
        report["missing_from_built"] = missing[:40]
        report["missing_count"] = len(missing)
        report["extra_in_built"] = extra[:40]
        report["extra_count"] = len(extra)
        report["res_counts"] = {"built": sum(1 for n in bn if n.startswith("res/")),
                                "official": sum(1 for n in on if n.startswith("res/")),
                                "renamed_or_qualifier_diff": len(res_missing) + len(res_extra)}
        dex = {}
        for n in ("AndroidManifest.xml", "resources.arsc", "classes.dex", "classes2.dex", "classes3.dex"):
            info = bn.get(n)
            if not info:
                dex[n] = {"present": False}
            else:
                h = hashlib.sha256()
                with bz.open(n) as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                same = None
                if n in on:
                    ho = hashlib.sha256()
                    with oz.open(n) as f:
                        for chunk in iter(lambda: f.read(1 << 20), b""):
                            ho.update(chunk)
                    same = h.hexdigest() == ho.hexdigest()
                dex[n] = {"present": True, "size": info.file_size, "sha_matches_official": same}
        report["entries"] = dex
        report["boot_activity_in_manifest"] = False
        try:
            man = bz.read("AndroidManifest.xml")
            report["boot_activity_in_manifest"] = b"dev.bd2patch.BootstrapActivity" in man or b"BootstrapActivity" in man
            # binary XML stores strings in UTF-16 or UTF-8; check both
            if not report["boot_activity_in_manifest"]:
                report["boot_activity_in_manifest"] = "BootstrapActivity".encode("utf-16le") in man
        except Exception:  # noqa: BLE001
            pass
        report["dex_missing"] = [n for n in ("AndroidManifest.xml", "resources.arsc", "classes.dex") if not bn.get(n)]
    report["ok"] = not report["missing_count"] and not report["dex_missing"] and report["boot_activity_in_manifest"]
    if report["res_counts"]["renamed_or_qualifier_diff"]:
        report["notes"] = [f"{report['res_counts']['renamed_or_qualifier_diff']} res/ entry name differences are expected from aapt2 qualifier normalization"]
    if report["missing_count"]:
        report["warnings"] = [f"{report['missing_count']} non-res official entries missing from base-built APK"]
    if not report["boot_activity_in_manifest"]:
        report["warnings"] = report.get("warnings", []) + ["BootstrapActivity not found in binary AndroidManifest.xml (string scan); verify manifest patch"]
    return report


def cmd_base_rebuild(cfg: Config, apply: bool = False) -> dict:
    java = os.path.join(cfg.path("java_home"), "bin", "java.exe")
    apktool = cfg.path("apktool")
    official_base = cfg.path("base_apk")
    dec_dir = cfg.path("dec_base_dir")
    out_apk = cfg.path("base_built_apk")
    patcher = cfg.path("manifest_patcher")
    steps = [
        {"name": "decode", "cmd": [java, "-jar", apktool, "d", "-f", "-o", dec_dir, official_base]},
        {"name": "patch_manifest", "cmd": [cfg.path("runtime_python"), patcher]},
        {"name": "build", "cmd": [java, "-jar", apktool, "b", "-o", out_apk, dec_dir]},
    ]
    for s in steps:
        if not os.path.exists(s["cmd"][0]) and os.path.isabs(s["cmd"][0]):
            return {"ok": False, "error": f"missing executable for {s['name']}: {s['cmd'][0]}"}
    if not apply:
        return {"ok": True, "dry_run": True, "steps": steps,
                "note": "Uses workspace apktool + patch_manifest13.py; version-specific manifest patch. Verify with `bd2 base check` afterwards."}
    results = []
    for s in steps:
        res = run(s["cmd"], timeout=600)
        results.append({"name": s["name"], "rc": res.get("rc"), "ok": res.get("ok"),
                        "stdout": _tail(res.get("stdout", ""), 1200), "stderr": _tail(res.get("stderr", ""), 1200)})
        if not res.get("ok"):
            return {"ok": False, "dry_run": False, "failed_step": s["name"], "steps": results}
    return {"ok": True, "dry_run": False, "steps": results, "out": out_apk}


# --------------------------------------------------------------------------
# APK verification
# --------------------------------------------------------------------------
def verify_apk(cfg: Config, apk_path: str | None = None) -> dict:
    apk = apk_path or cfg.path("out_apk")
    if not os.path.exists(apk):
        return {"ok": False, "error": f"APK not found: {apk}"}

    def sha_zip(z: zipfile.ZipFile, name: str) -> str:
        h = hashlib.sha256()
        with z.open(name) as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    out: dict = {"ok": True, "apk": apk, "bytes": os.path.getsize(apk), "sha256": sha256_file(apk)}
    try:
        with zipfile.ZipFile(apk) as z:
            names = set(z.namelist())
            out["entries"] = len(names)
            bad = z.testzip()
            out["testzip_ok"] = bad is None
            if bad is not None:
                out["ok"] = False
                out["testzip_bad_entry"] = bad
            m = json.loads(z.read("assets/bd2patch/manifest.json").decode("utf-8"))
            out["manifest"] = {"package": m.get("package"), "version_code": m.get("version_code"),
                               "version_name": (m.get("profile") or {}).get("version_name"),
                               "server_url": m.get("server_url"), "patch_version": m.get("patch_version")}
            libs = []
            lib_sha = {}
            for e in m.get("library_files", []):
                n = "lib/arm64-v8a/" + e["name"]
                if n not in names:
                    libs.append({"name": e["name"], "ok": False, "reason": "missing"})
                    continue
                got = sha_zip(z, n)
                lib_sha[e["name"]] = got
                ok = got == e["sha256"]
                if e["name"] == "libbd2patch.script.so":
                    ok = True  # manifest hash is finalized after script write; checked against script file below separately
                    # manifest may hold final hash; check both ways
                    ok = got == e["sha256"]
                libs.append({"name": e["name"], "ok": ok, **({} if ok else {"expected": e["sha256"], "actual": got})})
            out["library_files"] = libs
            meta_ok = sha_zip(z, "assets/bin/Data/Managed/Metadata/global-metadata.dat") == m.get("metadata_sha256")
            out["metadata_sha256_ok"] = meta_ok
            dex_ok = sha_zip(z, "classes4.dex") == (m.get("bootstrap_dex") or {}).get("sha256")
            out["bootstrap_dex_ok"] = dex_ok
            prof = m.get("profile") or {}
            out["profile"] = {"id": prof.get("id"), "native_sha256_ok": prof.get("native_sha256") == lib_sha.get("libil2cpp.so"),
                              "metadata_sha256_ok": prof.get("metadata_sha256") == m.get("metadata_sha256"),
                              "required_features": prof.get("required_features"),
                              "methods": len(prof.get("methods", {})), "guards": len(prof.get("native_guards", []))}
            # script header config
            script = z.read("lib/arm64-v8a/libbd2patch.script.so").decode("utf-8", errors="replace")
            first = script.split("\n", 1)[0]
            prefix = "globalThis.BD2_CONFIG = "
            if first.startswith(prefix):
                cfg_obj = json.loads(first[len(prefix):].rstrip(";"))
                sp = cfg_obj.get("profile") or {}
                out["script"] = {"package": cfg_obj.get("package"), "version_code": cfg_obj.get("version_code"),
                                 "server_url": cfg_obj.get("server_url"),
                                 "profile_id": sp.get("id"), "methods": len(sp.get("methods", {})),
                                 "guards": len(sp.get("native_guards", [])),
                                 "sha_matches_manifest": any(l["name"] == "libbd2patch.script.so" and l["ok"] for l in libs)}
                out["script"]["contains_dummy_filter_guard"] = "getEventListBytes" in script
                out["script"]["contains_async_purchase"] = "Il2Cpp.mainThread.schedule" in script
                out["script"]["contains_archive_unlock"] = "BD2Archive" in script
            else:
                out["script"] = {"error": "unexpected script header"}
                out["ok"] = False
            checks = [all(l["ok"] for l in libs), meta_ok, dex_ok, out["profile"]["native_sha256_ok"],
                      out["profile"]["metadata_sha256_ok"], out["script"].get("sha_matches_manifest", False)]
            if not all(checks):
                out["ok"] = False
            expected_vc = cfg.version_code()
            if m.get("version_code") != expected_vc:
                out["warning"] = f"manifest version_code {m.get('version_code')} != configured {expected_vc}"
    except KeyError as exc:
        out["ok"] = False
        out["error"] = f"missing entry: {exc}"
    except Exception as exc:  # noqa: BLE001
        out["ok"] = False
        out["error"] = str(exc)
    return out


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------
def cmd_build(cfg: Config, base_url: str | None = None, out_apk: str | None = None, skip_py_build: bool = False,
              install: bool = False, dry_run: bool = False, step_timeout: int = 900) -> dict:
    base_url = base_url or cfg.setting("server_url", "http://127.0.0.1:15055")
    out_apk = out_apk or cfg.path("out_apk")
    build_dir = cfg.path("build_dir")
    rt_py = cfg.path("runtime_python")
    java_home = cfg.path("java_home")
    env_gradle = {"JAVA_HOME": java_home, "ANDROID_HOME": cfg.path("android_home"), "ANDROID_SDK_ROOT": cfg.path("android_home")}
    env_sign = {"JAVA_HOME": java_home}

    steps = [
        {"name": "make_patch", "cmd": [cfg.path("node"), cfg.path("make_patch"), base_url, build_dir], "cwd": None, "env": None},
    ]
    if not skip_py_build:
        steps += [
            {"name": "prepare_py", "cmd": [rt_py, cfg.path("prepare_py")], "cwd": None, "env": None},
            {"name": "pyembed_gradle", "cmd": [cfg.path("gradle"), "--no-daemon", "--console=plain", "assembleDebug"],
             "cwd": cfg.path("pyembed_project"), "env": env_gradle},
        ]
    steps += [
        {"name": "merge_apk", "cmd": [rt_py, cfg.path("merge_apk"), cfg.path("base_built_apk"), cfg.path("pyembed_apk"),
                                      os.path.join(build_dir, "merged-unsigned.apk")], "cwd": None, "env": None},
        {"name": "zipalign", "cmd": [cfg.path("zipalign"), "-p", "-f", "4", os.path.join(build_dir, "merged-unsigned.apk"),
                                     os.path.join(build_dir, "merged-aligned.apk")], "cwd": None, "env": None},
        {"name": "sign", "cmd": [cfg.path("apksigner"), "sign", "--ks", cfg.path("keystore"),
                                 "--ks-key-alias", str(cfg.setting("key_alias", "bd2local")),
                                 "--ks-pass", "pass:" + str(cfg.setting("ks_pass") or ""),
                                 "--key-pass", "pass:" + str(cfg.setting("key_pass") or ""),
                                 "--v1-signing-enabled", "false", "--v2-signing-enabled", "true", "--v3-signing-enabled", "true",
                                 "--out", out_apk, os.path.join(build_dir, "merged-aligned.apk")], "cwd": None, "env": env_sign},
    ]
    if install:
        steps.append({"name": "install", "cmd": [cfg.path("adb"), "install", "-r", out_apk], "cwd": None, "env": None})

    missing = []
    for key in ("make_patch", "merge_apk", "base_built_apk", "zipalign", "apksigner", "keystore", "gradle"):
        if not os.path.exists(cfg.path(key)):
            missing.append(f"{key}={cfg.path(key)}")
    if not os.path.exists(cfg.path("pyembed_apk")) and not skip_py_build:
        # pyembed apk is produced by gradle; not a blocker before running
        pass
    if not cfg.setting("ks_pass") or not cfg.setting("key_pass"):
        missing.append("signing credentials (set BD2_KS_PASS/BD2_KEY_PASS or settings in bd2tool/workspace.local.json)")
    if missing:
        return {"ok": False, "error": "build prerequisites missing", "missing": missing}
    if dry_run:
        return {
            "ok": True, "dry_run": True, "base_url": base_url, "out_apk": out_apk,
            "steps": [{"name": s["name"], "cmd": [c if "pass:" not in str(c) else "pass:***" for c in s["cmd"]], "cwd": s["cwd"]} for s in steps],
        }
    results = []
    t0 = time.time()
    for s in steps:
        res = run(s["cmd"], timeout=step_timeout, cwd=s["cwd"], env=s["env"])
        results.append({"name": s["name"], "ok": res.get("ok"), "rc": res.get("rc"), "duration_ms": res.get("duration_ms"),
                        "stdout": _tail(res.get("stdout", "")), "stderr": _tail(res.get("stderr", ""))})
        if not res.get("ok"):
            return {"ok": False, "failed_step": s["name"], "steps": results, "total_ms": int((time.time() - t0) * 1000)}
    out = {"ok": True, "steps": results, "out_apk": out_apk, "total_ms": int((time.time() - t0) * 1000)}
    if os.path.exists(out_apk):
        out["apk_bytes"] = os.path.getsize(out_apk)
        out["apk_sha256"] = sha256_file(out_apk)
    return out


def cmd_install(cfg: Config, apk_path: str | None = None, launch: bool = False, timeout: int = 300) -> dict:
    apk = apk_path or cfg.path("out_apk")
    if not os.path.exists(apk):
        return {"ok": False, "error": f"APK not found: {apk}"}
    adb = Adb(cfg)
    res = run([cfg.path("adb")] + (["-s", adb.serial] if adb.serial else []) + ["install", "-r", apk], timeout=timeout)
    out = {"ok": bool(res.get("ok")), "rc": res.get("rc"), "stdout": _tail(res.get("stdout", ""), 1500),
           "stderr": _tail(res.get("stderr", ""), 1500), "apk": apk}
    if out["ok"]:
        info = adb.package_info()
        time.sleep(1)
        out["package"] = info
        if launch:
            m = adb.shell("monkey", "-p", cfg.package(), "-c", "android.intent.category.LAUNCHER", "1", timeout=20)
            out["launch"] = {"ok": bool(m.get("ok")), "stdout": _tail(m.get("stdout", ""), 500), "stderr": _tail(m.get("stderr", ""), 500)}
            for _ in range(10):
                time.sleep(1)
                pid = adb.pidof()
                if pid:
                    break
            out["pid"] = adb.pidof()
            if out["launch"]["ok"] and not out["pid"]:
                out["launch"]["ok"] = False
                out["launch"]["note"] = "monkey returned success but no pid yet (app may still be starting)"
    return out


def _repo_slug(cfg: Config) -> str | None:
    res = run(["git", "remote", "get-url", "origin"], cwd=str(REPO_ROOT), timeout=15)
    url = (res.get("stdout") or "").strip()
    if not url:
        return None
    if url.startswith("git@"):
        # git@github.com:owner/repo.git
        tail = url.split(":", 1)[-1]
    else:
        tail = url.replace("https://github.com/", "").replace("http://github.com/", "")
    tail = tail.removesuffix(".git").strip("/")
    return tail if "/" in tail else None


def cmd_release(cfg: Config, tag: str | None = None, apk_path: str | None = None, notes_path: str | None = None,
                title: str | None = None, publish: bool = False, repo: str | None = None) -> dict:
    version = cfg.version()
    tag = tag or f"v{version}"
    apk = apk_path or cfg.path("out_apk")
    notes = notes_path or str(REPO_ROOT / "docs" / f"RELEASE_NOTES_{tag}.md")
    title = title or f"OneForAll BD2 {tag}"
    if not os.path.exists(apk):
        return {"ok": False, "error": f"APK not found: {apk}"}
    verify = verify_apk(cfg, apk)
    if not verify.get("ok"):
        return {"ok": False, "error": "APK verification failed; refusing to release", "verify": verify}
    release_dir = Path(cfg.path("release_dir"))
    asset = release_dir / f"OneForAll-BD2-{tag}.apk"
    repo = repo or _repo_slug(cfg)
    notes_generated = False
    if not os.path.exists(notes):
        notes_generated = True
        if not publish:
            notes_text = (f"# OneForAll BD2 {tag}\n\n## Highlights\n\n- TODO\n\n## Artifact\n\n"
                          f"- File: `{asset.name}`\n- Size: {os.path.getsize(apk)} bytes\n- SHA-256: `{verify['sha256']}`\n")
        else:
            return {"ok": False, "error": f"release notes not found: {notes}", "hint": "Create the notes file or pass --notes."}
    out: dict = {
        "ok": True, "dry_run": not publish, "tag": tag, "title": title, "repo": repo, "apk": apk,
        "asset": str(asset), "bytes": os.path.getsize(apk), "sha256": verify["sha256"],
        "notes": notes, "notes_generated_preview": notes_generated, "verify": verify,
    }
    if not publish:
        out["planned"] = {
            "copy": [apk, str(asset)],
            "gh": ["gh", "release", "create", tag, str(asset), "--repo", repo or "<owner/repo>", "--title", title,
                   "--notes-file", notes, "--target", "main"],
        }
        out["hint"] = "Pass --publish to copy the APK to releases/ and create the GitHub release."
        return out
    if not repo:
        return {"ok": False, "error": "cannot determine GitHub repo from git remote; pass --repo owner/name"}
    release_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(apk, asset)
    out["asset_sha256"] = sha256_file(asset)
    gh = shutil.which("gh") or "gh"
    res = run([gh, "release", "create", tag, str(asset), "--repo", repo, "--title", title, "--notes-file", notes, "--target", "main"],
              timeout=1800)
    out["gh"] = {"ok": bool(res.get("ok")), "rc": res.get("rc"), "stdout": _tail(res.get("stdout", ""), 1500),
                 "stderr": _tail(res.get("stderr", ""), 1500)}
    out["ok"] = bool(res.get("ok"))
    if out["ok"]:
        view = run([gh, "release", "view", tag, "--repo", repo, "--json", "url,tagName,isDraft,isPrerelease,assets"], timeout=60)
        if view.get("ok"):
            try:
                out["release"] = json.loads(view.get("stdout", "{}"))
            except Exception:  # noqa: BLE001
                out["release_raw"] = view.get("stdout", "")
    return out


# --------------------------------------------------------------------------
# Crash monitor
# --------------------------------------------------------------------------
HARD_PATTERNS = r"FATAL EXCEPTION|Abort message|signal \d+ \(SIG|Assert&Exception|python\.stderr|Traceback|WIN DEATH|has died|ANR in com\.neowizgames|APP PID CHANGED|DROPBOX .*browndust2|APP PROCESS GONE"


def cmd_monitor(cfg: Config, minutes: int = 9, extra_args: list[str] | None = None) -> dict:
    script = cfg.path("crash_monitor")
    events_file = cfg.path("crash_events")
    if not os.path.exists(script):
        return {"ok": False, "error": f"crash monitor script not found: {script}"}
    before_lines = 0
    if os.path.exists(events_file):
        with open(events_file, "rb") as f:
            before_lines = sum(1 for _ in f)
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, "-DurationMinutes", str(minutes)]
    if extra_args:
        cmd += extra_args
    res = run(cmd, timeout=minutes * 60 + 90)
    new_lines = []
    if os.path.exists(events_file):
        with open(events_file, encoding="utf-8-sig", errors="replace") as f:
            lines = f.read().splitlines()
        new_lines = lines[before_lines:]
    import re as _re
    hard = [ln for ln in new_lines if _re.search(HARD_PATTERNS, ln)]
    exits = Adb(cfg).exit_info(cfg.package(), limit=5) if "adb" in cfg.data.get("paths", {}) else []
    return {
        "ok": bool(res.get("ok")) and not hard,
        "duration_minutes": minutes, "rc": res.get("rc"),
        "hard_event_count": len(hard), "hard_events": hard[:30],
        "event_lines": len(new_lines), "events": new_lines[-80:],
        "stdout": _tail(res.get("stdout", ""), 1500), "stderr": _tail(res.get("stderr", ""), 1500),
        "events_file": events_file,
        "recent_exits": exits,
    }
