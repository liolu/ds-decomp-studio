"""thunkgen.py : C++ multiple-inheritance this-adjusting thunks (mwcc), found, written and judged.

The 16-byte functions
    ldr ip, =0xfffffffc      @ -K
    add r0, r0, ip
    b   TARGET
are what mwcc emits for `_ZThn<K>_...`: the entry of a virtual override in the vtable of a NON-primary base at
offset K (class D : B0, B1 { void f(); } with sizeof(B0) == K). Plain C never gives this shape (it writes
`sub r0, r0, #4`), so they stayed asm (refused). mwcc emits the thunk only in the TU that emits D's vtable (the
TU of D's key function = its first non-inline virtual), as its own `.text` section at the END of the TU, with a
mangled name (binding 13, mwcc "multidef") and an R_ARM_PC24 to the override; the override itself can stay
external (it is matched in its own C file here). Checked with 2.0/sp1p5 and 1.2/sp3 (HoM r60 c1, 2026-12-14).

So the source of one thunk is (thunk at func_ov123_020d0884, offset 4):
    struct ThunkB0_ov123_020d0884 { virtual void Base0Key(); };            // sizeof == K
    struct ThunkB1_ov123_020d0884 { virtual void Target(); };
    struct Thunk_ov123_020d0884 : ThunkB0_..., ThunkB1_... { virtual void Key(); void Target(); };
    void Thunk_ov123_020d0884::Key() {}                                     // key function: vtable + thunk here
and its object holds 3 things: Key's body (bx lr), the vtable/RTTI (.data) and the thunk. thunkobj() below is
the build step this family needs (a linker-wrapper pass like ld_align.py's deadstrip, tools/ld_align.py): it empties
every allocated section of the object except the thunk's `.text` (+ its .rela), renames the thunk symbol to NAME
and its branch target to the delinked override's name (in place in .strtab: the mangled names are longer), and
makes NAME GLOBAL. Judged on that rewritten object, every thunk of the game matches byte for byte. The step is now in the build:
tools/thunkobj.py (compiler wrapper, configure.py rule mwcc_thunk for any .cpp with the `/* thunkobj: NAME -> TARGET */`
marker that source() writes) and workbench.compile_one (judge/submit), plus probe_compiler.branch_relocs (the tail
`b TARGET` is relocated, masked like a bl).

Usage (from the game dir):
    python build/hunt/r60/c1/t/thunkgen.py scan                       # every thunk of every module + status
    python build/hunt/r60/c1/t/thunkgen.py gen NAME [--out DIR]       # write DIR/NAME.cpp (default: this tool's ..)
    python build/hunt/r60/c1/t/thunkgen.py judge NAME FILE.cpp --profile "2.0/sp1p5"
    python build/hunt/r60/c1/t/thunkgen.py all [--out DIR] [--profile P] [--unmatched]   # gen + judge every one
    python build/hunt/r60/c1/t/thunkgen.py obj FILE.o OUT.o NAME TARGET   # the build step alone
Closed (judge on the rewritten object): the 15 ov123 thunks of list r60/c1 (func_ov123_020d0874 ... 020d1880).
Technique id: mi-thunk.
"""
import argparse
import json
import re
import struct
import sys
from pathlib import Path

GT = None
for p in Path(__file__).resolve().parents:
    if (p / "studio" / "gametools" / "workbench.py").exists():
        GT = p / "studio" / "gametools"
        break
sys.path.insert(0, str(GT))
import project  # noqa: E402
import workbench as wb  # noqa: E402

HERE = Path(__file__).resolve().parent
SYM = re.compile(r"^(\S+) kind:function\(([^)]*)\) addr:0x([0-9a-f]+)", re.M)
W0, W1 = 0xE59FC004, 0xE080000C  # ldr ip, [pc, #4] ; add r0, r0, ip


# ------------------------------------------------------------------------------------------------ the scan

def modules():
    """(module name, symbols.txt, binary, base address) for main, itcm and every overlay."""
    out = []
    a9 = project.ARM9
    out.append(("main", a9 / "symbols.txt", project.EXTRACT / "arm9" / "arm9.bin", project.arm9_base()))
    for d in [a9 / "itcm"] + sorted((a9 / "overlays").glob("ov*")):
        dl = d / "delinks.txt"
        if not dl.exists():
            continue
        first = re.search(r"start:0x([0-9a-f]+)", dl.read_text(encoding="utf-8").split("\n\n", 1)[0])
        binp = (project.EXTRACT / "arm9" / "itcm.bin" if d.name == "itcm"
                else project.EXTRACT / "arm9_overlays" / f"{d.name}.bin")
        out.append((d.name, d / "symbols.txt", binp, int(first.group(1), 16)))
    return out


