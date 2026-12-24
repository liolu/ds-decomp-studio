"""`-Cpp_exceptions on` matches: give the function its .exceptix entry and .exception record.

A C++ (or MSL C) function built with exceptions on emits a 12-byte .exceptix entry (function, size word, action) and,
when the action is not inline, an .exception record. While the function was unmatched both were held by the word
arrays of src/data/<mod>_exceptix_<addr>.c / <mod>_exception_<addr>.c; integrate placed the function's own copies
after them, so the whole module shifted (HoM func_0202f3f8 = operator new: +0x20 in main and every overlay).
This module finds the entry whose first word is the function, the record its action word points at, cuts both
ranges out of the data arrays (splitting a file in two when the range is inside it) and returns the delinks lines.
Old files are left on disk until clean_orphans() (workbench commit), so a rolled-back delinks.txt stays consistent.

  claim(name, addr, source, profile, delinks, root) -> delinks lines or ""   (called by auto_match.integrate)
  python ehown.py NAME FILE [PROFILE]     dry run
"""
from __future__ import annotations

import re
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ARRAY = re.compile(r"((?:__declspec\(\w+\)\s*)?(?:const\s+)?u32\s+)(\w+)\[(\d+)\]\s*=\s*\{(.*?)\};", re.S)


def header_range(delinks: Path, sec: str) -> tuple[int, int] | None:
    head = delinks.read_text(encoding="utf-8").split("\n\n", 1)[0]
    m = re.search(rf"^\s+{re.escape(sec)}\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)", head, re.M)
    return (int(m.group(1), 16), int(m.group(2), 16)) if m else None


def obj_sizes(obj: Path) -> dict[str, int]:
    h = subprocess.run(["arm-none-eabi-objdump", "-h", str(obj)], capture_output=True, text=True).stdout
    out = {}
    for m in re.finditer(r"^\s*\d+\s+(\.exceptix|\.exception)\s+([0-9a-f]+)", h, re.M):
        out[m.group(1)] = out.get(m.group(1), 0) + int(m.group(2), 16)
    return out


def main_bytes(addr: int, size: int) -> bytes:
    """Bytes of the main module (probe_compiler.target_bytes reads the module selected last, maybe an overlay)."""
    import project
    base = project.arm9_base()
    data = (project.EXTRACT / "arm9" / "arm9.bin").read_bytes()
    return data[addr - base: addr - base + size]


def ranges(name: str, addr: int, source: str, profile: str, delinks: Path) -> list[tuple[str, int, int]] | str:
    import workbench as wb
    import probe_compiler as pc
    if "-Cpp_exceptions on" not in profile:
        return []
    ix, ex = header_range(delinks, ".exceptix"), header_range(delinks, ".exception")
    if not ix:
        return []
    body = re.sub(r"^\s*/\*\s*compiler:.*?\*/\n", "", source)
    _b, _m, obj, tmp = wb.compile_one(body, profile)
    try:
        if obj is None:
            return "does not compile"
        sz = obj_sizes(obj)
    finally:
        tmp.cleanup()
    nix = sz.get(".exceptix", 0)
    if not nix:
        return []
    if nix != 12:
        return f".exceptix of 0x{nix:x} bytes (several functions): not handled"
    tbl = main_bytes(ix[0], ix[1] - ix[0])
    hits = [ix[0] + o for o in range(0, len(tbl) - 11, 12) if struct.unpack_from("<I", tbl, o)[0] == addr]
    ent = hits[0] if hits else None
    if len(hits) > 1:  # overlays loaded at the same address: which entry is this one's is not known from the address
        return f"{len(hits)} .exceptix entries for 0x{addr:08x}"
    if ent is None:
        return f"no .exceptix entry for 0x{addr:08x}"
    out = [(".exceptix", ent, ent + 12)]
    act = struct.unpack_from("<I", tbl, ent - ix[0] + 8)[0]
    nex = sz.get(".exception", 0)
    if nex:
        if not ex or not ex[0] <= act < ex[1]:
            return f"the object has an .exception record, the game's action word 0x{act:08x} is inline"
        out.append((".exception", act, act + ((nex + 3) & ~3)))
    return out


def split_words(body: str) -> list[str]:
    """Top-level comma list of an initializer."""
    items, depth, cur = [], 0, ""
    for ch in body:
        if ch in "({[":
            depth += 1
        elif ch in ")}]":
            depth -= 1
        if ch == "," and depth == 0:
            items.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        items.append(cur.strip())
    return items


def fmt(prefix: str, name: str, words: list[str]) -> str:
    rows = [", ".join(words[i:i + 4]) for i in range(0, len(words), 4)]
    return f"{prefix}{name}[{len(words)}] = {{\n    " + ",\n    ".join(rows) + "\n};"


