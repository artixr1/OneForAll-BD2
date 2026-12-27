"""Il2CppDumper dump.json loader, type/signature normalization and structural matching."""
from __future__ import annotations

import json
import re

ALIASES = {
    "void": "System.Void",
    "bool": "System.Boolean",
    "byte": "System.Byte",
    "sbyte": "System.SByte",
    "short": "System.Int16",
    "ushort": "System.UInt16",
    "int": "System.Int32",
    "uint": "System.UInt32",
    "long": "System.Int64",
    "ulong": "System.UInt64",
    "float": "System.Single",
    "double": "System.Double",
    "char": "System.Char",
    "string": "System.String",
    "object": "System.Object",
    "decimal": "System.Decimal",
}

_ALIAS_RX = re.compile(r"\b(" + "|".join(ALIASES) + r")\b")
_OBF_RX = re.compile(r"[^\x20-\x7e]+")


def normalize_type(s: str) -> str:
    """Normalize a dump/profile type string for comparison."""
    if not s:
        return ""
    s = _ALIAS_RX.sub(lambda m: ALIASES[m.group(1)], s)
    s = re.sub(r"`\d+", "", s)
    s = s.replace("+", "/").replace("/", ".")
    s = re.sub(r"\s+", "", s)
    return s


_NS_QUAL_RX = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.")


def simple_type(s: str) -> str:
    """Normalize then strip namespace qualifiers: System.Collections.Generic.List<T> -> List<T>.
    Dump param/return types often use short names while the runtime profile uses full names."""
    n = normalize_type(s)
    return _NS_QUAL_RX.sub("", n)


def dump_param_type(p: str) -> str:
    """Extract the type from a dump.cs parameter string like 'string someName'."""
    d = re.sub(r"\s*=\s*.*$", "", p).strip()
    d = re.sub(r"^(out|ref|in|params)\s+", "", d)
    depth = 0
    cut = -1
    for k, ch in enumerate(d):
        if ch in "<[":
            depth += 1
        elif ch in ">]":
            depth -= 1
        elif ch == " " and depth == 0:
            cut = k
    if cut >= 0:
        d = d[:cut].strip()
    return d


def param_type_norm(p: str) -> str:
    return normalize_type(dump_param_type(p))


def obf_skeleton(s: str) -> str:
    return _OBF_RX.sub("~", s)


def type_full_name(t: dict, outer_ns: dict | None = None) -> str:
    name = t.get("name", "")
    ns = t.get("ns") or ""
    if "." not in name:
        return (ns + "." if ns else "") + name
    outer, rest = name.split(".", 1)
    if not ns and outer_ns is not None:
        ns = outer_ns.get(outer, "")
    return (ns + "." if ns else "") + outer + "/" + rest.replace(".", "/")