def status(name: str) -> str:
    for ext in ("cpp", "c"):
        f = project.ROOT / "src" / "auto" / f"{name}.{ext}"
        if f.exists():
            t = f.read_text(encoding="utf-8", errors="replace")
            return "asm" if re.search(r"\basm\s+\w", t) else f"matched({ext})"
    return "unmatched"


def scan() -> list[dict]:
    res = []
    shared = {}  # main + itcm names: an overlay thunk may branch into main (Rayman RR2: 0x020cdd74)
    for mod, symf, binp, base in modules():
        if mod in ("main", "itcm") and symf.exists():
            for m in SYM.finditer(symf.read_text(encoding="utf-8", errors="replace")):
                shared.setdefault(int(m.group(3), 16), m.group(1))
    for mod, symf, binp, base in modules():
        if not symf.exists() or not binp.exists():
            continue
        data = binp.read_bytes()
        text = symf.read_text(encoding="utf-8", errors="replace")
        byaddr = {}
        funcs = []
        for m in SYM.finditer(text):
            name, extra, addr = m.group(1), m.group(2), int(m.group(3), 16)
            byaddr.setdefault(addr, name)
            sz = re.search(r"size=0x([0-9a-f]+)", extra)
            if sz and int(sz.group(1), 16) == 16 and "thumb" not in extra:
                funcs.append((name, addr))
        for name, addr in funcs:
            o = addr - base
            if o < 0 or o + 16 > len(data):
                continue
            w = struct.unpack_from("<4I", data, o)
            if w[0] != W0 or w[1] != W1 or (w[2] & 0xFF000000) != 0xEA000000:
                continue
            imm = w[2] & 0xFFFFFF
            imm = imm - (1 << 24) if imm & 0x800000 else imm
            tgt = addr + 8 + 8 + imm * 4
            off = -struct.unpack("<i", struct.pack("<I", w[3]))[0]
            res.append({"name": name, "module": mod, "addr": addr, "offset": off, "target": byaddr.get(tgt) or shared.get(tgt, f"0x{tgt:08x}"),
                        "target_addr": tgt, "status": status(name)})
    return res


def find(name: str) -> dict:
    for t in scan():
        if t["name"] == name:
            return t
    raise SystemExit(f"{name}: not a this-adjusting thunk (ldr ip,=-K; add r0,r0,ip; b target)")


# ------------------------------------------------------------------------------------------------ the source

def source(t: dict, profile: str = "2.0/sp1p5") -> str:
    tag = f"{t['module']}_{t['addr']:08x}"
    k = t["offset"]
    if k < 4 or k % 4:
        raise SystemExit(f"{t['name']}: offset {k} (only positive multiples of 4 are written)")
    pad = f" char pad[{k - 4}];" if k > 4 else ""
    return f"""/* compiler: {profile} */
/* thunkobj: {t['name']} -> {t['target']} */
/* {t['name']}: this-adjusting thunk (this -= {k}) of the override {t['target']} in the vtable of the
   second base, emitted by mwcc with the vtable (TU of the key function). The override itself is matched in its
   own file: it stays external here. Build step: thunkgen.thunkobj (keep the thunk, rename it). */
extern "C" void {t['target']}(void);

struct ThunkB0_{tag} {{
    virtual void Base0Key();{pad}
}};
struct ThunkB1_{tag} {{
    virtual void Target();
}};
struct Thunk_{tag} : ThunkB0_{tag}, ThunkB1_{tag} {{
    virtual void Key();
    void Target();
}};

void Thunk_{tag}::Key() {{}}
"""


# ------------------------------------------------------------------------------------------------ the build step

