"""Update-pipeline commands: profile verify, preflight compatibility check, deterministic remap."""
from __future__ import annotations

import copy
import os
import re

from .config import Config
from .dump import (
    Dump,
    dump_param_type,
    normalize_type,
    obf_skeleton,
    param_type_norm,
    simple_type,
    type_full_name,
)
from .elf import Elf, ElfError
from .hooks import load_registry, make_patch_expected_fields
from .util import read_json, sha256_file, write_json

_OBF_RUNS = re.compile(r"[^\x20-\x7e]+")


def _obf_runs(s: str) -> list[str]:
    return _OBF_RUNS.findall(s or "")


def old_style_param(old_param: str, dump_param: str) -> str | None:
    """Transfer old profile parameter formatting to a new dump parameter, swapping obf runs."""
    d = dump_param_type(dump_param)
    new_runs = _obf_runs(d)
    old_runs = _obf_runs(old_param)
    if len(new_runs) != len(old_runs):
        return None
    it = iter(new_runs)
    return _OBF_RUNS.sub(lambda _m: next(it), old_param)


def _profile_param_skeleton(p: str) -> str:
    return obf_skeleton(simple_type(p))


def _dump_param_skeleton(p: str) -> str:
    return obf_skeleton(simple_type(dump_param_type(p)))


# --------------------------------------------------------------------------
# Profile verify (current version)
# --------------------------------------------------------------------------
def cmd_profile_verify(cfg: Config, profile_path: str | None = None, dump_path: str | None = None,
                       elf_path: str | None = None) -> dict:
    prof_path = profile_path or cfg.path("profile")
    dump_file = dump_path or cfg.path("dump_json")
    elf_file = elf_path or cfg.path("libil2cpp")
    try:
        profile = read_json(prof_path)
        dump = Dump(dump_file)
        elf = Elf(elf_file)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"load failed: {exc}"}

    methods_out = []
    ok_methods = 0
    for key, spec in profile.get("methods", {}).items():
        item = {"key": key, "class": spec.get("class"), "name": spec.get("name"), "rva": spec.get("rva"), "status": "FAIL"}
        t = dump.type_by_name(spec.get("class", ""))
        if t is None:
            # tolerate stale namespace paths when the old RVA still points at a matching method (OpenB)
            br = dump.by_rva(int(spec.get("rva", 0)))
            if br is not None:
                bt, bm = br
                if (bm.get("name") == spec.get("name") and bool(bm.get("static")) == bool(spec.get("static"))
                        and dump.find_methods(bt, name=spec.get("name"), params=spec.get("parameters"),
                                              static=spec.get("static"))):
                    t = bt
                    item["class_name_mismatch"] = dump.full_name(bt)
        if t is None:
            item["reason"] = "class_not_found"
            methods_out.append(item)
            continue
        hits = dump.find_methods(t, name=spec.get("name"), params=spec.get("parameters"),
                                 static=spec.get("static"))
        exact = [m for m in hits if m.get("rva") == spec.get("rva")]
        if len(exact) != 1:
            item["reason"] = f"method_lookup_failed (matches={len(exact)}, by_sig={len(hits)})"
            item["candidates"] = [{"rva": m.get("rva"), "name": m.get("name")} for m in hits[:4]]
            methods_out.append(item)
            continue
        m = exact[0]
        eb = elf.read_hex_at(int(m["rva"]), len(spec.get("entry_bytes", "")))
        if eb != spec.get("entry_bytes", "").lower():
            item["reason"] = "entry_bytes_mismatch"
            item["expected"] = spec.get("entry_bytes")
            item["actual"] = eb
            methods_out.append(item)
            continue
        item["status"] = "OK"
        item["name"] = m.get("name")
        ok_methods += 1
        methods_out.append(item)

    guards_out = []
    ok_guards = 0
    for g in profile.get("native_guards", []):
        got = elf.read_hex_at(int(g["rva"]), len(g.get("bytes", "")))
        ok = got == g.get("bytes", "").lower()
        guards_out.append({"label": g.get("label"), "rva": g.get("rva"), "status": "OK" if ok else "FAIL",
                           **({} if ok else {"expected": g.get("bytes"), "actual": got})})
        if ok:
            ok_guards += 1

    # auxiliary profile structures (field deck, ruler, price, purchase result)
    aux: dict[str, dict] = {}
    fd = profile.get("field_deck_readiness")
    if isinstance(fd, dict):
        cache = fd.get("cache") or {}
        cache_t = dump.type_by_name(cache.get("class", "")) if cache else None
        cache_field_ok = False
        if cache_t is not None:
            cache_field_ok = any((f.get("raw") or "").rstrip(";").endswith(" " + str(cache.get("field")) + ";") or
                                 (" " + str(cache.get("field")) + ";") in (f.get("raw") or "")
                                 for f in cache_t.get("fields", []))
        aux["field_deck_cache"] = {"ok": bool(cache_t) and cache_field_ok, "class_exists": bool(cache_t), "field_exists": cache_field_ok}
        iters = []
        for it in fd.get("iterators", []):
            mth = it.get("method") or {}
            bt = dump.by_rva(int(mth.get("rva", 0)))
            ok = False
            if bt:
                t, m = bt
                eb = elf.read_hex_at(int(m["rva"]), len(mth.get("entry_bytes", "")))
                ok = (m.get("name") == mth.get("name") and dump.full_name(t) == mth.get("class")
                      and eb == mth.get("entry_bytes", "").lower())
            iters.append({"class": mth.get("class"), "rva": mth.get("rva"), "ok": ok})
        aux["field_deck_iterators"] = {"ok": all(i["ok"] for i in iters) if iters else True, "items": iters}
    ruler = profile.get("ruler") or {}
    if ruler:
        rt = dump.type_by_name(ruler.get("class", ""))
        ok = bool(rt) and any((" " + str(ruler.get("price_field")) + ";") in (f.get("raw") or "") for f in rt.get("fields", []))
        aux["ruler"] = {"ok": ok, "class_exists": bool(rt)}
    price = profile.get("price") or {}
    if price:
        pt = dump.type_by_name(price.get("class", ""))
        ok = bool(pt) and any(m.get("name") == price.get("initialize") and len(m.get("params", [])) == 0 for m in pt.get("methods", []))
        aux["price"] = {"ok": ok, "class_exists": bool(pt)}
    prc = profile.get("purchase_result_class")
    if prc:
        aux["purchase_result_class"] = {"ok": dump.type_by_name(prc) is not None}

    failed_methods = [m for m in methods_out if m["status"] != "OK"]
    failed_guards = [g for g in guards_out if g["status"] != "OK"]
    aux_failed = [k for k, v in aux.items() if not v.get("ok")]
    ok = not failed_methods and not failed_guards and not aux_failed
    return {
        "ok": ok,
        "profile": prof_path,
        "profile_id": profile.get("id"),
        "dump": dump_file,
        "elf": elf_file,
        "methods": {"ok": ok_methods, "total": len(methods_out), "failed": failed_methods},
        "guards": {"ok": ok_guards, "total": len(guards_out), "failed": failed_guards},
        "aux": aux,
        "aux_failed": aux_failed,
    }


