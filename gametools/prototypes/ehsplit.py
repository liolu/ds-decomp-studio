"""ehsplit.py NAME [NAME...] [--src FILE_OR_DIR] [--check] : let a C++ function compiled with `-Cpp_exceptions on`
(try/catch) into a byte-matching build of the main module.

Such an object brings its own exception-table entry: a 12-byte `.exceptix` record (R_ARM_ABS32 to the function,
size/flags word, R_ARM_ABS32 to `@ET@NAME` or an inline word) and, for a function with a try block, its `.exception`
action bytes. The main module's tables are matched as data units (src/data/main_exceptix_*.c, main_exception_*.c),
so the link held those bytes twice. For each NAME this tool:
  1. finds NAME's record in the .exceptix data files and the .exception range its pointer names (up to the next
     record's pointer, or the end of .exception);
  2. compiles src/auto/NAME.cpp (the build's mwcc rule + its compilers.txt profile) and refuses unless the object's
     .exceptix is that record (same size word, relocations to NAME and to its own .exception) and its .exception is
     byte-equal to the range (the linker's pad to 4 allowed). A pointer of .exception into the object's own .data (a
     throw spec's "!std::bad_alloc!" string) is accepted when the table word names an address whose bytes, in a
     plain .data file, are that .data: the string is cut out of that file into NAME's entry, the symbol before it is
     sized (byte[N]), mwcc's local name (`@9`) is declared `local` there and relocs.txt gets the unaligned pointer;
  3. splits the data files around the record / range (before part keeps the file, after part = new file
     src/data/main_<sec>_<addr>.c, u32/u16/u8 array by alignment, byte-exact) and fixes their delinks entries;
  4. adds `.exception` / `.exceptix` ranges to NAME's own delinks entry (so the LCF places the object's sections
     where the original ones were), and drops from lcf_symbols.txt the names the new data files now define.
--src: when src/auto/NAME.cpp does not exist yet, integrate it first (auto_match.integrate: source + .text delinks
entry + compilers.txt) from FILE, or from DIR/NAME.cpp. --check: steps 1-2 only, nothing written.
Run from the game dir, then `configure.py` + build + `match.py verify`.
mwld's EXCEPTION command concatenates the .exceptix sections in link order (objects.txt), so after a split the order
must be: before part, function, after part. dsd's objects.txt gives that order (checked on HoM 2026-12-08);
`ehsplit.py --order` checks it after configure.py.
Technique id: eh-split. Origin: Heroes of Mana (2026-12-08).
"""
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import project  # noqa: E402

ROOT = project.ROOT
DELINKS = project.DELINKS
SYMBOLS = project.SYMBOLS
RELOCS = project.ARM9 / "relocs.txt"
LCF_SYMBOLS = project.ARM9 / "lcf_symbols.txt"
DATA = ROOT / "src" / "data"
AUTO = ROOT / "src" / "auto"
SECS = (".exception", ".exceptix")
FILE_PREFIX = {".exception": "main_exception_", ".exceptix": "main_exceptix_"}


# ---------------------------------------------------------------- delinks
def delinks_blocks(text: str) -> list[tuple[str, int, int, list[str]]]:
    """[(path, start offset, end offset, lines)] of every file entry of delinks.txt (the header block excluded)."""
    out, cur = [], None
    pos = 0
    for line in text.splitlines(keepends=True):
        if line.strip() and not line.startswith((" ", "\t")) and line.rstrip().endswith(":"):
            if cur:
                out.append(cur)
            cur = [line.rstrip()[:-1], pos, pos, []]
        if cur:
            cur[3].append(line)
            if line.strip():
                cur[2] = pos + len(line)
        pos += len(line)
    if cur:
        out.append(cur)
    return [tuple(x) for x in out]


def ranges_of(lines: list[str]) -> dict[str, tuple[int, int]]:
    out = {}
    for line in lines:
        m = re.match(r"\s+(\.\w+)\s+start:0x([0-9a-fA-F]+)\s+end:0x([0-9a-fA-F]+)", line)
        if m:
            out[m.group(1)] = (int(m.group(2), 16), int(m.group(3), 16))
    return out