def cut(delinks: Path, root: Path, sec: str, lo: int, hi: int, symbols: dict[int, str], write: bool) -> str | None:
    text = delinks.read_text(encoding="utf-8")
    pat = re.compile(r"^(src/data/(\S+?)_([0-9a-f]{8})\.c):\n((?:[ \t]+.*\n)+)", re.M)
    for m in pat.finditer(text):
        b = re.search(rf"{re.escape(sec)}\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)", m.group(4))
        if not b:
            continue
        s, e = int(b.group(1), 16), int(b.group(2), 16)
        if not (s <= lo and hi <= e):
            continue
        if (lo - s) % 4 or (hi - s) % 4:
            return f"0x{lo:08x}-0x{hi:08x} not word aligned in {m.group(1)}"
        src = (root / m.group(1)).read_text(encoding="utf-8")
        arrays = list(ARRAY.finditer(src))
        if len(arrays) != 1:
            return f"{m.group(1)}: {len(arrays)} u32 arrays, expected one"
        a = arrays[0]
        words = split_words(a.group(4))
        if len(words) * 4 != e - s:
            return f"{m.group(1)}: {len(words)} words for a 0x{e - s:x} range"
        i, j = (lo - s) // 4, (hi - s) // 4
        before, after = words[:i], words[j:]
        if not write:
            return None
        # (start, end, words, array name); every piece is a NEW file (the old one stays for a rollback)
        pieces = []
        if before:
            pieces.append((s, lo, before, a.group(2)))
        if after:
            pieces.append((hi, e, after, symbols.get(hi, f"data_{hi:08x}")))
        head, tail = src[:a.start()], src[a.end():]
        entries = []
        for ps, pe, w, nm in pieces:
            rel = f"src/data/{m.group(2)}_{ps:08x}.c"
            if (root / rel).exists():
                rel = f"src/data/{m.group(2)}_{ps:08x}_{pe:08x}.c"
            (root / rel).write_text(head + fmt(a.group(1), nm, w) + tail, encoding="utf-8", newline="\n")
            line = f"{sec}{' ' * max(1, 12 - len(sec))}start:0x{ps:08x} end:0x{pe:08x}"
            entries.append(m.group(0).replace(m.group(1), rel, 1).replace(b.group(0), line))
        text = text[:m.start()] + "\n".join(entries) + text[m.end():]
        delinks.write_text(re.sub(r"\n{3,}", "\n\n", text), encoding="utf-8", newline="\n")
        return None
    # nobody's range (a game whose exception data was never written as arrays: Valkyrie Profile): nothing to cut
    held = re.findall(rf"^[ \t]+{re.escape(sec)}\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)", text.split("\n\n", 1)[-1], re.M)
    if not any(int(s, 16) < hi and lo < int(e, 16) for s, e in held):
        return None
    return f"no src/data file holds {sec} 0x{lo:08x}-0x{hi:08x}"


def symbol_names(symbols: Path) -> dict[int, str]:
    out = {}
    for m in re.finditer(r"^(\S+) kind:data\S* addr:0x([0-9a-f]+)", symbols.read_text(encoding="utf-8"), re.M):
        out.setdefault(int(m.group(2), 16), m.group(1))
    return out


def claim(name: str, addr: int, source: str, profile: str, delinks: Path, root: Path) -> str:
    if delinks.parent.parent.name == "overlays":
        return ""  # its tables are in the main module, and dsd refuses one file in two modules
    r = ranges(name, addr, source, profile, delinks)
    if isinstance(r, str):
        print(f"ehown: {name}: {r}", file=sys.stderr)
        return ""
    if not r:
        return ""
    syms = symbol_names(delinks.parent / "symbols.txt")
    for sec, lo, hi in r:  # all or nothing: check every cut first
        err = cut(delinks, root, sec, lo, hi, syms, write=False)
        if err:
            print(f"ehown: {name}: {err}", file=sys.stderr)
            return ""
    for sec, lo, hi in r:
        cut(delinks, root, sec, lo, hi, syms, write=True)
    symfile = delinks.parent / "symbols.txt"  # mwcc emits its record as a local symbol: dsd check symbols compares that
    text = symfile.read_text(encoding="utf-8")
    at = "|".join(f"{lo:08x}" for _sec, lo, _hi in r)
    fixed = re.sub(rf"^(@E[TX]@\S+ kind:data\S* addr:0x(?:{at}))$", r"\1 local", text, flags=re.M)
    if fixed != text:
        symfile.write_text(fixed, encoding="utf-8", newline="\n")
    lines = "".join(f"    {sec}{' ' * max(1, 12 - len(sec))}start:0x{lo:08x} end:0x{hi:08x}\n" for sec, lo, hi in r)
    return lines


def clean_orphans(root: Path, delinks_files: list[Path]) -> list[str]:
    """Deletes the exception data files no delinks.txt lists any more; returns them + the new untracked ones."""
    listed = set()
    for d in delinks_files:
        listed |= set(re.findall(r"^(src/data/\S+_excepti(?:on|x)_[0-9a-f_]+\.c):", d.read_text(encoding="utf-8"), re.M))
    gone = []
    for p in list((root / "src" / "data").glob("*_exception_*.c")) + list((root / "src" / "data").glob("*_exceptix_*.c")):
        rel = p.relative_to(root).as_posix()
        if rel not in listed:
            p.unlink()
            gone.append(rel)
    new = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "src/data"], cwd=root,
                         capture_output=True, text=True).stdout.split()
    return gone + [n for n in new if n in listed]


def main():
    import workbench as wb
    import auto_match as am
    name, path = sys.argv[1], Path(sys.argv[2])
    src = path.read_text(encoding="utf-8")
    m = re.match(r"/\*\s*compiler:\s*(.*?)\s*\*/", src)
    prof = sys.argv[3] if len(sys.argv) > 3 else (m.group(1) if m else "2.0/sp1p5")
    wb.select_module(name)
    f = wb.function(name)
    r = ranges(name, f["addr"], src, prof, am.DELINKS)
    print(name, r)
    if isinstance(r, list):
        syms = symbol_names(am.DELINKS.parent / "symbols.txt")
        for sec, lo, hi in r:
            print(" ", sec, hex(lo), hex(hi), cut(am.DELINKS, wb.ROOT, sec, lo, hi, syms, write=False) or "cuttable")


if __name__ == "__main__":
    main()