# --------------------------------------------------------------------------
# Resolver (used by preflight + remap)
# --------------------------------------------------------------------------
class Resolver:
    def __init__(self, old_dump: Dump | None, old_elf: Elf | None, new_dump: Dump, new_elf: Elf, window: int = 400):
        self.old_dump = old_dump
        self.old_elf = old_elf
        self.new_dump = new_dump
        self.new_elf = new_elf
        self.window = window

    def _old_method_at(self, spec: dict):
        if not self.old_dump:
            return None, None
        old_t = self.old_dump.type_by_name(spec.get("class", ""))
        if old_t is None:
            # tolerate stale namespace paths: the old RVA is authoritative if a matching method sits there
            br = self.old_dump.by_rva(int(spec.get("rva", 0)))
            if br is not None:
                bt, bm = br
                if (bm.get("name") == spec.get("name") and bool(bm.get("static")) == bool(spec.get("static"))
                        and self.old_dump.find_methods(bt, name=spec.get("name"), params=spec.get("parameters"),
                                                       static=spec.get("static"))):
                    return bt, bm
            return None, None
        hits = self.old_dump.find_methods(old_t, name=spec.get("name"), params=spec.get("parameters"),
                                          static=spec.get("static"))
        old_m = next((m for m in hits if m.get("rva") == spec.get("rva")), None)
        if old_m is None:
            br = self.old_dump.by_rva(int(spec.get("rva", 0)))
            if br and br[0] is old_t:
                old_m = br[1]
        return old_t, old_m

    def _target_types(self, spec: dict, old_t) -> list[tuple[dict, float]]:
        cands: list[tuple[dict, float]] = []
        exact = self.new_dump.type_by_name(spec.get("class", ""))
        if exact is not None:
            cands.append((exact, 1e9))
        else:
            # Tolerate a stale namespace path: accept the type at the old RVA only when the
            # method there still matches name/static/parameter skeleton (e.g. NeonHttp/Data).
            try:
                br = self.new_dump.by_rva(int(spec.get("rva", 0)))
            except Exception:  # noqa: BLE001
                br = None
            if br is not None:
                bt, bm = br
                spec_skel = tuple(_profile_param_skeleton(p) for p in spec.get("parameters") or [])
                if (bm.get("name") == spec.get("name") and bool(bm.get("static")) == bool(spec.get("static"))
                        and tuple(_dump_param_skeleton(p) for p in bm.get("params", [])) == spec_skel):
                    cands.append((bt, 1e8))
        if old_t is not None and self.old_dump is not None:
            for t in self.new_dump.find_type_candidates(self.old_dump, old_t, window=self.window, top=5):
                if any(t is c[0] for c in cands):
                    continue
                cands.append((t, self.new_dump.type_score(old_t, t)))
        return cands

    def remap_method(self, spec: dict) -> dict:
        old_t, old_m = self._old_method_at(spec)
        old_name_obf = bool(_obf_runs(spec.get("name", "")))
        old_ret = old_m.get("ret") if old_m else None
        old_idx = self.old_dump.method_index_in_type(old_t, old_m) if (old_t is not None and old_m is not None) else -1
        want_n = len(spec.get("parameters") or [])
        want_skel = tuple(_profile_param_skeleton(p) for p in spec.get("parameters") or [])
        eb_len = len(spec.get("entry_bytes", ""))
        entry_old = spec.get("entry_bytes", "").lower()

        # Type-first resolution (mirrors align.js): pick the top-ranked target type that has
        # matching methods, then resolve overloads within that type by name/bytes/index proximity.
        # This prevents compiler-generated sibling types with identical prologues from stealing a match.
        chosen_type = None
        chosen_tscore = 0.0
        chosen_cands: list[dict] = []
        for rank, (t, tscore) in enumerate(self._target_types(spec, old_t)):
            exact_type = tscore >= 1e8
            in_type = []
            for mi, m in enumerate(t.get("methods", [])):
                if bool(m.get("static")) != bool(spec.get("static")):
                    continue
                if len(m.get("params", [])) != want_n:
                    continue
                if tuple(_dump_param_skeleton(p) for p in m.get("params", [])) != want_skel:
                    continue
                if old_ret and obf_skeleton(simple_type(m.get("ret", ""))) != obf_skeleton(simple_type(old_ret)):
                    continue
                name_eq = m.get("name") == spec.get("name")
                if not old_name_obf and not name_eq:
                    continue
                rva = m.get("rva")
                if not rva:
                    continue
                eb_new = self.new_elf.read_hex_at(int(rva), eb_len) if eb_len else ""
                bytes_match = eb_new == entry_old
                param_ok = all(old_style_param(op, np) is not None for op, np in zip(spec.get("parameters") or [], m.get("params", [])))
                score = 0.0
                if bytes_match:
                    score += 30
                if name_eq:
                    score += 20
                if int(rva) == int(spec.get("rva", -1)):
                    score += 15
                if old_idx >= 0:
                    score -= abs(mi - old_idx) * 0.5
                if not param_ok:
                    score -= 10
                in_type.append({
                    "t": t, "m": m, "mi": mi, "rva": int(rva), "bytes": eb_new, "bytes_match": bytes_match,
                    "name_eq": name_eq, "param_ok": param_ok, "exact_type": exact_type, "score": score,
                    "tscore": tscore, "type_rank": rank,
                })
            if in_type:
                in_type.sort(key=lambda c: -c["score"])
                chosen_type, chosen_tscore, chosen_cands = t, tscore, in_type
                break

        if not chosen_cands:
            return {"status": "UNKNOWN", "reason": "no_signature_match", "method": None}
        best = chosen_cands[0]
        runner = chosen_cands[1] if len(chosen_cands) > 1 else None
        margin = best["score"] - (runner["score"] if runner else 0.0)
        confident = True
        if runner is not None:
            if best["bytes_match"]:
                need_margin = 0.25
            elif best["exact_type"] or old_idx >= 0:
                need_margin = 1.0
            else:
                need_margin = 5.0
            if margin < need_margin:
                confident = False
        if not best["bytes_match"] and not (best["exact_type"] or old_idx >= 0):
            # no positional evidence and prologue changed: fail closed
            confident = False
        # obfuscated type name + changed prologue: accept only when the top type has a single candidate
        if not best["bytes_match"] and not best["exact_type"] and len(chosen_cands) != 1 and old_idx < 0:
            confident = False
        if not confident:
            return {"status": "UNKNOWN", "reason": "ambiguous_candidates", "method": None,
                    "candidates": len(chosen_cands),
                    "top": {"rva": best["rva"], "bytes_match": best["bytes_match"],
                            "score": round(best["score"], 2),
                            "runner_score": round(runner["score"], 2) if runner else None}}
        if not best["param_ok"]:
            return {"status": "CHANGED", "reason": "parameter_style_runs_changed", "method": None,
                    "top": {"rva": best["rva"], "bytes_match": best["bytes_match"]}}

        t, m = best["t"], best["m"]
        params_new = [old_style_param(op, np) for op, np in zip(spec.get("parameters") or [], m.get("params", []))]
        new_spec = dict(spec)
        new_spec.update({
            "class": self.new_dump.full_name(t),
            "name": m.get("name"),
            "parameters": params_new,
            "static": bool(m.get("static")),
            "rva": best["rva"],
            "entry_bytes": best["bytes"] if eb_len else spec.get("entry_bytes", ""),
        })
        rva_changed = best["rva"] != int(spec.get("rva", -1))
        bytes_changed = not best["bytes_match"]
        if not rva_changed and not bytes_changed:
            status, reason = "OK", "unchanged"
        elif bytes_changed:
            status, reason = "REMAP", ("rva_and_entry_bytes_changed" if rva_changed else "entry_bytes_changed")
        else:
            status, reason = "REMAP", "rva_moved"
        return {"status": status, "reason": reason, "method": new_spec, "bytes_match": best["bytes_match"],
                "bytes_changed": bytes_changed, "rva_changed": rva_changed}