def _elf(b):
    shoff, = struct.unpack_from("<I", b, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", b, 0x2E)
    secs = []
    for i in range(shnum):
        h = shoff + i * shentsize
        name, typ, flags, _a, off, size, link, info, align, ent = struct.unpack_from("<10I", b, h)
        secs.append({"h": h, "name_off": name, "type": typ, "flags": flags, "off": off, "size": size, "link": link,
                     "info": info})
    st = secs[shstrndx]["off"]
    for x in secs:
        x["name"] = bytes(b[st + x["name_off"]:b.index(0, st + x["name_off"])]).decode("latin-1")
    return secs


def thunkobj(src: Path, dst: Path, name: str, target: str) -> None:
    """Object of a thunk TU -> object holding only the thunk, as NAME, branching to TARGET (see the docstring)."""
    b = bytearray(src.read_bytes())
    secs = _elf(b)
    symtab = next(x for x in secs if x["type"] == 2)
    strtab = secs[symtab["link"]]
    nsym = symtab["size"] // 16

    def sym(k):
        o = symtab["off"] + k * 16
        st_name, val, size, info, other, shndx = struct.unpack_from("<IIIBBH", b, o)
        s = strtab["off"] + st_name
        return o, bytes(b[s:b.index(0, s)]).decode("latin-1"), s, shndx, info

    thunks = [k for k in range(nsym) if sym(k)[1].startswith("_ZThn")]
    if len(thunks) != 1:
        raise SystemExit(f"{src}: {len(thunks)} _ZThn thunk symbols (want 1)")
    o, tname, s, keep, info = sym(thunks[0])
    # the branch target: the one relocation of the thunk's section
    rela = next(x for x in secs if x["type"] == 4 and x["info"] == keep)
    rk = struct.unpack_from("<I", b, rela["off"] + 4)[0] >> 8
    _o2, rname, s2, _sh2, _i2 = sym(rk)

    def rename(at, old, new):
        if len(new) > len(old):
            raise SystemExit(f"{old} is shorter than {new}: give the class a longer name")
        b[at:at + len(old)] = new.encode() + b"\0" * (len(old) - len(new))

    rename(s, tname, name)
    rename(s2, rname, target)
    b[o + 12] = (1 << 4) | (info & 0xF)  # GLOBAL, keep the type (FUNC)
    for i, x in enumerate(secs):  # empty every other allocated section and the relocations against them
        if (x["flags"] & 2 and i != keep) or (x["type"] in (4, 9) and x["info"] != keep and secs[x["info"]]["flags"] & 2):
            struct.pack_into("<I", b, x["h"] + 20, 0)
    for k in range(nsym):  # symbols of emptied sections: value/size 0
        ko = symtab["off"] + k * 16
        sh = struct.unpack_from("<H", b, ko + 14)[0]
        if 0 < sh < len(secs) and sh != keep and secs[sh]["flags"] & 2:
            struct.pack_into("<II", b, ko + 4, 0, 0)
    dst.write_bytes(bytes(b))


def object_function(obj: Path, name: str):
    """(bytes, PC24 relocation symbol names) of NAME in an object."""
    b = obj.read_bytes()
    secs = _elf(b)
    symtab = next(x for x in secs if x["type"] == 2)
    strtab = secs[symtab["link"]]
    names = []
    hit = None
    for k in range(symtab["size"] // 16):
        st_name, val, size, info, other, shndx = struct.unpack_from("<IIIBBH", b, symtab["off"] + k * 16)
        s = strtab["off"] + st_name
        n = bytes(b[s:b.index(0, s)]).decode("latin-1")
        names.append(n)
        if n == name and shndx and shndx < len(secs):
            hit = (shndx, val, size, info >> 4)
    if hit is None:
        return None, [], None
    sh, val, size, bind = hit
    sec = secs[sh]
    code = b[sec["off"] + val: sec["off"] + val + size]
    rels = []
    for x in secs:
        if x["type"] == 4 and x["info"] == sh and x["size"]:
            for o in range(x["off"], x["off"] + x["size"], 12):
                r_off, r_info = struct.unpack_from("<II", b, o)
                rels.append((r_off, r_info & 0xFF, names[r_info >> 8]))
    return code, rels, bind


# ------------------------------------------------------------------------------------------------ the judge

def judge(name: str, src: str, profile: str) -> dict:
    t = find(name)
    if not re.search(r'\bextern\s*"C"', src):
        src = 'extern "C" void thunkgen_cpp_marker(void);\n' + src  # workbench compiles C++ only then
    objbytes, msg, obj, tmp = wb.compile_one(src, profile)
    try:
        if obj is None or objbytes is None:
            return {"name": name, "status": "compile", "profile": profile, "errors": msg[-1500:]}
        out = Path(tmp.name) / "thunk.o"
        thunkobj(obj, out, name, t["target"])
        code, rels, bind = object_function(out, name)
        mod = next(m for m in modules() if m[0] == t["module"])
        target = mod[2].read_bytes()[t["addr"] - mod[3]: t["addr"] - mod[3] + 16]
        tw, cw = struct.unpack("<4I", target), struct.unpack(f"<{len(code) // 4}I", code) if code else ()
        diffs = []
        if len(code) != 16:
            diffs.append(f"size {len(code)} != 16")
        else:
            for i in (0, 1, 3):
                if tw[i] != cw[i]:
                    diffs.append(f"word {i}: {cw[i]:08x} != {tw[i]:08x}")
            if (tw[2] & 0xFF000000) != (cw[2] & 0xFF000000):
                diffs.append(f"word 2 opcode {cw[2]:08x} vs {tw[2]:08x}")
            pc24 = [r for r in rels if r[1] == 1]  # R_ARM_PC24
            if [(r[0], r[2]) for r in pc24] != [(8, t["target"])]:
                diffs.append(f"branch relocation {pc24} != [(8, {t['target']})]")
            if bind != 1:
                diffs.append("NAME not GLOBAL")
        return {"name": name, "status": "match" if not diffs else "near", "match": not diffs, "profile": profile,
                "offset": t["offset"], "target": t["target"], "diffs": diffs}
    finally:
        tmp.cleanup()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    g = sub.add_parser("gen"); g.add_argument("name"); g.add_argument("--out", default=str(HERE.parent))
    g.add_argument("--profile", default="2.0/sp1p5")
    j = sub.add_parser("judge"); j.add_argument("name"); j.add_argument("file"); j.add_argument("--profile", required=True)
    a = sub.add_parser("all"); a.add_argument("--out", default=str(HERE.parent)); a.add_argument("--profile", default="2.0/sp1p5")
    a.add_argument("--unmatched", action="store_true", help="only thunks with no C/C++ file yet (asm or none)")
    o = sub.add_parser("obj"); o.add_argument("src"); o.add_argument("dst"); o.add_argument("name"); o.add_argument("target")
    x = ap.parse_args()
    if x.cmd == "scan":
        for t in scan():
            print(f"{t['name']}  {t['module']}  this-={t['offset']}  -> {t['target']}  [{t['status']}]")
    elif x.cmd == "gen":
        p = Path(x.out) / f"{x.name}.cpp"
        p.write_text(source(find(x.name), x.profile), encoding="utf-8", newline="\n")
        print(p)
    elif x.cmd == "judge":
        print(json.dumps(judge(x.name, Path(x.file).read_text(encoding="utf-8"), x.profile)))
    elif x.cmd == "obj":
        thunkobj(Path(x.src), Path(x.dst), x.name, x.target)
    elif x.cmd == "all":
        # real workbench judge (it runs tools/thunkobj.py on the object, as the build does); the matches go to
        # OUT/results.json in the collect format, ready for `workbench.py submit-many OUT`
        n = 0
        out = Path(x.out); out.mkdir(parents=True, exist_ok=True)
        res = {}
        for t in scan():
            if x.unmatched and t["status"].startswith("matched"):
                continue
            if t["target"].startswith("0x") or t["offset"] < 4 or t["offset"] % 4:
                print(json.dumps({"name": t["name"], "status": "skip", "why": f"target {t['target']} offset {t['offset']}"}))
                continue
            p = out / f"{t['name']}.cpp"
            p.write_text(source(t, x.profile), encoding="utf-8", newline="\n")
            wb.select_module(t["name"])
            r = wb.judge(t["name"], p.read_text(encoding="utf-8"), x.profile)
            if r and r.get("match"):
                n += 1
                res[t["name"]] = {"status": "match", "match": True, "profile": x.profile, "from": "thunkgen"}
                (out / "results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
            else:
                p.unlink()
            print(json.dumps({"name": t["name"], "status": (r or {}).get("status"), "diffs": (r or {}).get("diffs")}), flush=True)
        print(f"{n} thunk(s) match")


if __name__ == "__main__":
    main()
