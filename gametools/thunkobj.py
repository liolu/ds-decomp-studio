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

A third marker only renames the function, nothing is emptied:

    /* thunkobj: rename VBlankIntr = func_ov000_02046334 */

A `-profile` function holds its own name as a string, so the source must use the original name; when another module
has a function of the same name, the link needs the delinked one. Found Heroes of Mana (2026-12-25).

OLD may also be a `static` variable of the function (mwcc calls it OLD$12): it becomes the global NEW, for the files not
merged yet that share the variable (CTRDGi_InitModuleInfo, isInitialized).

A fourth marker says that an object placed in .text (`__declspec(section)`) is data, not code:

    /* thunkobj: data _SDK_ActimagineVx */

It adds the `$d` mapping symbol that the ARM ELF ABI asks for and mwcc leaves out. dsd writes it in the target object, so
without it objdiff reads our side as instructions (40 % on identical bytes). No byte of the section changes, and the
comparison stays complete. Found Heroes of Mana (2026-12-26): the SDK version strings and the crt0 module parameters.

Two markers serve a constructor written with real virtual classes (after `keep`):

    /* thunkobj: vtable _ZTV12ModelObjDesc = data_ov004_020ce9bc */    the compiler stores vtable + 8; the config names
                                                                       that address: symbol renamed, 8 off the addends
    /* thunkobj: extern _ZN8BaseDescC2Ev = func_ov004_020c295c */      an undefined symbol gets its delinked name

Found Heroes of Mana (2026-12-26): func_ov004_020cbb8c and 020cbc84, one class tree for 8 functions.

The last one joins the .bss sections of the object:

    /* thunkobj: join .bss */

mwcc puts a variable with its own alignment (`__attribute__((aligned(32)))`) in a second .bss section; dsd writes one
section for the range. The second is appended to the first at its alignment, where the linker puts it, so objdiff
compares the same layout. Found Heroes of Mana (2026-12-26): scanParam of mb_wm_base_2.cpp.

Another marker is for assembly with a table inside a function (mwasm `dcd` words):

    /* thunkobj: data as code */

The object's `$d` mapping symbols become `$a`, because the delinked object has none inside a function and objdiff would
otherwise score the same bytes as different (words on one side, instructions on the other). No byte changes.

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

RENAME = re.compile(r"/\*\s*thunkobj:\s*rename\s+(\S+)\s*=\s*(\S+?)\s*\*/")


VTABLE = re.compile(r"/\*\s*thunkobj:\s*vtable\s+(\S+)\s*=\s*(\S+?)\s*\*/")

EXTERN = re.compile(r"/\*\s*thunkobj:\s*extern\s+(\S+)\s*=\s*(\S+?)\s*\*/")

DATA = re.compile(r"/\*\s*thunkobj:\s*data\s+(\S+?)\s*\*/")

# /* thunkobj: join .bss */
JOINBSS = re.compile(r"/\*\s*thunkobj:\s*join\s+\.bss\s*\*/")


CODE = re.compile(r"/\*\s*thunkobj:\s*data as code\s*\*/")


def data_as_code(obj: Path) -> None:
    b = bytearray(Path(obj).read_bytes())
    secs = _elf(b)
    symtab = next(x for x in secs if x["type"] == 2)
    stroff = secs[symtab["link"]]["off"]
    for o in range(symtab["off"], symtab["off"] + symtab["size"], 16):
        at = stroff + struct.unpack_from("<I", b, o)[0]
        if b[at:at + 3] == b"$d\0":
            b[at + 1] = ord("a")
    Path(obj).write_bytes(bytes(b))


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


def rename_symbol(obj: Path, old: str, new: str) -> None:
    b = bytearray(Path(obj).read_bytes())
    symtab = next(x for x in _elf(b) if x["type"] == 2)
    strtab = _elf(b)[symtab["link"]]
    names = bytes(b[strtab["off"]:strtab["off"] + strtab["size"]])
    hit, dwarf = [], []
    for o in range(symtab["off"], symtab["off"] + symtab["size"], 16):
        at, shndx = struct.unpack_from("<I", b, o)[0], struct.unpack_from("<H", b, o + 14)[0]
        n = names[at:names.index(0, at)].decode("latin-1")
        if n == new and shndx:
            return  # already renamed
        if shndx and (n == old or re.fullmatch(re.escape(old) + r"\$\d+", n)):  # OLD$12: a static of a function
            hit.append(o)
        if n == ".dwarf." + old and shndx:  # mwcc's global debug symbol of the function: it clashes at link time too
            dwarf.append(o)
    if len(hit) != 1:
        raise SystemExit(f"thunkobj: {obj}: {len(hit)} definitions of {old} (want 1)")
    struct.pack_into("<I", b, hit[0], len(names))  # the string table moves to the end of the file, one name longer
    names += new.encode() + b"\0"
    b[hit[0] + 12] = (1 << 4) | (b[hit[0] + 12] & 0xF)  # GLOBAL: other files use the new name
    for o in dwarf:
        struct.pack_into("<I", b, o, len(names))
        names += b".dwarf." + new.encode() + b"\0"
    struct.pack_into("<II", b, strtab["h"] + 16, len(b), len(names))
    Path(obj).write_bytes(bytes(b) + names)