def _enclosing_old_method(old_dump: Dump, rva: int, max_delta: int = 0x8000):
    """Find the old method whose body most likely contains `rva` (nearest preceding rva)."""
    best_t, best_m, best_rva = None, None, -1
    for t in old_dump.types:
        for m in t.get("methods", []):
            r = m.get("rva")
            if r and int(r) <= rva and int(r) > best_rva:
                best_t, best_m, best_rva = t, m, int(r)
    if best_m is None or rva - best_rva > max_delta:
        return None
    return best_t, best_m, rva - best_rva


def _spec_from_old_method(old_dump: Dump, old_elf: Elf | None, t: dict, m: dict, entry_hex_len: int = 16) -> dict:
    rva = int(m["rva"])
    eb = old_elf.read_hex_at(rva, entry_hex_len) if old_elf is not None else ""
    return {
        "class": old_dump.full_name(t), "name": m.get("name"),
        "parameters": [normalize_type(dump_param_type(p)) for p in m.get("params", [])],
        "static": bool(m.get("static")), "rva": rva, "entry_bytes": eb,
    }


# --------------------------------------------------------------------------
# Field hook checks
# --------------------------------------------------------------------------
def _js_escape(name: str) -> str:
    return "".join(("\\u%04X" % ord(c)) if ord(c) > 0x7E or ord(c) < 0x20 else c for c in name)