class Dump:
    def __init__(self, path: str):
        with open(path, encoding="utf-8-sig") as f:
            self.types: list[dict] = json.load(f)
        self.path = path
        self._by_name: dict[str, dict] = {}
        self._by_rva: dict[int, tuple[dict, dict]] = {}
        self._index: dict[int, int] = {}
        self._outer_ns: dict[str, str] = {}
        for t in self.types:
            nm = t.get("name", "")
            if "." not in nm and nm:
                self._outer_ns.setdefault(nm, t.get("ns") or "")
        for i, t in enumerate(self.types):
            self._by_name.setdefault(self.full_name(t), t)
            self._index[id(t)] = i
            for m in t.get("methods", []):
                rva = m.get("rva")
                if rva:
                    self._by_rva.setdefault(int(rva), (t, m))

    def full_name(self, t: dict) -> str:
        return type_full_name(t, self._outer_ns)

    # -- lookups ------------------------------------------------------------
    def type_by_name(self, full: str) -> dict | None:
        t = self._by_name.get(full)
        if t is not None:
            return t
        t = self._by_name.get(full.replace(".", "/"))  # tolerate separator differences
        if t is not None:
            return t
        skel = obf_skeleton(full)
        cands = [v for k, v in self._by_name.items() if obf_skeleton(k) == skel]
        if len(cands) == 1:
            return cands[0]
        return None

    def by_rva(self, rva: int) -> tuple[dict, dict] | None:
        return self._by_rva.get(int(rva))

    def type_index(self, t: dict) -> int:
        return self._index.get(id(t), -1)

    # -- signatures ---------------------------------------------------------
    @staticmethod
    def method_sig(m: dict) -> tuple:
        # Obfuscated names are re-randomized every build, so compare their "~" skeleton only.
        return (
            bool(m.get("static")),
            obf_skeleton(simple_type(m.get("ret", "System.Void"))),
            tuple(obf_skeleton(simple_type(dump_param_type(p))) for p in m.get("params", [])),
        )

    @staticmethod
    def method_sig_profile(m: dict) -> tuple:
        return (
            bool(m.get("static")),
            tuple(simple_type(p) for p in m.get("parameters", [])),
        )

    @staticmethod
    def method_sig_loose(m: dict) -> tuple:
        return (
            bool(m.get("static")),
            tuple(simple_type(dump_param_type(p)) for p in m.get("params", [])),
        )

    def find_methods(self, type_obj: dict, name: str | None = None, params: list[str] | None = None,
                     static: bool | None = None, ret: str | None = None) -> list[dict]:
        want_params = tuple(simple_type(p) for p in params) if params is not None else None
        want_ret = simple_type(ret) if ret else None
        out = []
        for m in type_obj.get("methods", []):
            if name is not None and m.get("name") != name:
                continue
            if static is not None and bool(m.get("static")) != bool(static):
                continue
            if want_params is not None and tuple(simple_type(dump_param_type(p)) for p in m.get("params", [])) != want_params:
                continue
            if want_ret is not None and simple_type(m.get("ret", "")) != want_ret:
                continue
            out.append(m)
        return out

    def method_index_in_type(self, type_obj: dict, method: dict) -> int:
        for i, m in enumerate(type_obj.get("methods", [])):
            if m is method:
                return i
        return -1

    # -- type matching ------------------------------------------------------
    def type_score(self, old_t: dict, new_t: dict) -> float:
        score = 0.0
        if old_t.get("kind") == new_t.get("kind"):
            score += 5
        om, nm = old_t.get("methods", []), new_t.get("methods", [])
        of, nf = old_t.get("fields", []), new_t.get("fields", [])
        if len(om) == len(nm):
            score += 20
        if len(of) == len(nf):
            score += 15
        for a, b in zip(om[:80], nm[:80]):
            try:
                if self.method_sig(a) == self.method_sig(b):
                    score += 2
            except Exception:  # noqa: BLE001
                pass
        old_named = {m.get("name") for m in om if m.get("name") and not _OBF_RX.search(m.get("name"))}
        for m in nm:
            if m.get("name") in old_named:
                score += 4
        # NOTE: field offsets/names are intentionally not scored. Field names can be re-randomized
        # or left in place on sibling compiler-generated types, making offsets misleading for ties.
        return score

    def find_type_candidates(self, old_dump: "Dump", old_t: dict, window: int = 400, top: int = 8) -> list[dict]:
        ti = old_dump.type_index(old_t)
        n = len(self.types)
        if ti >= 0:
            lo, hi = max(0, ti - window), min(n, ti + window + 1)
            cands = range(lo, hi)
        else:
            cands = range(n)
        scored = []
        for j in cands:
            t = self.types[j]
            s = self.type_score(old_t, t)
            if ti >= 0:
                s -= abs(j - ti) * 0.05
            scored.append((s, j, t))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [t for _, _, t in scored[:top]]

    def match_type(self, old_dump: "Dump", old_t: dict, window: int = 400) -> tuple[dict | None, float, float]:
        """Return (best_new_type, best_score, runner_up_score)."""
        cands = self.find_type_candidates(old_dump, old_t, window=window, top=2)
        if not cands:
            return None, 0.0, 0.0
        best = cands[0]
        bs = self.type_score(old_t, best)
        rs = self.type_score(old_t, cands[1]) if len(cands) > 1 else 0.0
        return best, bs, rs

    # -- field helpers ------------------------------------------------------
    @staticmethod
    def field_name_from_raw(raw: str) -> str:
        """Extract field name from a raw dump line like 'private PackageUI name; // 0x118'."""
        body = raw.split("//")[0].strip()
        if body.endswith(";"):
            body = body[:-1].strip()
        if "=" in body:
            body = body.split("=", 1)[0].strip()
        if " " in body:
            body = body.rsplit(" ", 1)[-1].strip()
        return body
