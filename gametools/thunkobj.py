"""thunkobj.py : build step for C++ multiple-inheritance this-adjusting thunks (mwcc).

mwcc emits `ldr ip, =-K; add r0, r0, ip; b TARGET` (16 bytes) for the thunk `_ZThn<K>_...`: the entry of a virtual
override in the vtable of a NON-primary base at offset K. It only comes out of the TU that emits the class's vtable,
as its own `.text` section at the end, under a mangled name, next to the key function's body and the vtable/RTTI
data. A delinked thunk (one 16-byte function of its own in delinks.txt) is written as such a minimal TU (see
studio/gametools/prototypes/thunkgen.py, which writes the .cpp), with a marker comment

    /* thunkobj: NAME -> TARGET */

and this step rewrites the compiled object right after mwcc: every allocated section except the thunk's `.text` (and
its relocations) is emptied, the thunk symbol is renamed NAME (GLOBAL FUNC), its branch target is renamed TARGET (the
delinked override's name). Names are rewritten in place in .strtab (the mangled names are longer). Then objdiff, the
workbench judge and the link all see NAME with the target's 16 bytes.
Found HoM r60 list c1 (2026-12-14): the 15 ov123 thunks func_ov123_020d0874 ... 020d1880 (K = 4).

A second marker keeps one function of a C++ object built with `-Cpp_exceptions on`:

    /* thunkobj: keep NAME */            the function is called NAME already
    /* thunkobj: keep NAME = SYMBOL */   the function is SYMBOL (a constructor, _ZN..C1Ev), renamed NAME

Every other allocated section is emptied: the C2 copy of a constructor and the object's .exceptix / .exception. The
game's exception tables are then the ones already in the main module's data (dsd refuses one file in two modules, so
an overlay function cannot own its entry there). The dropped record has to be compared with the game's beforehand.
Found Valkyrie Profile vr1 (2026-12-24).

Usage:
    thunkobj.py SOURCE OBJECT -- COMPILER COMMAND...   compile, then rewrite OBJECT if SOURCE has the marker
    thunkobj.py --obj IN.o OUT.o NAME TARGET          rewrite only
"""
import re
import struct
import subprocess
import sys
from pathlib import Path

MARKER = re.compile(r"/\*\s*thunkobj:\s*(\S+)\s*->\s*(\S+)\s*\*/")


KEEP = re.compile(r"/\*\s*thunkobj:\s*keep\s+(\S+?)(?:\s*=\s*(\S+?))?\s*\*/")


def marker(source: str):
    """(NAME, TARGET) of a thunk source, or None."""
    m = MARKER.search(source)
    return (m.group(1), m.group(2)) if m else None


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


def rewrite(src: Path, dst: Path, name: str, target: str) -> None:
    b = bytearray(Path(src).read_bytes())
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
        if any(sym(k)[1] == name for k in range(nsym)):
            return  # already rewritten (ninja re-runs on the same output)
        raise SystemExit(f"thunkobj: {src}: {len(thunks)} _ZThn thunk symbols (want 1)")
    o, tname, s, keep, info = sym(thunks[0])
    rela = next(x for x in secs if x["type"] == 4 and x["info"] == keep)
    rk = struct.unpack_from("<I", b, rela["off"] + 4)[0] >> 8
    _o2, rname, s2, _sh2, _i2 = sym(rk)

    def rename(at, old, new):
        if len(new) > len(old):
            raise SystemExit(f"thunkobj: {old} is shorter than {new}: give the class a longer name")
        b[at:at + len(old)] = new.encode() + b"\0" * (len(old) - len(new))

    rename(s, tname, name)
    if rname != target:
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
    Path(dst).write_bytes(bytes(b))


def keep_only(obj: Path, name: str, symbol: str) -> None:
    b = bytearray(Path(obj).read_bytes())
    secs = _elf(b)
    symtab = next(x for x in secs if x["type"] == 2)
    stroff = secs[symtab["link"]]["off"]
    syms = []
    for o in range(symtab["off"], symtab["off"] + symtab["size"], 16):
        at = stroff + struct.unpack_from("<I", b, o)[0]
        syms.append((o, bytes(b[at:b.index(0, at)]).decode("latin-1"), at, struct.unpack_from("<H", b, o + 14)[0]))
    hit = [x for x in syms if x[1] == symbol and 0 < x[3] < len(secs)]
    if not hit and any(x[1] == name and 0 < x[3] < len(secs) for x in syms):
        return  # already rewritten
    if len(hit) != 1:
        raise SystemExit(f"thunkobj: {obj}: {len(hit)} definitions of {symbol} (want 1)")
    o, _n, at, keep = hit[0]
    others = [x[1] for x in syms if x[3] == keep and x[0] != o and b[x[0] + 12] & 0xF == 2 and x[1][:1] != "$"]
    if others:
        raise SystemExit(f"thunkobj: {symbol} shares its section with {others}")
    if name != symbol:
        if len(name) > len(symbol):
            raise SystemExit(f"thunkobj: {symbol} is shorter than {name}: give the class a longer name")
        b[at:at + len(symbol)] = name.encode() + b"\0" * (len(symbol) - len(name))
    b[o + 12] = (1 << 4) | (b[o + 12] & 0xF)  # GLOBAL
    for i, x in enumerate(secs):
        if (x["flags"] & 2 and i != keep) or (x["type"] in (4, 9) and x["info"] != keep and secs[x["info"]]["flags"] & 2):
            struct.pack_into("<I", b, x["h"] + 20, 0)
    for so, _name, _at, sh in syms:
        if 0 < sh < len(secs) and sh != keep and secs[sh]["flags"] & 2:
            struct.pack_into("<II", b, so + 4, 0, 0)
    Path(obj).write_bytes(bytes(b))


def rewrite_source(source: str, obj: Path) -> None:
    """Applies the marker of `source`, if it has one, to its object."""
    m = marker(source)
    if m:
        rewrite(obj, obj, *m)
    k = KEEP.search(source)
    if k:
        keep_only(obj, k.group(1), k.group(2) or k.group(1))


def main():
    a = sys.argv[1:]
    if a and a[0] == "--obj":
        rewrite(Path(a[1]), Path(a[2]), a[3], a[4])
        return
    k = a.index("--")
    source, obj, cmd = Path(a[0]), Path(a[1]), a[k + 1:]
    r = subprocess.call(cmd)
    if r:
        sys.exit(r)
    rewrite_source(source.read_text(encoding="utf-8", errors="replace"), obj)


if __name__ == "__main__":
    main()