def check_field_hooks(registry: dict, dump: Dump) -> list[dict]:
    out = []
    for fh in registry.get("field_hooks", []):
        t = dump.type_by_name(fh.get("class", ""))
        if t is None:
            out.append({"id": fh["id"], "status": "UNKNOWN", "reason": "class_not_found", "class": fh.get("class")})
            continue
        matches = []
        for f in t.get("fields", []):
            if not f.get("name"):
                continue
            if fh.get("field_offset") and f.get("offset") != fh.get("field_offset"):
                continue
            if fh.get("field_type_contains") and fh.get("field_type_contains") not in (f.get("raw") or ""):
                continue
            matches.append(f)
        if not matches:
            out.append({"id": fh["id"], "status": "UNKNOWN", "reason": "field_not_found", "class": fh.get("class")})
            continue
        f = matches[0]
        actual = f.get("name") or Dump.field_name_from_raw(f.get("raw", ""))
        expected = make_patch_expected_fields({"field_hooks": [fh]})[fh["id"]]
        if actual == expected:
            out.append({"id": fh["id"], "status": "OK", "class": fh.get("class"), "offset": fh.get("field_offset"), "name": actual})
        else:
            out.append({
                "id": fh["id"], "status": "REMAP", "class": fh.get("class"), "offset": fh.get("field_offset"),
                "expected_name": expected, "actual_name": actual,
                "suggested_js": _js_escape(actual),
                "hint": "Update expected_js in bd2tool/registry.json and the bannerOwner constant in patcher/make_patch13.js.",
            })
    return out


# --------------------------------------------------------------------------
# Preflight
# --------------------------------------------------------------------------
def cmd_preflight(cfg: Config, profile_path: str | None = None, dump_path: str | None = None,
                  elf_path: str | None = None, old_dump_path: str | None = None, registry_path: str | None = None) -> dict:
    prof_path = profile_path or cfg.path("profile")
    dump_file = dump_path or cfg.path("dump_json")
    elf_file = elf_path or cfg.path("libil2cpp")
    old_dump_file = old_dump_path or cfg.path("old_dump_json")
    try:
        profile = read_json(prof_path)
        registry = load_registry(registry_path)
        new_dump = Dump(dump_file)
        new_elf = Elf(elf_file)
        old_dump = Dump(old_dump_file) if old_dump_file and os.path.exists(old_dump_file) and os.path.abspath(old_dump_file) != os.path.abspath(dump_file) else None
        old_elf_file = cfg.path("old_libil2cpp")
        old_elf = Elf(old_elf_file) if os.path.exists(old_elf_file) else None
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"load failed: {exc}"}

    resolver = Resolver(old_dump, old_elf, new_dump, new_elf)

    counts = {"OK": 0, "REMAP": 0, "CHANGED": 0, "UNKNOWN": 0}
    methods_out = {}
    for key, spec in profile.get("methods", {}).items():
        r = resolver.remap_method(spec)
        status = r["status"]
        counts[status] = counts.get(status, 0) + 1
        entry = {"status": status, "reason": r.get("reason")}
        if status in ("REMAP", "OK") and r.get("method"):
            nm = r["method"]
            if status == "REMAP":
                entry["new_rva"] = nm.get("rva")
                entry["new_class"] = nm.get("class")
                entry["new_name"] = nm.get("name")
        elif r.get("top"):
            entry["top"] = r["top"]
        methods_out[key] = entry

    guards_out = {}
    gcounts = {"OK": 0, "REMAP": 0, "CHANGED": 0, "UNKNOWN": 0}
    for g in profile.get("native_guards", []):
        label = g.get("label")
        rva = int(g.get("rva", 0))
        blen = len(g.get("bytes", ""))
        cur = new_elf.read_hex_at(rva, blen)
        if cur == g.get("bytes", "").lower():
            status, detail = "OK", {}
        else:
            # try to remap via old dump method at that rva, or the enclosing method + offset delta
            spec = None
            delta = 0
            via = None
            if old_dump is not None:
                br = old_dump.by_rva(rva)
                if br:
                    ot, om = br
                    spec = {
                        "class": old_dump.full_name(ot), "name": om.get("name"),
                        "parameters": [normalize_type(dump_param_type(p)) for p in om.get("params", [])],
                        "static": bool(om.get("static")), "rva": rva, "entry_bytes": g.get("bytes", "").lower(),
                    }
                    via = "method_at_rva"
                else:
                    enc = _enclosing_old_method(old_dump, rva)
                    if enc is not None:
                        ot, om, delta = enc
                        spec = _spec_from_old_method(old_dump, old_elf, ot, om)
                        via = f"enclosing_method+0x{delta:x}"
            if spec is not None:
                rr = resolver.remap_method(spec)
                status = rr["status"]
                detail = {"reason": rr.get("reason"), "via": via}
                if status in ("REMAP", "OK") and rr.get("method"):
                    new_rva = int(rr["method"]["rva"]) + delta
                    detail["new_rva"] = new_rva
                    detail["new_bytes"] = new_elf.read_hex_at(new_rva, blen)
                    if new_rva == rva and detail["new_bytes"] == g.get("bytes", "").lower():
                        status = "OK"
                    else:
                        status = "REMAP"
            else:
                pattern = bytes.fromhex(g.get("bytes", "")) if blen else b""
                hits = new_elf.find_in_exec(pattern, limit=8) if pattern else []
                if not hits:
                    status, detail = "CHANGED", {"reason": "bytes_not_found"}
                elif len(hits) == 1:
                    status, detail = "REMAP", {"new_rva": hits[0], "new_bytes": new_elf.read_hex_at(hits[0], blen)}
                else:
                    status, detail = "UNKNOWN", {"reason": "ambiguous_byte_pattern", "hits": [hex(h) for h in hits[:6]]}
        gcounts[status] = gcounts.get(status, 0) + 1
        guards_out[label] = {"status": status, "rva": rva, **detail}

    script_hooks_out = {}
    hcounts = {"OK": 0, "REMAP": 0, "CHANGED": 0, "UNKNOWN": 0}
    for hook in registry.get("script_hooks", []):
        mspec = hook.get("method") or {}
        rr = resolver.remap_method(mspec)
        status = rr["status"]
        hcounts[status] = hcounts.get(status, 0) + 1
        entry = {"status": status, "feature": hook.get("feature"), "reason": rr.get("reason")}
        if status == "REMAP" and rr.get("method"):
            entry["new_rva"] = rr["method"]["rva"]
            entry["new_class"] = rr["method"]["class"]
            entry["new_name"] = rr["method"]["name"]
            entry["new_entry_bytes"] = rr["method"]["entry_bytes"]
        elif rr.get("top"):
            entry["top"] = rr["top"]
        script_hooks_out[hook["id"]] = entry

    field_out = check_field_hooks(registry, new_dump)

    # artifact / identity checks
    official = {"dump": dump_file, "elf": elf_file}
    for key in ("global_metadata", "base_apk", "split_base_assets", "split_config_arm64"):
        try:
            official[key] = {"path": cfg.path(key), "exists": os.path.exists(cfg.path(key))}
        except KeyError:
            pass
    identity = {}
    try:
        identity["elf_sha256_matches_profile"] = sha256_file(elf_file) == profile.get("native_sha256")
    except Exception:  # noqa: BLE001
        pass
    meta = cfg.path("global_metadata")
    if os.path.exists(meta):
        identity["metadata_sha256_matches_profile"] = sha256_file(meta) == profile.get("metadata_sha256")

    unresolved = ([f"method:{k}" for k, v in methods_out.items() if v["status"] in ("CHANGED", "UNKNOWN")]
                  + [f"guard:{k}" for k, v in guards_out.items() if v["status"] in ("CHANGED", "UNKNOWN")]
                  + [f"hook:{k}" for k, v in script_hooks_out.items() if v["status"] in ("CHANGED", "UNKNOWN")]
                  + [f"field:{f['id']}" for f in field_out if f["status"] in ("CHANGED", "UNKNOWN")])
    remap_needed = ([f"method:{k}" for k, v in methods_out.items() if v["status"] == "REMAP"]
                    + [f"guard:{k}" for k, v in guards_out.items() if v["status"] == "REMAP"]
                    + [f"hook:{k}" for k, v in script_hooks_out.items() if v["status"] == "REMAP"]
                    + [f"field:{f['id']}" for f in field_out if f["status"] == "REMAP"])
    ok = not unresolved
    return {
        "ok": ok,
        "ready": ok and not remap_needed,
        "profile": prof_path,
        "target_dump": dump_file,
        "target_elf": elf_file,
        "counts": {
            "methods": counts, "guards": gcounts, "script_hooks": hcounts,
            "field_hooks": {s: sum(1 for f in field_out if f["status"] == s) for s in ("OK", "REMAP", "CHANGED", "UNKNOWN")},
        },
        "methods": methods_out,
        "guards": guards_out,
        "script_hooks": script_hooks_out,
        "field_hooks": field_out,
        "identity": identity,
        "official_files": official,
        "remap_needed": remap_needed,
        "unresolved": unresolved,
        "next": ("All hooks match this target." if not remap_needed and ok else
                 ("Run `bd2 profile remap` to apply the deterministic remap." if not unresolved else
                  "Resolve `unresolved` manually (see docs/UPDATE_COMPATIBILITY.md) before building.")),
    }