def header_range(text: str, sec: str) -> tuple[int, int]:
    for line in text.splitlines():
        if not line.strip():
            break
        m = re.match(r"\s+" + re.escape(sec) + r"\s+start:0x([0-9a-fA-F]+)\s+end:0x([0-9a-fA-F]+)", line)
        if m:
            return int(m.group(1), 16), int(m.group(2), 16)
    raise SystemExit(f"no {sec} in the delinks header")


def sec_line(sec: str, s: int, e: int) -> str:
    return f"    {sec:<12}start:0x{s:08x} end:0x{e:08x}\n"


# ---------------------------------------------------------------- data files
class Table:
    """One data file of .exception or .exceptix: a list of word tokens (.exceptix) or bytes (.exception)."""

    def __init__(self, path: Path, sec: str, start: int, end: int):
        self.path, self.sec, self.start, self.end = path, sec, start, end
        t = path.read_text(encoding="utf-8")
        m = re.search(r"__declspec\(TABLE\)\s+(?:const\s+)?(u8|u16|u32)\s+(\w+)\[(\d*)\]\s*=\s*\{(.*?)\};", t, re.S)
        if not m:
            raise SystemExit(f"{path}: no `__declspec(TABLE) uN name[] = {{...}};`")
        self.ctype, self.name = m.group(1), m.group(2)
        self.externs = {n: d for d, n in re.findall(r"^(extern [^;]*?(\w+)\[\];)$", t, re.M)}
        self.marker = t.split("\n", 1)[0] if t.startswith("/* compiler:") else "/* compiler: 2.0/sp1p5 */"
        toks = [x.strip() for x in m.group(4).split(",") if x.strip()]
        if sec == ".exceptix":
            if self.ctype != "u32":
                raise SystemExit(f"{path}: .exceptix file is not a u32 array")
            self.words = toks
            size = 4 * len(toks)
        else:
            if not all(re.fullmatch(r"0[xX][0-9a-fA-F]+|\d+", x) for x in toks):
                raise SystemExit(f"{path}: .exception file holds non-constant words (relocations): not handled")
            w = {"u8": 1, "u16": 2, "u32": 4}[self.ctype]
            fmt = {"u8": "<B", "u16": "<H", "u32": "<I"}[self.ctype]
            self.bytes = b"".join(struct.pack(fmt, int(x, 0)) for x in toks)
            size = len(self.bytes)
        if size != end - start:
            raise SystemExit(f"{path}: array is {size:#x} bytes, delinks range {end - start:#x}")

    def entries(self) -> list[tuple[int, list[str]]]:
        if (self.start - EXCEPTIX_START) % 12:
            raise SystemExit(f"{self.path}: does not start on a 12-byte record boundary")
        return [(self.start + 4 * i, self.words[i:i + 3]) for i in range(0, len(self.words), 3)]


def render(sec: str, name: str, start: int, marker: str, words=None, raw: bytes = b"", externs=None) -> str:
    out = [marker, '#include "m2c.h"', ""]
    if sec == ".exceptix":
        used = sorted({m for w in words for m in re.findall(r"&\s*(\w+)", w)})
        out += [externs.get(n, f"extern u8 {n}[];") for n in used]
        if used:
            out.append("")
        body = ", ".join(words)
        decl = f"u32 {name}[{len(words)}] = {{{body}}};"
    else:
        if start % 4 == 0 and len(raw) % 4 == 0:
            decl = f"u32 {name}[{len(raw) // 4}] = {{" + ", ".join(
                f"0x{w:08X}" for w, in struct.iter_unpack("<I", raw)) + "};"
        elif start % 2 == 0 and len(raw) % 2 == 0:
            decl = f"u16 {name}[{len(raw) // 2}] = {{" + ", ".join(
                f"0x{h:04X}" for h, in struct.iter_unpack("<H", raw)) + "};"
        else:
            decl = f"u8 {name}[{len(raw)}] = {{" + ", ".join(f"0x{c:02X}" for c in raw) + "};"
    out += [f'#pragma define_section TABLE "{sec}" \\', f'                             "{sec}" RW',
            f"__declspec(TABLE) {decl}", ""]
    return "\n".join(out)