def mark_data(obj: Path, name: str) -> None:
    """Adds a local `$d` symbol at NAME, whose section must be executable (symbol and string tables move to the end)."""
    b = bytearray(Path(obj).read_bytes())
    secs = _elf(b)
    si = next(i for i, x in enumerate(secs) if x["type"] == 2)
    symtab, strtab = secs[si], secs[secs[si]["link"]]
    names = bytes(b[strtab["off"]:strtab["off"] + strtab["size"]])
    table = [bytes(b[o:o + 16]) for o in range(symtab["off"], symtab["off"] + symtab["size"], 16)]
    dec = [(names[at:names.index(0, at)].decode("latin-1"), val, info, sh)
           for at, val, _size, info, _oth, sh in (struct.unpack("<IIIBBH", t) for t in table)]
    hit = [d for d in dec if d[0] == name and 0 < d[3] < len(secs)]
    if len(hit) != 1 or hit[0][2] & 0xF != 1:
        raise SystemExit(f"thunkobj: {obj}: {name} is not one data object")
    _n, val, _i, sh = hit[0]
    if any(d[0] == "$d" and d[1] == val and d[3] == sh for d in dec):
        return  # already marked
    first_global = symtab["info"]
    table.insert(first_global, struct.pack("<IIIBBH", len(names), val, 0, 0, 0, sh))
    names += b"$d\0"
    for x in secs:  # relocations that name a symbol after the new one
        if x["type"] in (4, 9) and x["link"] == si:
            for o in range(x["off"], x["off"] + x["size"], 12 if x["type"] == 4 else 8):
                info, = struct.unpack_from("<I", b, o + 4)
                if info >> 8 >= first_global:
                    struct.pack_into("<I", b, o + 4, info + 0x100)
    b += b"\0" * (-len(b) % 4)
    struct.pack_into("<III", b, symtab["h"] + 16, len(b), 16 * len(table), symtab["link"])
    struct.pack_into("<I", b, symtab["h"] + 28, first_global + 1)
    b += b"".join(table)
    struct.pack_into("<II", b, strtab["h"] + 16, len(b), len(names))
    Path(obj).write_bytes(bytes(b) + names)


def rename_extern(obj: Path, old: str, new: str, sub: int) -> None:
    """The symbol OLD becomes the undefined symbol NEW, `sub` bytes are taken off the addends of its relocations."""
    b = bytearray(Path(obj).read_bytes())
    secs = _elf(b)
    symtab = next(x for x in secs if x["type"] == 2)
    strtab = secs[symtab["link"]]
    names = bytes(b[strtab["off"]:strtab["off"] + strtab["size"]])
    hit = []
    for k in range(symtab["size"] // 16):
        at, = struct.unpack_from("<I", b, symtab["off"] + k * 16)
        n = names[at:names.index(0, at)].decode("latin-1")
        if n == new:
            return  # already renamed
        if n == old:
            hit.append(k)
    if len(hit) != 1:
        raise SystemExit(f"thunkobj: {obj}: {len(hit)} symbols {old} (want 1)")
    struct.pack_into("<IIIBBH", b, symtab["off"] + hit[0] * 16, len(names), 0, 0, 0x10, 0, 0)  # GLOBAL, undefined
    names += new.encode() + b"\0"
    for x in secs:
        if sub and x["type"] == 4:
            size, = struct.unpack_from("<I", b, x["h"] + 20)  # 0 = relocations of an emptied section
            for r in range(x["off"], x["off"] + size, 12):
                info, add = struct.unpack_from("<Ii", b, r + 4)
                if info >> 8 == hit[0]:
                    if add < sub:
                        raise SystemExit(f"thunkobj: {old} used with addend {add}")
                    struct.pack_into("<i", b, r + 8, add - sub)
    struct.pack_into("<II", b, strtab["h"] + 16, len(b), len(names))
    Path(obj).write_bytes(bytes(b) + names)


def join_bss(obj: Path) -> None:
    """Appends every .bss section to the first one, each at its own alignment."""
    b = bytearray(Path(obj).read_bytes())
    secs = _elf(b)
    symtab = next(x for x in secs if x["type"] == 2)
    bss = [i for i, x in enumerate(secs) if x["type"] == 8 and x["size"]]
    if len(bss) < 2:
        return
    size, align, base = secs[bss[0]]["size"], 1, {bss[0]: 0}
    aligns = {i: max(struct.unpack_from("<I", b, secs[i]["h"] + 32)[0], 1) for i in bss}
    for i in bss[1:]:
        base[i] = (size + aligns[i] - 1) // aligns[i] * aligns[i]
        size = base[i] + secs[i]["size"]
    align = max(aligns.values())
    for o in range(symtab["off"], symtab["off"] + symtab["size"], 16):
        value, = struct.unpack_from("<I", b, o + 4)
        sh, = struct.unpack_from("<H", b, o + 14)
        if sh in base:
            struct.pack_into("<I", b, o + 4, value + base[sh])
            struct.pack_into("<H", b, o + 14, bss[0])
    struct.pack_into("<I", b, secs[bss[0]]["h"] + 20, size)
    struct.pack_into("<I", b, secs[bss[0]]["h"] + 32, align)
    for i in bss[1:]:
        struct.pack_into("<I", b, secs[i]["h"] + 20, 0)
    Path(obj).write_bytes(bytes(b))


def rewrite_source(source: str, obj: Path) -> None:
    """Applies the marker of `source`, if it has one, to its object."""
    m = marker(source)
    if m:
        rewrite(obj, obj, *m)
    k = KEEP.search(source)
    if k:
        keep_only(obj, k.group(1), k.group(2) or k.group(1))
    if CODE.search(source):
        data_as_code(obj)
    for r in RENAME.finditer(source):
        rename_symbol(obj, r.group(1), r.group(2))
    for r in VTABLE.finditer(source):
        rename_extern(obj, r.group(1), r.group(2), 8)
    for r in EXTERN.finditer(source):
        rename_extern(obj, r.group(1), r.group(2), 0)
    for d in DATA.finditer(source):
        mark_data(obj, d.group(1))
    if JOINBSS.search(source):
        join_bss(obj)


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