# --------------------------------------------------------------------------
# Deterministic profile remap
# --------------------------------------------------------------------------
def cmd_profile_remap(cfg: Config, out_path: str, profile_path: str | None = None, dump_path: str | None = None,
                      elf_path: str | None = None, old_dump_path: str | None = None, old_elf_path: str | None = None,
                      registry_path: str | None = None, version: str | None = None, version_code: int | None = None,
                      metadata_path: str | None = None, allow_partial: bool = False, dry_run: bool = False) -> dict:
    src_profile_path = profile_path or cfg.path("old_profile")
    dump_file = dump_path or cfg.path("dump_json")
    elf_file = elf_path or cfg.path("libil2cpp")
    old_dump_file = old_dump_path or cfg.path("old_dump_json")
    if old_elf_path is None:
        cand = cfg.path("old_libil2cpp")
        old_elf_path = cand if os.path.exists(cand) else None
    old_elf_file = old_elf_path
    try:
        old_cfg = read_json(src_profile_path)
        old_profile = old_cfg.get("profile", old_cfg)
        registry = load_registry(registry_path)
        new_dump = Dump(dump_file)
        new_elf = Elf(elf_file)
        old_dump = Dump(old_dump_file) if old_dump_file and os.path.exists(old_dump_file) else None
        old_elf = Elf(old_elf_file) if old_elf_file and os.path.exists(old_elf_file) else None
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"load failed: {exc}"}
    if old_dump is None:
        return {"ok": False, "error": f"old dump not found: {old_dump_file} (required for structural remap)"}

    resolver = Resolver(old_dump, old_elf, new_dump, new_elf)
    new_profile = copy.deepcopy(old_profile)
    method_report = {}
    unresolved: list[str] = []
    warnings: list[str] = []
    review_required: list[str] = []
    new_methods = {}
    old_to_new_rva = {}

    for key, spec in old_profile.get("methods", {}).items():
        rr = resolver.remap_method(spec)
        status = rr["status"]
        entry = {"status": status, "reason": rr.get("reason")}
        if status in ("OK", "REMAP") and rr.get("method"):
            new_methods[key] = rr["method"]
            old_to_new_rva[int(spec["rva"])] = int(rr["method"]["rva"])
            if rr["method"]["rva"] != spec["rva"]:
                entry["rva"] = f"{spec['rva']} -> {rr['method']['rva']}"
            if rr["method"]["class"] != spec.get("class"):
                entry["class_changed"] = True
            if rr["method"]["name"] != spec.get("name"):
                entry["name_changed"] = True
            if rr.get("bytes_changed"):
                entry["entry_bytes_changed"] = True
        else:
            unresolved.append(f"method:{key}")
            entry["top"] = rr.get("top")
        method_report[key] = entry

    if len(new_methods) == len(old_profile.get("methods", {})):
        new_profile["methods"] = new_methods
    else:
        # preserve old specs for unresolved methods so the report/profile stay structural
        merged = dict(new_methods)
        for key, spec in old_profile.get("methods", {}).items():
            merged.setdefault(key, spec)
        new_profile["methods"] = merged

    # guards
    guard_report = []
    new_guards = []
    for g in old_profile.get("native_guards", []):
        label = g.get("label")
        rva = int(g.get("rva", 0))
        blen = len(g.get("bytes", ""))
        new_rva = None
        status = "UNKNOWN"
        delta = 0
        via = None
        reason = None
        if rva in old_to_new_rva:
            new_rva = old_to_new_rva[rva]
            status = "OK" if new_rva == rva else "REMAP"
            via = "profile_method"
        else:
            br = old_dump.by_rva(rva)
            spec = None
            if br:
                ot, om = br
                spec = {
                    "class": old_dump.full_name(ot), "name": om.get("name"),
                    "parameters": [normalize_type(dump_param_type(p)) for p in om.get("params", [])],
                    "static": bool(om.get("static")), "rva": rva, "entry_bytes": g.get("bytes", "").lower(),
                }
                via = "method_at_rva"
            else:
                enc = _enclosing_old_method(old_dump, rva)
                if enc is not None:
                    ot, om, delta = enc
                    spec = _spec_from_old_method(old_dump, old_elf, ot, om)
                    via = f"enclosing_method+0x{delta:x}"
            if spec is not None:
                rr = resolver.remap_method(spec)
                reason = rr.get("reason")
                if rr["status"] in ("OK", "REMAP") and rr.get("method"):
                    new_rva = int(rr["method"]["rva"]) + delta
                    status = "OK" if new_rva == rva else "REMAP"
            if spec is None:
                pattern = bytes.fromhex(g.get("bytes", "")) if blen else b""
                hits = new_elf.find_in_exec(pattern, limit=4) if pattern else []
                if len(hits) == 1:
                    new_rva, status, via = hits[0], ("OK" if hits[0] == rva else "REMAP"), "unique_byte_pattern"
                elif len(hits) > 1:
                    reason = f"ambiguous_byte_pattern({len(hits)} hits)"
        if new_rva is None:
            unresolved.append(f"guard:{label}")
            new_guards.append(dict(g))
            entry = {"label": label, "status": "UNKNOWN", "old_rva": rva}
            if via:
                entry["via"] = via
            if reason:
                entry["reason"] = reason
            guard_report.append(entry)
            continue
        new_bytes = new_elf.read_hex_at(new_rva, blen)
        if not new_bytes:
            unresolved.append(f"guard:{label}")
            new_guards.append(dict(g))
            guard_report.append({"label": label, "status": "UNKNOWN", "old_rva": rva, "reason": "unmapped_new_rva"})
            continue
        new_guards.append({"label": label, "rva": new_rva, "bytes": new_bytes})
        entry = {"label": label, "status": status, "old_rva": rva, "new_rva": new_rva,
                 "bytes_changed": new_bytes != g.get("bytes", "").lower()}
        if via:
            entry["via"] = via
        guard_report.append(entry)
    new_profile["native_guards"] = new_guards

    # potential guard follows potential-pointer-check
    pg = old_profile.get("potential_guard") or {}
    pp = next((g for g in new_profile["native_guards"] if g.get("label") == "potential-pointer-check"), None)
    if pp and pg:
        new_profile["potential_guard"] = {**pg, "rva": int(pp["rva"]) + 4}

    # price class/init follows priceAdd's declaring type
    def _new_method(key):
        return new_profile["methods"].get(key)

    def _type_for_method_key(key):
        m = _new_method(key)
        if not m:
            return None, None
        bt = new_dump.by_rva(int(m["rva"]))
        return bt if bt else (None, None)

    try:
        bt = _type_for_method_key("priceAdd")
        if bt and bt[0] is not None:
            tnew = bt[0]
            old_price = old_profile.get("price") or {}
            bt_old = old_dump.by_rva(int(old_profile["methods"]["priceAdd"]["rva"]))
            t_old = bt_old[0] if bt_old else None
            old_init = old_price.get("initialize")
            idx = next((i for i, m in enumerate(t_old.get("methods", [])) if m.get("name") == old_init), -1) if t_old else -1
            if idx >= 0 and idx < len(tnew.get("methods", [])):
                mnew = tnew["methods"][idx]
                if mnew.get("rva") and len(mnew.get("params", [])) == 0:
                    new_profile["price"] = {**old_price, "class": new_dump.full_name(tnew), "initialize": mnew.get("name")}
                else:
                    unresolved.append("price.initialize")
            else:
                unresolved.append("price.initialize")
        else:
            unresolved.append("price.class")
    except Exception as exc:  # noqa: BLE001
        unresolved.append("price")
        warnings.append(f"price remap error: {exc}")

    # ruler class/field follows catalog's declaring type
    try:
        bt = _type_for_method_key("catalog")
        old_ruler = old_profile.get("ruler") or {}
        bt_old = old_dump.by_rva(int(old_profile["methods"]["catalog"]["rva"]))
        if bt and bt[0] is not None and bt_old:
            tnew, t_old = bt[0], bt_old[0]
            old_pf = str(old_ruler.get("price_field") or "")
            idx = next((i for i, f in enumerate(t_old.get("fields", []))
                        if f.get("name") == old_pf or (" " + old_pf + ";") in (f.get("raw") or "")), -1)
            if idx >= 0 and idx < len(tnew.get("fields", [])):
                fnew = tnew["fields"][idx]
                price_cls = (new_profile.get("price") or {}).get("class", "")
                raw_new = fnew.get("raw") or ""
                ok_type = bool(price_cls) and (price_cls in raw_new or price_cls.split(".")[-1] in raw_new)
                if ok_type:
                    new_profile["ruler"] = {**old_ruler, "class": new_dump.full_name(tnew),
                                            "price_field": fnew.get("name") or Dump.field_name_from_raw(raw_new)}
                else:
                    unresolved.append("ruler.price_field")
            else:
                unresolved.append("ruler.price_field")
        else:
            unresolved.append("ruler.class")
    except Exception as exc:  # noqa: BLE001
        unresolved.append("ruler")
        warnings.append(f"ruler remap error: {exc}")

    # purchase_result_class from purchase param Action<T>
    try:
        pm = _new_method("purchase")
        bt_new = new_dump.by_rva(int(pm["rva"])) if pm else None
        bt_old = old_dump.by_rva(int(old_profile["methods"]["purchase"]["rva"])) if old_profile.get("methods", {}).get("purchase") else None
        if bt_new and bt_old:
            mraw = bt_new[1]
            mo = bt_old[1]
            idx_p = next((i for i, pr in enumerate(mo.get("params", [])) if "Action<" in pr), 1)
            pr_new = mraw["params"][idx_p] if idx_p < len(mraw.get("params", [])) else ""
            mm = re.search(r"Action<([^>]+)>", pr_new)
            old_prc = old_profile.get("purchase_result_class")
            old_t = next((t for t in old_dump.types if t.get("name") == old_prc), None)
            if mm and old_t:
                new_name = mm.group(1)
                new_t = next((t for t in new_dump.types if t.get("name") == new_name or new_dump.full_name(t) == new_name), None)
                if new_t and len(new_t.get("fields", [])) == len(old_t.get("fields", [])) and len(new_t.get("methods", [])) == len(old_t.get("methods", [])):
                    new_profile["purchase_result_class"] = new_name
                else:
                    unresolved.append("purchase_result_class")
            else:
                unresolved.append("purchase_result_class")
        else:
            unresolved.append("purchase_result_class")
    except Exception as exc:  # noqa: BLE001
        unresolved.append("purchase_result_class")
        warnings.append(f"purchase_result_class remap error: {exc}")

    # battle_instance_field: find field type by old field name
    try:
        bif = old_profile.get("battle_instance_field")
        if bif:
            old_enemy = next((t for t in old_dump.types if any(f.get("name") == bif for f in t.get("fields", []))), None)
            if old_enemy:
                idx = next((i for i, f in enumerate(old_enemy.get("fields", [])) if f.get("name") == bif), -1)
                new_enemy = next((t for t in new_dump.types if t.get("ns") == old_enemy.get("ns") and t.get("name") == old_enemy.get("name")), None)
                if new_enemy and idx >= 0 and idx < len(new_enemy.get("fields", [])):
                    f = new_enemy["fields"][idx]
                    new_profile["battle_instance_field"] = f.get("name") or Dump.field_name_from_raw(f.get("raw", ""))
                else:
                    unresolved.append("battle_instance_field")
            else:
                warnings.append("battle_instance_field old owner not found; preserving old value")
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"battle_instance_field remap error: {exc}")

    # field deck readiness: cache type/field + iterators (based on fieldDeckLoad/Enter)
    try:
        fd = old_profile.get("field_deck_readiness") or {}
        cache = fd.get("cache") or {}
        old_cache_t = next((t for t in old_dump.types if t.get("name") == cache.get("class") or old_dump.full_name(t) == cache.get("class")), None)
        if old_cache_t:
            cf_idx = next((i for i, f in enumerate(old_cache_t.get("fields", [])) if f.get("name") == cache.get("field")), -1)
            cands = [t for t in new_dump.types
                     if len(t.get("fields", [])) == len(old_cache_t.get("fields", []))
                     and len(t.get("methods", [])) == len(old_cache_t.get("methods", []))
                     and cf_idx >= 0 and cf_idx < len(t.get("fields", []))
                     and "FieldDeckDBInfo" in (t["fields"][cf_idx].get("raw") or "")]
            if not cands:
                cands = [t for t in new_dump.types
                         if len(t.get("fields", [])) == len(old_cache_t.get("fields", []))
                         and len(t.get("methods", [])) == len(old_cache_t.get("methods", []))
                         and any("FieldDeckDBInfo" in (f.get("raw") or "") and re.search(r"List|IList|Dictionary", f.get("raw") or "") for f in t.get("fields", []))]
            if len(cands) == 1:
                ct = cands[0]
                fd_new = copy.deepcopy(fd)
                cf_idx2 = cf_idx if cf_idx >= 0 else 0
                cf = ct["fields"][cf_idx2] if cf_idx2 < len(ct.get("fields", [])) else None
                fd_new["cache"] = {"class": new_dump.full_name(ct), "field": (cf.get("name") or Dump.field_name_from_raw(cf.get("raw", ""))) if cf else cache.get("field")}
                fd_new["iterators"] = []
                for it in fd.get("iterators", []):
                    m_old = it.get("method") or {}
                    key = "fieldDeckLoad" if m_old.get("rva") == old_profile["methods"].get("fieldDeckLoad", {}).get("rva") else "fieldDeckEnter"
                    nm = _new_method(key)
                    bt = new_dump.by_rva(int(nm["rva"])) if nm else None
                    if bt and bt[1].get("name") == "MoveNext":
                        t2, m2 = bt
                        fd_new["iterators"].append({
                            "method": {"assembly": m_old.get("assembly"), "class": new_dump.full_name(t2), "name": "MoveNext",
                                       "parameters": m_old.get("parameters", []), "static": m_old.get("static", False),
                                       "rva": int(m2["rva"]), "entry_bytes": new_elf.read_hex_at(int(m2["rva"]), len(m_old.get("entry_bytes", "")))},
                            "state_field": it.get("state_field"), "current_field": it.get("current_field"),
                        })
                    else:
                        fd_new["iterators"].append(it)
                        unresolved.append(f"field_deck.iterator:{key}")
                new_profile["field_deck_readiness"] = fd_new
            elif len(cands) > 1:
                unresolved.append("field_deck.cache")
            else:
                unresolved.append("field_deck.cache")
        else:
            unresolved.append("field_deck.cache")
    except Exception as exc:  # noqa: BLE001
        unresolved.append("field_deck")
        warnings.append(f"field_deck remap error: {exc}")

    # network range / return sites derived from game-rpc-send-call guard
    try:
        grpc_new = next((g for g in new_profile["native_guards"] if g.get("label") == "game-rpc-send-call"), None)
        if grpc_new:
            new_profile["game_request_return_sites"] = [int(grpc_new["rva"]) + 4]
        old_range = old_profile.get("network_range") or []
        if old_range:
            # The range is a data-region bound, not derivable from signatures; keep it and flag for review.
            new_profile["network_range"] = old_range
            review_required.append("network_range")
            warnings.append("network_range is not derivable from signatures; preserved from old profile — verify against new libil2cpp")
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"network_range remap error: {exc}")

    # profile meta
    meta_path = metadata_path or cfg.path("global_metadata")
    new_profile["native_sha256"] = sha256_file(elf_file)
    if meta_path and os.path.exists(meta_path):
        new_profile["metadata_sha256"] = sha256_file(meta_path)
    else:
        unresolved.append("metadata_sha256")
    if version:
        new_profile["version_name"] = version
        new_profile["id"] = f"bd2-{version}-{version_code if version_code else old_profile.get('version_code', 0)}-arm64"
    if version_code:
        new_profile["version_code"] = int(version_code)

    # field hook suggestions (registry/make_patch update is reported, not auto-written to JS)
    field_out = check_field_hooks(registry, new_dump)

    unresolved = sorted(set(unresolved))
    ok = allow_partial or not unresolved
    result = {
        "ok": ok,
        "dry_run": dry_run,
        "written": False,
        "source_profile": src_profile_path,
        "target_dump": dump_file,
        "target_elf": elf_file,
        "out": out_path,
        "counts": {
            "methods": {s: sum(1 for v in method_report.values() if v["status"] == s) for s in ("OK", "REMAP", "CHANGED", "UNKNOWN")},
            "guards": {s: sum(1 for v in guard_report if v["status"] == s) for s in ("OK", "REMAP", "UNKNOWN")},
            "field_hooks": {s: sum(1 for f in field_out if f["status"] == s) for s in ("OK", "REMAP", "CHANGED", "UNKNOWN")},
        },
        "methods": method_report,
        "guards": guard_report,
        "field_hooks": field_out,
        "unresolved": unresolved,
        "warnings": warnings,
        "review_required": sorted(set(review_required)),
    }
    if not ok:
        result["hint"] = "Remap not written. Resolve unresolved entries or pass --allow-partial to write with manual-review markers."
        return result
    if not dry_run:
        write_json(out_path, new_profile)
        result["written"] = True
    # also emit script hook remap info for make_patch13 update
    hook_out = {}
    for hook in registry.get("script_hooks", []):
        mspec = hook.get("method") or {}
        rr = Resolver(old_dump, old_elf, new_dump, new_elf).remap_method(mspec)
        hook_out[hook["id"]] = {"status": rr["status"], "reason": rr.get("reason")}
        if rr["status"] == "REMAP" and rr.get("method"):
            hook_out[hook["id"]].update({"new_rva": rr["method"]["rva"], "new_entry_bytes": rr["method"]["entry_bytes"],
                                         "new_class": rr["method"]["class"], "new_name": rr["method"]["name"]})
    result["registry_script_hooks"] = hook_out
    return result