def tables(text: str, sec: str) -> list[Table]:
    out = []
    for path, _a, _b, lines in delinks_blocks(text):
        r = ranges_of(lines)
        if path.startswith("src/data/") and sec in r and len(r) == 1:
            out.append(Table(ROOT / path, sec, *r[sec]))
    return sorted(out, key=lambda t: t.start)


# ---------------------------------------------------------------- object check
def read_elf(path: Path) -> dict:
    b = path.read_bytes()
    shoff, = struct.unpack_from("<I", b, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", b, 0x2E)
    shs = [struct.unpack_from("<IIIIIIIIII", b, shoff + i * shentsize) for i in range(shnum)]
    strtab = shs[shstrndx]

    def nm(tab, off):
        s = tab[4] + off
        return b[s:b.index(b"\0", s)].decode()
    secs = {}
    for i, sh in enumerate(shs):
        secs[i] = {"name": nm(strtab, sh[0]), "type": sh[1], "data": b[sh[4]:sh[4] + sh[5]] if sh[1] != 8 else b"",
                   "size": sh[5], "link": sh[6], "info": sh[7], "align": sh[8]}
    symtab = next(i for i, s in secs.items() if s["type"] == 2)
    st = shs[symtab]
    syms = []
    for k in range(st[5] // 16):
        n, v, sz, info, oth, shn = struct.unpack_from("<IIIBBH", b, st[4] + 16 * k)
        syms.append((nm(shs[st[6]], n), v, shn))
    by = {}
    for i, s in secs.items():
        by[s["name"]] = s
        s["relocs"] = []
    for i, s in secs.items():
        if s["type"] in (4, 9):  # SHT_RELA (what mwcc writes) / SHT_REL
            tgt, ent = secs[s["info"]], 12 if s["type"] == 4 else 8
            for k in range(len(s["data"]) // ent):
                off, info = struct.unpack_from("<II", s["data"], ent * k)
                add = struct.unpack_from("<i", s["data"], ent * k + 8)[0] if ent == 12 else 0
                sym = syms[info >> 8]
                tgt["relocs"].append((off, info & 0xFF, sym[0], secs[sym[2]]["name"] if 0 < sym[2] < len(secs) else "",
                                      add))
    by["_symvals"] = {n: v for n, v, _shn in syms}
    return by


def ninja_mwcc() -> str:
    t = (ROOT / "build.ninja").read_text(encoding="utf-8")
    m = re.search(r"^rule mwcc\n  command = (.*?)\n(?!    )", t, re.M | re.S)
    return re.sub(r"\$\n\s+", "", m.group(1)).strip()


def compile_obj(src: Path, out_dir: Path) -> Path:
    src = src.resolve()
    rel = src.relative_to(ROOT.resolve()).as_posix() if src.is_relative_to(ROOT.resolve()) else ""
    prof = "2.0/sp1p5"
    extra = ""
    if project.COMPILERS_TXT.exists():
        for line in project.COMPILERS_TXT.read_text(encoding="utf-8").splitlines():
            p = line.split(None, 2)
            if p and p[0] == rel:
                prof, extra = p[1], (p[2] if len(p) > 2 else "")
    first = src.read_text(encoding="utf-8").split("\n", 1)[0]
    if first.startswith("/* compiler:") and not extra:
        bits = first[len("/* compiler:"):].split("*/")[0].split(None, 1)
        prof, extra = bits[0], (bits[1] if len(bits) > 1 else "")
    cc = Path("..", "..", "..", "..", "tools", "mwccarm", prof, "mwccarm.exe")  # relative: the build's own form
    cmd = ninja_mwcc()
    lang = "-lang=c++" if src.suffix == ".cpp" else "-lang=c"  # the build's flag for a .c (a C++ wchar_t typedef fails)
    for k, v in (("$cc_flags", lang), ("$cc_extra", extra), ("$cc", str(cc)), ("$game_version", project.VERSION),
                 ("$in", f'"{src}"'), ("$basedir", f'"{out_dir}"')):
        cmd = cmd.replace(k, v)
    r = subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True, text=True)
    obj = out_dir / (src.stem + ".o")
    if r.returncode or not obj.exists():
        raise SystemExit(f"compile failed for {src}:\n{r.stdout}{r.stderr}")
    return obj


# ---------------------------------------------------------------- main
EXCEPTIX_START = 0


def symbol_addr(name: str) -> tuple[int, int]:
    for line in SYMBOLS.read_text(encoding="utf-8").splitlines():
        p = line.split()
        if p and p[0] == name and "kind:function" in line:
            a = int(re.search(r"addr:0x([0-9a-fA-F]+)", line).group(1), 16)
            s = int(re.search(r"size=0x([0-9a-fA-F]+)", line).group(1), 16)
            return a, s
    raise SystemExit(f"{name}: not a function of main symbols.txt")


def find(name: str, text: str):
    """(exceptix table, record address, record words, exception range or None)."""
    xs = tables(text, ".exceptix")
    pointers = []
    hit = None
    for t in xs:
        for ad, w in t.entries():
            if len(w) == 3:
                m = re.fullmatch(r"\(u32\)\s*&\s*data_([0-9a-fA-F]{8})", w[2])
                if m:
                    pointers.append(int(m.group(1), 16))
            if re.fullmatch(r"\(u32\)\s*&\s*" + re.escape(name), w[0]):
                hit = (t, ad, w)
    if not hit:
        raise SystemExit(f"{name}: no record in the .exceptix data files (already split, or not in the table)")
    t, ad, w = hit
    m = re.fullmatch(r"\(u32\)\s*&\s*data_([0-9a-fA-F]{8})", w[2])
    er = None
    if m:
        a = int(m.group(1), 16)
        # records already split out live in function objects: their .exception starts are boundaries too
        starts = [r[".exception"][0] for _p, _a, _b, lines in delinks_blocks(text)
                  if ".exception" in (r := ranges_of(lines))]
        nxt = [p for p in pointers + starts if p > a]
        er = (a, min(nxt) if nxt else EXCEPTION_END)
    return t, ad, w, er


def check(name: str, words: list[str], er, raw: bytes, obj: Path, plan: dict | None = None) -> list[str]:
    """`plan`: filled with {"data": (address, bytes)} when the table points into the object's own .data (a throw
    spec's type string, "!std::bad_alloc!"): that .data must be delinked at the address the table holds."""
    o = read_elf(obj)
    errs = []
    x = o.get(".exceptix")
    if not x or x["size"] != 12:
        return [f".exceptix of the object: {x and x['size']} bytes, want 12"]
    w1 = struct.unpack_from("<I", x["data"], 4)[0]
    if w1 != int(words[1], 0):
        errs.append(f".exceptix size/flags word {w1:#010x}, table {int(words[1], 0):#010x}")
    rel = {off: (sym, sec, add) for off, _t, sym, sec, add in x["relocs"]}
    if rel.get(0, ("",))[0] != name:
        errs.append(f".exceptix word 0 reloc {rel.get(0)}, want {name}")
    e = o.get(".exception")
    if er:
        if 8 not in rel or rel[8][1] != ".exception" and not rel[8][0].startswith("@ET@"):
            errs.append(f".exceptix word 2 reloc {rel.get(8)}, want the object's .exception")
        if struct.unpack_from("<I", x["data"], 8)[0] != 0 or rel.get(8, (0, 0, 0))[2] != 0:
            errs.append(".exceptix word 2 has an addend")
        if not e:
            errs.append("object has no .exception")
        else:
            # the linker pads each object's .exception to its alignment (4): a 17-byte table fills 20 bytes
            al = max(4, e.get("align") or 4)
            data = bytearray(e["data"])
            table = bytearray(raw)
            # absolute pointers into the object's own .data (R_ARM_ABS32 = 2): the table word says where it lands
            at, ptrs = set(), []
            for off, typ, sym, sec, add in e["relocs"]:
                if typ != 2 or sec != ".data" or off + 4 > len(table):
                    errs.append(f".exception relocation {(off, typ, sym, sec, add)}: not handled")
                    continue
                p = struct.unpack_from("<I", table, off)[0]
                at.add(p - add - o["_symvals"].get(sym, 0) + struct.unpack_from("<I", data, off)[0])
                ptrs.append((off, p, sym))
                data[off:off + 4] = table[off:off + 4] = b"\0\0\0\0"
            if len(at) > 1:
                errs.append(f".exception pointers disagree on where the object's .data lands: {sorted(at)}")
            elif at:
                d = o.get(".data")
                if not d or not d["size"]:
                    errs.append(".exception points into .data but the object has none")
                elif plan is not None:
                    plan["data"] = (at.pop(), d["data"])
                    plan["ptrs"] = ptrs
            padded = bytes(data) + bytes(-len(data) % al)
            if bytes(data) != bytes(table) and padded != bytes(table):
                errs.append(f".exception differs: obj {e['data'].hex()} table {raw.hex()}")
    else:
        if 8 in rel or struct.unpack_from("<I", x["data"], 8)[0] != int(words[2], 0):
            errs.append(f".exceptix inline word differs from {words[2]}")
        if e and e["size"]:
            errs.append("object has a .exception but the table record is inline")
    return errs


def integrate(name: str, src: Path) -> None:
    import auto_match
    if src.is_dir():
        src = next((src / f"{name}{x}" for x in (".cpp", ".c") if (src / f"{name}{x}").exists()), src / f"{name}.cpp")
    addr, size = symbol_addr(name)
    auto_match.integrate([(name, size, addr, src.read_text(encoding="utf-8"))])
    print(f"{name}: integrated from {src}")


def main() -> None:
    global EXCEPTIX_START, EXCEPTION_END
    args = sys.argv[1:]
    src = None
    if "--src" in args:
        i = args.index("--src")
        src = Path(args[i + 1])
        del args[i:i + 2]
    only_check = "--check" in args
    if "--order" in args:
        raise SystemExit(order_check())
    names = [a for a in args if not a.startswith("--")]
    if not names:
        raise SystemExit(__doc__)
    for name in names:
        text = DELINKS.read_text(encoding="utf-8")
        EXCEPTIX_START = header_range(text, ".exceptix")[0]
        EXCEPTION_END = header_range(text, ".exception")[1]
        # a C function has an exception-table record too (MSL __strtold, HoM r59): NAME.c as well as NAME.cpp
        ext = ".c" if (AUTO / f"{name}.c").exists() or (src is not None and src.suffix == ".c")             or (src is not None and src.is_dir() and (src / f"{name}.c").exists()) else ".cpp"
        cpp = AUTO / f"{name}{ext}"
        if not cpp.exists():
            if src is None:
                raise SystemExit(f"{name}: no {cpp.relative_to(ROOT)} (give --src)")
            if only_check:
                cpp = src / f"{name}{ext}" if src.is_dir() else src
            else:
                integrate(name, src)
                text = DELINKS.read_text(encoding="utf-8")
        own = next((b for b in delinks_blocks(text) if b[0] == f"src/auto/{name}{ext}"), None)
        if not own and not only_check:
            raise SystemExit(f"{name}: no delinks entry src/auto/{name}{ext}")
        if own and any(s in ranges_of(own[3]) for s in SECS):
            print(f"{name}: delinks entry already has exception ranges, skipped")
            continue
        xt, rec, words, er = find(name, text)
        et = None
        raw = b""
        if er:
            et = next((t for t in tables(text, ".exception") if t.start <= er[0] and er[1] <= t.end), None)
            if not et:
                raise SystemExit(f"{name}: .exception range {er[0]:#x}-{er[1]:#x} is not inside one data file")
            raw = et.bytes[er[0] - et.start:er[1] - et.start]
        plan = {}
        with tempfile.TemporaryDirectory() as tmp:
            errs = check(name, words, er, raw, compile_obj(cpp, Path(tmp)), plan)
        dcut = None
        if "data" in plan and not errs:
            try:
                dcut = data_cut(text, *plan["data"])
            except SystemExit as ex:
                errs.append(str(ex))
        desc = f".exceptix {rec:#010x}-{rec + 12:#010x}" + (f", .exception {er[0]:#010x}-{er[1]:#010x}" if er else "") \
            + (f", .data {dcut[1]:#010x}-{dcut[2]:#010x}" if dcut else "")
        if errs:
            print(f"{name}: REFUSED ({desc})\n  " + "\n  ".join(errs))
            continue
        print(f"{name}: object matches the table record ({desc})")
        if only_check:
            continue
        cuts = [(xt, rec, rec + 12)] + ([(et, er[0], er[1])] if er else [])
        defined, released = [], []
        for t, a, b in cuts:
            text = split(t, a, b, text, defined, released)
        # the function's own entry gets the two ranges
        own = next(b for b in delinks_blocks(text) if b[0] == f"src/auto/{name}{ext}")
        add = (sec_line(".exception", *er) if er else "") + sec_line(".exceptix", rec, rec + 12)
        if dcut:
            text = data_split(text, dcut, defined)
            own = next(b for b in delinks_blocks(text) if b[0] == f"src/auto/{name}{ext}")
            add += sec_line(".data", dcut[1], dcut[2])
            data_symbols(dcut, plan["ptrs"])
            data_relocs(er[0], plan["ptrs"])
        text = text[:own[2]] + add + text[own[2]:]
        DELINKS.write_text(text, encoding="utf-8", newline="\n")
        if (defined or released) and LCF_SYMBOLS.exists():
            lcf_update(defined, released)
        print(f"{name}: done; new data arrays {', '.join(defined) or '-'}"
              + (f"; data files emptied: {', '.join(n for n, _a in released)}" if released else ""))


def order_check() -> int:
    """mwld's EXCEPTION concatenates .exceptix in objects.txt order: every object with a .exceptix range must come
    in address order there (run after configure.py). Returns the exit code."""
    text = DELINKS.read_text(encoding="utf-8")
    want = {Path(p).stem + ".o": r[".exceptix"][0] for p, _a, _b, lines in delinks_blocks(text)
            if ".exceptix" in (r := ranges_of(lines))}
    objs = project.BUILD / "objects.txt"
    seen = [(want[n], n) for n in (Path(l.strip().strip('"')).name for l in objs.read_text(encoding="utf-8").splitlines())
            if n in want]
    bad = [(a, b) for a, b in zip(seen, seen[1:]) if a[0] > b[0]]
    for a, b in bad:
        print(f"ORDER: {a[1]} ({a[0]:#x}) before {b[1]} ({b[0]:#x}) in objects.txt")
    print(f"{len(seen)} .exceptix objects, " + ("in address order" if not bad else f"{len(bad)} out of order"))
    return 1 if bad else 0


def lcf_update(defined: list[str], released: list[tuple[str, int]]) -> None:
    """lcf_symbols.txt: a name a data file now defines goes; the name of a data file a split emptied (the whole
    range belongs to the function now) comes back as an absolute symbol, in address order."""
    def has(lines, n):
        return any(re.match(re.escape(n) + r"\s*=", l.strip()) for l in lines)
    lines = [l for l in LCF_SYMBOLS.read_text(encoding="utf-8").splitlines()
             if not any(has([l], n) for n in defined)]
    for n, ad in released:
        if has(lines, n):
            continue
        pos = len(lines)
        for k, l in enumerate(lines):
            m = re.fullmatch(r"data_([0-9a-f]{8}) = 0x[0-9a-f]+;", l.strip())
            if m and int(m.group(1), 16) < ad:
                pos = k + 1  # right after the last lower address
        lines.insert(pos, f"{n} = 0x{ad:08x};")
    LCF_SYMBOLS.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def split(t: Table, a: int, b: int, text: str, defined: list[str], released: list[tuple[str, int]]) -> str:
    """Cut [a, b) out of data file t: t keeps [t.start, a), a new file holds [b, t.end). Returns the new delinks."""
    blk = next(x for x in delinks_blocks(text) if (ROOT / x[0]).resolve() == t.path.resolve())
    rel = blk[0]
    if t.sec == ".exceptix":
        i, j = (a - t.start) // 4, (b - t.start) // 4
        before, after = t.words[:i], t.words[j:]
    else:
        i, j = a - t.start, b - t.start
        before, after = t.bytes[:i], t.bytes[j:]
    new_block = ""
    if before:
        kw = {"words": before} if t.sec == ".exceptix" else {"raw": before}
        t.path.write_text(render(t.sec, t.name, t.start, t.marker, externs=t.externs, **kw), encoding="utf-8",
                          newline="\n")
        new_block = f"{rel}:\n    complete\n" + sec_line(t.sec, t.start, a)
    else:
        t.path.unlink()
        released.append((t.name, t.start))
    if after:
        name = f"data_{b:08x}"
        path = DATA / f"{FILE_PREFIX[t.sec]}{b:08x}.c"
        kw = {"words": after} if t.sec == ".exceptix" else {"raw": after}
        path.write_text(render(t.sec, name, b, t.marker, externs=t.externs, **kw), encoding="utf-8", newline="\n")
        defined.append(name)
        new_block += ("\n" if new_block else "") + f"src/data/{path.name}:\n    complete\n" + sec_line(t.sec, b, t.end)
    return text[:blk[1]] + new_block + text[blk[2]:]


PLAIN = re.compile(r"^(?:static\s+)?(?:const\s+)?(u8|u16|u32)\s+(\w+)\[(\d*)\]\s*=\s*\{(.*?)\};", re.S | re.M)


def data_cut(text: str, addr: int, objdata: bytes):
    """The plain .data file (`uN name[] = {numbers};`) holding [addr, addr + len padded to 4): refuses unless its
    bytes there are the object's .data, the padding zero. Returns (path, a, b, start, end, bytes, name, marker)."""
    b_end = addr + len(objdata) + (-len(objdata) % 4)
    for path, _x, _y, lines in delinks_blocks(text):
        r = ranges_of(lines)
        if not (path.startswith("src/data/") and list(r) == [".data"]):
            continue
        s, e = r[".data"]
        if not s <= addr < e:
            continue
        if b_end > e:
            raise SystemExit(f".data {addr:#x}-{b_end:#x} runs past {path} (ends {e:#x})")
        t = (ROOT / path).read_text(encoding="utf-8")
        m = PLAIN.search(t)
        toks = [x.strip() for x in m.group(4).split(",") if x.strip()] if m else []
        if not m or not all(re.fullmatch(r"0[xX][0-9a-fA-F]+|\d+", x) for x in toks):
            raise SystemExit(f"{path}: not a plain numeric array (pointers?): not handled")
        fmt = {"u8": "<B", "u16": "<H", "u32": "<I"}[m.group(1)]
        raw = b"".join(struct.pack(fmt, int(x, 0)) for x in toks)
        if len(raw) != e - s:
            raise SystemExit(f"{path}: array is {len(raw):#x} bytes, delinks range {e - s:#x}")
        got = raw[addr - s:b_end - s]
        want = objdata + bytes(b_end - addr - len(objdata))
        if got != want:
            raise SystemExit(f".data at {addr:#x} is {got.hex()}, the object's .data {want.hex()}")
        marker = t.split("\n", 1)[0] if t.startswith("/* compiler:") else "/* compiler: 2.0/sp1p5 */"
        return path, addr, b_end, s, e, raw, m.group(2), marker
    raise SystemExit(f".data {addr:#x}: no plain data file holds it")


def _plain(name: str, start: int, raw: bytes, marker: str) -> str:
    if start % 4 == 0 and len(raw) % 4 == 0:
        decl = f"u32 {name}[{len(raw) // 4}] = {{" + ", ".join(f"0x{w:08X}" for w, in struct.iter_unpack("<I", raw)) + "};"
    elif start % 2 == 0 and len(raw) % 2 == 0:
        decl = f"u16 {name}[{len(raw) // 2}] = {{" + ", ".join(f"0x{h:04X}" for h, in struct.iter_unpack("<H", raw)) + "};"
    else:
        decl = f"u8 {name}[{len(raw)}] = {{" + ", ".join(f"0x{c:02X}" for c in raw) + "};"
    return "\n".join([marker, '#include "m2c.h"', "", decl, ""])


def _add_symbol(addr: int) -> None:
    """symbols.txt gets data_ADDR (kind:data(any)) when nothing starts there: dsd sizes a data symbol up to the
    next one, and a file boundary inside a symbol is refused."""
    lines = SYMBOLS.read_text(encoding="utf-8").splitlines()
    if any(re.search(rf"addr:0x{addr:08x}\b", l) for l in lines):
        return
    pos = len(lines)
    for k, l in enumerate(lines):
        m = re.search(r"addr:0x([0-9a-f]{8})", l)
        if m and int(m.group(1), 16) > addr:
            pos = k
            break
    lines.insert(pos, f"data_{addr:08x} kind:data(any) addr:0x{addr:08x}")
    SYMBOLS.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def data_symbols(cut, ptrs) -> None:
    """symbols.txt: the data symbol that ran over [a, b) is sized to stop at a (kind:data(byte[N])), and the object's
    own local name for its .data (mwcc's `@9`) is declared `local` at a: dsd's check finds that name in the link, and
    a relocation needs a symbol at its target (HoM func_0202f470, 2026-12-08)."""
    _path, a, b, *_rest = cut
    lines = SYMBOLS.read_text(encoding="utf-8").splitlines()
    rows = sorted(((int(m.group(1), 16), k) for k, l in enumerate(lines)
                   if (m := re.search(r"addr:0x([0-9a-f]{8})", l))), key=lambda x: x[0])
    prev = [k for ad, k in rows if ad < a]
    if prev:
        k = prev[-1]
        m = re.match(r"(\S+) kind:data\(any\) addr:0x([0-9a-f]{8})(.*)$", lines[k])
        if m:
            lines[k] = f"{m.group(1)} kind:data(byte[{a - int(m.group(2), 16)}]) addr:0x{m.group(2)}{m.group(3)}"
    names = sorted({sym for _o, p, sym in ptrs if p == a})
    if names and not any(re.search(rf"addr:0x{a:08x}\b", l) for l in lines):
        k = next((k for ad, k in rows if ad > a), len(lines))
        size = len(cut[5][a - cut[3]:b - cut[3]].rstrip(b"\0")) + 1  # the string and its terminator
        lines.insert(k, f"{names[0]} kind:data(byte[{size}]) addr:0x{a:08x} local")
    SYMBOLS.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def data_relocs(start: int, ptrs) -> None:
    """relocs.txt: the table's pointers (unaligned inside .exception, so dsd never recorded them) as `load`
    relocations: the delinked original then carries the same relocation as the object."""
    lines = RELOCS.read_text(encoding="utf-8").splitlines()
    for off, p, _sym in ptrs:
        frm = start + off
        if any(l.startswith(f"from:0x{frm:08x} ") for l in lines):
            continue
        new = f"from:0x{frm:08x} kind:load to:0x{p:08x} module:main"
        k = next((k for k, l in enumerate(lines) if (m := re.match(r"from:0x([0-9a-f]+)", l)) and int(m.group(1), 16) > frm),
                 len(lines))
        lines.insert(k, new)
    RELOCS.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def data_split(text: str, cut, defined: list[str]) -> str:
    """Cut [a, b) out of the plain .data file: the file keeps [start, a), a new main_data_B.c holds [b, end)."""
    path, a, b, s, e, raw, name, marker = cut
    blk = next(x for x in delinks_blocks(text) if x[0] == path)
    before, after = raw[:a - s], raw[b - s:]
    new_block = ""
    if before:
        (ROOT / path).write_text(_plain(name, s, before, marker), encoding="utf-8", newline="\n")
        new_block = f"{path}:\n    complete\n" + sec_line(".data", s, a)
    else:
        (ROOT / path).unlink()
    if after:
        nm = f"data_{b:08x}"
        (DATA / f"main_data_{b:08x}.c").write_text(_plain(nm, b, after, marker), encoding="utf-8", newline="\n")
        defined.append(nm)
        new_block += ("\n" if new_block else "") + f"src/data/main_data_{b:08x}.c:\n    complete\n" \
            + sec_line(".data", b, e)
        _add_symbol(b)
    return text[:blk[1]] + new_block + text[blk[2]:]


EXCEPTION_END = 0

if __name__ == "__main__":
    main()
