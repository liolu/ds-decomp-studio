"""structs.py - idea 5: recover STRUCT LAYOUTS for a whole module before matching (prototype 2026-11-28).

    cd projets/<game>
    python <sonnet>/structs.py scan [--module main|ovNNN|all]     # -> build/sonnet/structs/groups.json + structs.h
    python <sonnet>/structs.py show [-n 20]                        # biggest groups: functions, fields, known names
    python <sonnet>/structs.py of NAME                             # the struct(s) a function's arguments point to
    python <sonnet>/structs.py brief [-n 6]                        # brief for a Sonnet: name the types + fields

Many near misses are type problems (ldrh vs ldrsh, offsets as casts, pointer-split, by-value struct): the drafts read
memory through `M2C_FIELD(arg0, s32 *, 0x188)` because nobody wrote the struct. This scan looks at EVERY function of
the module (matched or not) in the dsd disassembly:
  - which register still holds argument k (r0-r3 at entry, through mov / add #imm = pointer to a field),
  - every ldr/str/ldrh/ldrsh/ldrb/ldrsb [rA, #off] through it: (offset, width, signed, read/write),
  - every call that passes argument k (or k + #off) on as argument j of the callee: same type (or embedded struct).
The (function, argument) pairs joined by calls are merged (union-find): one group = one probable struct type, with
all fields seen by all its functions. structs.h is a draft header (fields `unk_XX` with the width and sign the code
uses, padding in between, a union comment where widths conflict); matched functions that take a group give its
known C type name. A Sonnet then names types and fields from the code (`brief`), and the header goes in
include/ through `workbench.py header` (kept only if the ROM still matches).
Linear scan, no control flow: an approximation that holds for most accessor code (no loop-carried pointers).
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

FUNC = re.compile(r"^(\w+): ; 0x([0-9a-f]+)\n(.*?)^\s+(arm|thumb)_func_end \1$", re.S | re.M)
LDST = re.compile(r"^(ldr|str)(sb|sh|b|h|d)?(?:eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le)?\s+(\w+),\s*\[(\w+)(?:,\s*#(-?0x[0-9a-f]+|-?\d+))?\]$")
MOV = re.compile(r"^mov\s+(\w+),\s*(r\d+|ip|lr)$")
ADDI = re.compile(r"^add\s+(\w+),\s*(r\d+),\s*#(0x[0-9a-f]+|\d+)$")
CALL = re.compile(r"^(?:bl|blx)\s+(\w+)$")
DEST = re.compile(r"^(?!str|cmp|cmn|tst|teq|b\b|bl|bx|push|stm)\w+\s+(r\d+|ip|lr)\b")
WIDTH = {None: 4, "b": 1, "sb": 1, "h": 2, "sh": 2, "d": 8}


class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def scan_function(name, body):
    """accesses [(arg, off, width, signed, rw)], passes [(arg, extra_off, callee, j)]"""
    state = {f"r{k}": (k, 0) for k in range(4)}
    acc, passes = [], []
    for raw in body.splitlines():
        l = raw.split(";")[0].strip()
        if not l or l.endswith(":") or l.startswith("."):
            continue
        m = LDST.match(l)
        if m:
            op, suf, rt, base, off = m.groups()
            if base in state:
                k, d = state[base]
                o = d + (int(off, 0) if off else 0)
                acc.append((k, o, WIDTH[suf], bool(suf and suf.startswith("s")), "r" if op == "ldr" else "w"))
            if op == "ldr":
                state.pop(rt, None)
            continue
        m = CALL.match(l)
        if m:
            for j in range(4):
                if f"r{j}" in state:
                    k, d = state[f"r{j}"]
                    passes.append((k, d, m.group(1), j))
            for r in ("r0", "r1", "r2", "r3", "ip", "lr"):
                state.pop(r, None)
            continue
        m = MOV.match(l)
        if m:
            if m.group(2) in state:
                state[m.group(1)] = state[m.group(2)]
            else:
                state.pop(m.group(1), None)
            continue
        m = ADDI.match(l)
        if m and m.group(2) in state:
            k, d = state[m.group(2)]
            state[m.group(1)] = (k, d + int(m.group(3), 0))
            continue
        m = DEST.match(l)
        if m:
            state.pop(m.group(1), None)
        if re.match(r"^(ldm|pop)", l):
            for r in re.findall(r"r\d+|lr", l):
                state.pop(r, None)
    return acc, passes


def module_asm(mod):
    import auto_match as am
    w = common.wb()
    if mod != "main":
        ov = next((n for n, i in w.overlay_index().items() if (f"ov{i:03d}" if i >= 0 else "itcm") == mod), None)
        if ov is None:
            raise SystemExit(f"no module {mod}")
        w.select_module(ov)
    am._ASM = None
    am.function_asm("")
    return am._ASM


def known_types(funcs):
    """(func, k) -> C type of parameter k in the matched source, from src/."""
    out = {}
    import distill
    for n, body in distill.matched_functions().items():
        if n not in funcs:
            continue
        m = re.search(rf"\b{re.escape(n)}\s*\(([^)]*)\)", body)
        if not m:
            continue
        for k, p in enumerate(m.group(1).split(",")[:4]):
            t = re.sub(r"\b\w+$", "", p.strip()).strip()
            if "*" in t and not re.match(r"^(const\s+)?(void|s8|u8|s16|u16|s32|u32|char|int)\s*\*$", t):
                out[(n, k)] = t
    return out


def cmd_scan(a):
    mods = [a.module]
    if a.module == "all":
        w = common.wb()
        mods = ["main"] + sorted({(f"ov{i:03d}" if i >= 0 else "itcm") for i in w.overlay_index().values()})
    outd = common.out_dir("structs")
    allgroups = {}
    for mod in mods:
        text = module_asm(mod)
        uf = UF()
        accesses = collections.defaultdict(list)
        embeds = []
        funcs = {}
        links = []
        for m in FUNC.finditer(text):
            if m.group(4) != "arm":
                continue
            name = m.group(1)
            acc, passes = scan_function(name, m.group(3))
            funcs[name] = len(acc)
            for k, o, wdt, sg, rw in acc:
                if 0 <= o < 0x10000:
                    accesses[(name, k)].append((o, wdt, sg, rw))
            for k, d, callee, j in passes:
                if d == 0:
                    links.append(((name, k), (callee, j)))
                else:
                    embeds.append(((name, k), d, (callee, j)))
        # a callee argument that receives pointers from many functions is generic (free, memcpy, list helpers):
        # joining through it would merge unrelated types
        fan = collections.Counter(dst for _src, dst in links)
        hubs = {dst for dst, c in fan.items() if c > a.hub}
        for src_, dst in links:
            if dst not in hubs:
                uf.union(src_, dst)
        known = known_types(set(funcs))
        groups = collections.defaultdict(lambda: {"members": [], "fields": collections.defaultdict(lambda: collections.Counter()), "known": collections.Counter(), "embeds": []})
        for node, acc in accesses.items():
            g = groups[uf.find(node)]
            g["members"].append(node)
            for o, wdt, sg, rw in acc:
                g["fields"][o][(wdt, sg, rw)] += 1
        for node, t in known.items():
            if uf.find(node) in groups:
                groups[uf.find(node)]["known"][t] += 1
        for src, d, dst in embeds:
            if uf.find(src) in groups and uf.find(dst) in groups and uf.find(src) != uf.find(dst):
                groups[uf.find(src)]["embeds"].append((d, f"{dst[0]}:{dst[1]}"))
        n = 0
        for root, g in groups.items():
            fields = {o: c for o, c in g["fields"].items()}
            if len(fields) < a.min_fields or len(g["members"]) < 2:
                continue
            gid = f"{mod}_{n:04d}"
            n += 1
            allgroups[gid] = {
                "module": mod, "root": f"{root[0]}:{root[1]}",
                "members": sorted(f"{f}:{k}" for f, k in g["members"]),
                "fields": {f"0x{o:x}": {f"{w}{'s' if s else 'u'}{rw}": c for (w, s, rw), c in sorted(cnt.items())}
                           for o, cnt in sorted(fields.items())},
                "known": dict(g["known"].most_common(3)),
                "embeds": sorted(set(g["embeds"]))[:20],
                "overlaps": sum(1 for o in fields for o2, c2 in fields.items()
                                if o2 < o < o2 + max(w for (w, _s, _r) in c2)),
                "size_guess": max(o + max(w for (w, _s, _r) in cnt) for o, cnt in fields.items()),
            }
        print(f"{mod}: {len(funcs)} functions, {n} struct groups", flush=True)
    allgroups = dict(sorted(allgroups.items(), key=lambda kv: -len(kv[1]["members"]) * len(kv[1]["fields"])))
    common.jdump(outd / "groups.json", allgroups)
    (outd / "structs.h").write_text(header(allgroups), encoding="utf-8")
    print(len(allgroups), "groups ->", outd / "groups.json", "+ structs.h")


CTYPE = {(1, True): "s8", (1, False): "u8", (2, True): "s16", (2, False): "u16", (4, True): "s32", (4, False): "u32",
         (8, True): "s64", (8, False): "u64"}


def header(groups, limit=200):
    out = ["/* structs.h - DRAFT struct layouts recovered by prototypes/sonnet/structs.py (not a source file) */", ""]
    for gid, g in list(groups.items())[:limit]:
        nm = (list(g["known"])[0].replace("*", "").replace("struct", "").strip() if g["known"] else f"Struct_{gid}")
        out.append(f"/* {gid}: {len(g['members'])} (function, arg) users, e.g. {', '.join(g['members'][:4])} */")
        out.append(f"typedef struct {nm} {{")
        pos = 0
        for off_s, kinds in g["fields"].items():
            off = int(off_s, 16)
            ws = collections.Counter()
            for k, c in kinds.items():
                ws[(int(k[0]), k[1] == "s")] += c
            (wdt, sg), _ = ws.most_common(1)[0]
            if off < pos:
                out.append(f"    /* 0x{off:03X}: also read as {CTYPE.get((wdt, sg), 'u8')} (overlap / union) */")
                continue
            if off > pos:
                out.append(f"    u8 pad_{pos:03X}[0x{off - pos:X}];")
            if off % min(wdt, 4):
                out.append(f"    /* 0x{off:03X}: unaligned {wdt}-byte access */")
            other = "" if len(ws) == 1 else "  /* also " + ", ".join(CTYPE.get(x, "?") for x in list(ws)[1:]) + " */"
            out.append(f"    /* 0x{off:03X} */ {CTYPE.get((wdt, sg), 'u8')} unk_{off:03X};{other}")
            pos = off + wdt
        out.append(f"}} {nm}; /* size >= 0x{g['size_guess']:X} */")
        out.append("")
    return "\n".join(out)


def load():
    return json.loads((common.out_dir("structs") / "groups.json").read_text(encoding="utf-8"))


def cmd_show(a):
    for gid, g in list(load().items())[:a.n]:
        print(f"{gid}  {len(g['members'])} users  {len(g['fields'])} fields  {g['overlaps']} overlaps  size>=0x{g['size_guess']:x}  known={g['known']}")
        print("    ", ", ".join(g["members"][:8]))


def cmd_of(a):
    for gid, g in load().items():
        hits = [m for m in g["members"] if m.split(":")[0] == a.name]
        if hits:
            print(gid, hits, f"{len(g['members'])} users, {len(g['fields'])} fields, known={g['known']}")


def cmd_brief(a):
    gs = list(load().items())[:a.n]
    out = ["# structs brief - name recovered struct types and their fields", "",
           "Each group below is one probable struct type: the (function, argument) pairs that receive the same pointer,",
           "and every field offset the code touches (width/sign/read-write counts). For each group, read a few member",
           "functions (`workbench.py info NAME`: asm, draft, Ghidra) and write a header proposal into",
           f"`{(common.out_dir('structs') / 'named').as_posix()}/<group id>.h`: a typedef with good type and field names",
           "(CODE-RULES.md style), field types from the access widths, sub-structs for embedded objects, a comment on",
           "every field that says which function shows it. Do not edit include/: the header is tried with",
           "`workbench.py header` afterwards (kept only if the ROM still matches).", ""]
    for gid, g in gs:
        out += [f"## {gid}  ({len(g['members'])} users, size >= 0x{g['size_guess']:x}, known C names {g['known']})", "",
                "users: " + ", ".join(g["members"][:25]), "", "fields: " + json.dumps(g["fields"])[:3000], ""]
    p = common.out_dir("structs") / "brief.md"
    p.write_text("\n".join(out), encoding="utf-8")
    print(p)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--module", default="main")
    s.add_argument("--min-fields", type=int, default=3)
    s.add_argument("--hub", type=int, default=6)
    sh = sub.add_parser("show")
    sh.add_argument("-n", type=int, default=20)
    o = sub.add_parser("of")
    o.add_argument("name")
    b = sub.add_parser("brief")
    b.add_argument("-n", type=int, default=6)
    a = ap.parse_args()
    {"scan": cmd_scan, "show": cmd_show, "of": cmd_of, "brief": cmd_brief}[a.cmd](a)


if __name__ == "__main__":
    main()
