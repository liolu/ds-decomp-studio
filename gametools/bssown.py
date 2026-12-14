"""Function-local statics: give their .bss word(s) to the function's own file.

A draft that keeps the SDK's `static BOOL isInitialized;` inside the function compiles to the game's code only with
the static local (an `extern` or file-level global allocates registers differently: HoM OS_InitLock, 8 diffs). Its
object then carries a .bss of its own, and the pool word that points at it differs from the game unless the
function's delinks entry also owns that .bss range. While the function was unmatched the range was declared by a
datagen/bssgen file (src/data/<mod>_bss_<addr>.c): this module finds the range in the game (the target relocation at
the same .text offset as the draft's relocation to its .bss), cuts it out of that file and returns the delinks line.

  claim(name, addr, source, profile, delinks) -> "    .bss        start:.. end:..\\n" or ""   (called by integrate)
  python bssown.py NAME FILE [PROFILE]        dry run: prints what claim would cut
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

LOCAL_STATIC = re.compile(r"^[ \t]+static\s+[^(;]*;", re.M)  # an indented `static` declaration: inside a body
ENTRY = re.compile(r"^(src/data/(\S+_bss)_[0-9a-f]+(?:_[0-9a-f]+)?\.c):\n((?:[ \t]+.*\n)+)", re.M)
DECL = re.compile(r"^(?:static\s+)?(u8|u16|u32|s8|s16|s32|char)\s+(\w+)\s*\[\s*(\d+|0x[0-9a-fA-F]+)\s*\]\s*;\s*$")
SIZE = {"u8": 1, "s8": 1, "char": 1, "u16": 2, "s16": 2, "u32": 4, "s32": 4}


def wants(source: str) -> bool:
    return bool(LOCAL_STATIC.search(source))


def obj_bss(obj: Path) -> tuple[dict[str, tuple[int, int]], list[tuple[int, str]]]:
    """({.bss symbol: (offset, size)}, [(.text offset, symbol) of the relocations to them])."""
    t = subprocess.run(["arm-none-eabi-objdump", "-t", str(obj)], capture_output=True, text=True).stdout
    syms = {}
    for line in t.splitlines():
        m = re.match(r"([0-9a-f]+)\s+\S*\s+\S*\s*(\.bss|\.sbss|COMMON)\s+([0-9a-f]+)\s+(\S+)$", line)
        if m and m.group(4) not in (".bss", ".sbss"):
            syms[m.group(4)] = (int(m.group(1), 16), int(m.group(3), 16))
    r = subprocess.run(["arm-none-eabi-objdump", "-r", str(obj)], capture_output=True, text=True).stdout
    rel, sec = [], ""
    for line in r.splitlines():
        ms = re.match(r"RELOCATION RECORDS FOR \[(\S+)\]", line)
        if ms:
            sec = ms.group(1)
        m = re.match(r"([0-9a-f]+)\s+R_ARM_\w+\s+(\S+)", line)
        if m and sec == ".text":
            s = re.sub(r"[+-]0x[0-9a-f]+$", "", m.group(2))
            if s in (".bss", ".sbss"):
                # mwcc points a local static's pool word at the section symbol: the addend gives the symbol
                ad = re.search(r"\+0x([0-9a-f]+)$", m.group(2))
                at = int(ad.group(1), 16) if ad else 0
                s = next((n for n, (o, _z) in syms.items() if o == at), s)
            if s in syms or s in (".bss", ".sbss"):
                rel.append((int(m.group(1), 16), s))
    return syms, rel


def target_range(name: str, addr: int, source: str, profile: str, names: dict | None = None) -> tuple[int, int] | None:
    import workbench as wb
    body = re.sub(r"^\s*/\*\s*compiler:.*?\*/\n", "", source)
    _b, _msg, obj, tmp = wb.compile_one(body, profile)
    try:
        if obj is None:
            return None
        syms, rel = obj_bss(obj)
        if not rel:
            return None
        tgt = {f - addr: to for f, _k, to, _m in wb.relocs_in(addr, addr + 0x100000)}
        lo = hi = None
        total = sum(sz for _o, sz in syms.values()) or None
        for off, s in rel:
            to = tgt.get(off)
            if to is None:
                return None
            o = syms.get(s, (0, 0))[0]  # a relocation to the section symbol: its addend is not read, offset 0
            base = to - o
            if names is not None and s in syms:
                names[to] = s
            if lo is not None and base != lo:
                return None  # two .bss symbols that do not keep the object's layout in the game
            lo = base
        size = total or 4
        hi = lo + ((size + 3) & ~3) if size >= 4 else lo + size
        return lo, hi
    finally:
        tmp.cleanup()


def cut(delinks: Path, root: Path, lo: int, hi: int, write: bool) -> str | None:
    """Removes [lo, hi) from the bss data file that holds it. Returns an error text, None when done."""
    text = delinks.read_text(encoding="utf-8")
    for m in ENTRY.finditer(text):
        b = re.search(r"\.bss\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)", m.group(3))
        if not b:
            continue
        s, e = int(b.group(1), 16), int(b.group(2), 16)
        if not (s <= lo and hi <= e):
            continue
        if lo != s and hi != e:
            return f"0x{lo:08x}-0x{hi:08x} is in the middle of {m.group(1)}: not cut (split by hand)"
        src = root / m.group(1)
        lines = src.read_text(encoding="utf-8").splitlines(keepends=True)
        at, keep, gone = s, [], []
        for line in lines:
            d = DECL.match(line.strip())
            if not d:
                keep.append(line)
                continue
            n = int(d.group(3), 0) * SIZE[d.group(1)]
            if lo <= at and at + n <= hi:
                gone.append(d.group(2))
            elif at < hi and lo < at + n:
                return f"{d.group(2)} in {m.group(1)} straddles 0x{lo:08x}-0x{hi:08x}: not cut"
            else:
                keep.append(line)
            at += n
        if at != e:
            return f"{m.group(1)} declares 0x{at - s:x} bytes for a 0x{e - s:x} range: not cut"
        if not gone:
            return f"nothing declared at 0x{lo:08x} in {m.group(1)}"
        if write:
            # the old file is not touched (a rolled-back delinks.txt still lists it): clean_orphans() drops it
            if (s, e) == (lo, hi):
                text = text[:m.start()] + text[m.end():]
            else:
                ns, ne = (hi, e) if lo == s else (s, lo)
                rel = f"src/data/{m.group(2)}_{ns:08x}.c" if ns != s else f"src/data/{m.group(2)}_{ns:08x}_{ne:08x}.c"
                if (root / rel).exists():
                    rel = f"src/data/{m.group(2)}_{ns:08x}_{ne:08x}.c"
                (root / rel).write_text("".join(keep), encoding="utf-8", newline="\n")
                entry = m.group(0).replace(m.group(1), rel, 1).replace(b.group(0), f".bss        start:0x{ns:08x} end:0x{ne:08x}")
                text = text[:m.start()] + entry + text[m.end():]
            delinks.write_text(re.sub(r"\n{3,}", "\n\n", text), encoding="utf-8", newline="\n")
        return None
    return f"no src/data bss file holds 0x{lo:08x}-0x{hi:08x}"


def rename(symbols: Path, root: Path, names: dict[int, str], dry: bool) -> str | None:
    """symbols.txt must name each claimed word as the object does (`isInitialized$14`), or dsd's check_symbols
    fails. Refused when another source still uses the old name (it would no longer link)."""
    t = symbols.read_text(encoding="utf-8")
    for a, new in names.items():
        m = re.search(rf"^(\S+) (kind:bss\S*) addr:0x{a:08x}\b(.*)$", t, re.M)
        if not m or m.group(1) == new and "local" in m.group(3):
            continue
        old = m.group(1)
        users = [] if old == new else [p for p in (root / "src").rglob("*.c*") if "_bss_" not in p.name
                                       and re.search(rf"\b{re.escape(old)}\b",
                                                     p.read_text(encoding="utf-8", errors="replace"))]
        if users:
            return f"{old} is used by {users[0].relative_to(root).as_posix()}: not renamed to {new}"
        # a static is a local symbol of its object: dsd's check_symbols wants `local` too
        t = t[:m.start()] + f"{new} {m.group(2)} addr:0x{a:08x}{m.group(3)}{'' if 'local' in m.group(3) else ' local'}" + t[m.end():]
    if not dry:
        symbols.write_text(t, encoding="utf-8", newline="\n")
    return None


def clean_orphans(root: Path, delinks_files: list[Path]) -> list[str]:
    """Delete the src/data bss files no delinks.txt lists any more (cut by claim); returns their paths (for git add)."""
    listed = set()
    for d in delinks_files:
        listed |= set(re.findall(r"^(src/data/\S+_bss_[0-9a-f_]+\.c):", d.read_text(encoding="utf-8"), re.M))
    gone = []
    for p in (root / "src" / "data").glob("*_bss_*.c"):
        rel = p.relative_to(root).as_posix()
        if rel not in listed:
            p.unlink()
            gone.append(rel)
    # and the shortened copies claim wrote, still untracked: the commit must add them
    new = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "src/data"], cwd=root,
                         capture_output=True, text=True).stdout.split()
    return gone + [n for n in new if n in listed]


def claim(name: str, addr: int, source: str, profile: str, delinks: Path, root: Path) -> str:
    if not wants(source):
        return ""
    names: dict[int, str] = {}
    r = target_range(name, addr, source, profile, names)
    if not r:
        return ""
    err = rename(delinks.parent / "symbols.txt", root, names, dry=True) or cut(delinks, root, *r, write=True)
    if err:
        print(f"bssown: {name}: {err}", file=sys.stderr)
        return ""
    rename(delinks.parent / "symbols.txt", root, names, dry=False)
    return "    .bss        start:0x%08x end:0x%08x\n" % r


def main():
    import workbench as wb
    import auto_match as am
    name, path = sys.argv[1], Path(sys.argv[2])
    src = path.read_text(encoding="utf-8")
    m = re.match(r"/\*\s*compiler:\s*(.*?)\s*\*/", src)
    prof = sys.argv[3] if len(sys.argv) > 3 else (m.group(1) if m else f"{am.COMPILERS[0][0]} {am.COMPILERS[0][1]}".strip())
    wb.select_module(name)
    f = wb.function(name)
    if not wants(src):
        return print(name, "no function-local static")
    r = target_range(name, f["addr"], src, prof)
    if not r:
        return print(name, "no .bss relocation paired with the game")
    print(name, f".bss 0x{r[0]:08x}-0x{r[1]:08x}", cut(am.DELINKS, wb.ROOT, *r, write=False) or "cuttable")


if __name__ == "__main__":
    main()
