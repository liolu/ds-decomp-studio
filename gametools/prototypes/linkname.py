"""linkname.py NAME FILE [PROFILE] [--write] | --dir DIR [--write] : give a judged MATCH the link names of THIS game.

A draft cloned from another game (clone_match, donors, old sweeps) keeps that game's names for its callees and data
(`func_0204f140` there is `func_0200ca2c` here). The judge masks bl targets and pool words, so it says MATCH; the
link then fails with `Undefined : "func_0204f140"` and submit-many drops the file (HoM r59 2026-12-13: 7 of 18 refused
drafts). A MATCH has the target's layout, so each relocation of the compiled object sits at the same offset as one of
the target's (config relocs.txt): an undefined name is renamed to the symbol the target relocation points to.
  - no symbol at that exact address (a pointer into the middle of an object, `data_ov003_020ab05b`): the name becomes an
    absolute symbol in config/<v>/arm9/lcf_symbols.txt, as linkfix does for labels;
  - an `SDK_*` linker constant (`SDK_SYS_STACKSIZE`): the target pool word gives its value, same file.
Without --write it only prints the plan. Run before submit-many on a folder of matches (`--dir DIR`).
Technique id: linkfix. Origin: Heroes of Mana r59 (2026-12-14)."""
import re
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import project  # noqa: E402
import workbench as wb  # noqa: E402
import probe_compiler as pc  # noqa: E402
from linkfix import symbol_table  # noqa: E402

LCF = project.ARM9 / "lcf_symbols.txt"


def known_names(tab):
    names = {n for n, _k in tab.values()}
    if LCF.exists():
        names |= set(re.findall(r"^(\S+)\s*=", LCF.read_text(encoding="utf-8"), re.M))
    return names


def module_ov(module: str):
    m = re.match(r"overlay\((\d+)\)", module)
    if m:
        return int(m.group(1))
    return -1 if module == "itcm" else None


def obj_relocs(obj: Path) -> list[tuple[int, str, str]]:
    """(offset in .text, type, symbol) of the compiled object."""
    r = subprocess.run(["arm-none-eabi-objdump", "-r", str(obj)], capture_output=True, text=True)
    out, sec = [], ""
    for line in r.stdout.splitlines():
        ms = re.match(r"RELOCATION RECORDS FOR \[(\S+)\]", line)
        if ms:
            sec = ms.group(1)
        m = re.match(r"([0-9a-f]+)\s+(R_ARM_\w+)\s+(\S+)", line)
        if m and sec == ".text":
            # objdump appends the addend: `f-0x00000008` (bl), `obj+0x00000028` (a field of a local object)
            out.append((int(m.group(1), 16), m.group(2), re.sub(r"[+-]0x[0-9a-f]+$", "", m.group(3))))
    return out


def pool_offsets(code: bytes) -> set[int]:
    """Offsets of the words ARM `ldr rX, [pc, #imm]` loads (the literal pool)."""
    out = set()
    for o in range(0, len(code) - 3, 4):
        w = struct.unpack_from("<I", code, o)[0]
        if (w & 0x0F7F0000) == 0x051F0000 and (w >> 28) != 0xF:
            imm = w & 0xFFF
            t = o + 8 + (imm if w & (1 << 23) else -imm)
            if 0 <= t <= len(code) - 4:
                out.add(t)
    return out


def constant_diffs(objbytes: bytes, addr: int, size: int, ours: set[int], theirs: set[int]) -> list[str]:
    """Pool words that are plain numbers on both sides but differ: the judge masks every pool word, so a wrong
    address written as a literal (HoM OS_InitThread: 0x027E00A0 for SDK_SECTION_ARENA_DTCM_START = 0x027e1060)
    judges MATCH and fails at build."""
    sec = next((x for x in wb.elf_sections(objbytes) if x["name"] == ".text"), None)
    if sec is None:
        return []
    mine = objbytes[sec["off"]:sec["off"] + sec["size"]]
    game = pc.target_bytes(addr, size)
    out = []
    for o in sorted(pool_offsets(mine) & pool_offsets(game)):
        if o in ours or o in theirs:
            continue
        a, b = struct.unpack_from("<I", mine, o)[0], struct.unpack_from("<I", game, o)[0]
        if a != b:
            out.append(f"+0x{o:x}: 0x{a:08x} here, 0x{b:08x} in the game")
    return out


def plan(name: str, src: str, prof: str, tab, names) -> tuple[dict, list[str], str]:
    """({old: new}, [lcf lines], message)"""
    wb.select_module(name)
    addr = next((a for (ov, a), (n, _k) in tab.items() if n == name), None)
    if addr is None:
        return {}, [], "no symbol " + name
    body = re.sub(r"^\s*/\*\s*compiler:.*?\*/\n", "", src)
    _b, msg, obj, tmp = wb.compile_one(body, prof)
    if obj is None:
        return {}, [], "compile failed: " + msg[:200]
    defined = set(re.findall(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;]*\)\s*\{", body, re.M))
    tgt = {f - addr: (k, to, mod) for f, k, to, mod in wb.relocs_in(addr, addr + 0x100000)}
    ren, lcf, swap = {}, [], {}
    size = next((x.get("size") for x in [wb.function(name)]), 0) or 0
    rel = obj_relocs(obj)
    consts = constant_diffs(_b, addr, size, {o for o, _t, _s in rel}, set(tgt)) if _b and size else []
    lcfnames = set(re.findall(r"^(\S+)\s*=", LCF.read_text(encoding="utf-8"), re.M)) if LCF.exists() else set()
    for off, _typ, sym in rel:
        # SDK_* linker constants live in dtcm/itcm symbols.txt (SDK_AUTOLOAD_DTCM_START) but are only defined at link
        # when lcf_symbols.txt names them: "known" is not enough for them
        known = sym in lcfnames if sym.startswith("SDK_") else sym in names
        if known and not sym.startswith("SDK_") and off in tgt:
            # a known name at the wrong pool slot: the target relocation names another symbol (HoM
            # func_ov123_0207086c: two stores whose variables are swapped -> pool words swapped, 5 bytes)
            _k, to, mod = tgt[off]
            other = tab.get((module_ov(mod), to)) or tab.get((None, to))
            if other and other[0] != sym:
                swap[sym] = other[0]
            continue
        if known or sym in defined or sym.startswith((".", "@")) or sym in ren or re.search(
                r"^(?!extern)(?:static\s+)?[A-Za-z_][\w \t\*]*\b" + re.escape(sym) + r"\s*(?:\[[^\]]*\])*\s*[=;]", body, re.M):
            continue
        hit = tgt.get(off)
        if hit is None:
            # a pool word with no target relocation: a linker constant (SDK_SYS_STACKSIZE) or a plain number
            word = struct.unpack("<I", pc.target_bytes(addr + off, 4))[0]
            named = re.search(r"_([0-9a-f]{8})$", sym)
            # SDK_* linker constant, or a pointer into the middle of an object that dsd did not list as a relocation
            # (HoM data_ov003_020ab05b): the word itself, when it is the address the name says
            if sym.startswith("SDK_") or (named and int(named.group(1), 16) == word):
                lcf.append(f"{sym} = 0x{word:08x};")
            continue
        _k, to, mod = hit
        if sym.startswith("SDK_"):
            lcf.append(f"{sym} = 0x{to:08x};")
            continue
        new = tab.get((module_ov(mod), to)) or tab.get((None, to))
        if new and new[0] != sym:
            ren[sym] = new[0]
        elif not new:
            lcf.append(f"{sym} = 0x{to:08x};")
    tmp.cleanup()
    # only a permutation of names the source uses is safe to apply as a rename (a swap, a 3-cycle...): the bytes
    # stay the same and the pool words then follow the game; anything else is reported, not applied
    if swap and set(swap) == set(swap.values()):
        ren.update({k: v for k, v in swap.items()})
    elif swap:
        consts.append("pool words name other symbols: " + ", ".join(f"{a} -> {b}" for a, b in swap.items()))
    return ren, lcf, ("literal pool constants differ: " + "; ".join(consts)) if consts else ""


def apply(path: Path, ren: dict, lcf: list[str]):
    t = path.read_text(encoding="utf-8-sig")
    cyc = {k: v for k, v in ren.items() if v in ren}  # swapped names: rename through placeholders, keep declarations
    for i, k in enumerate(cyc):
        t = re.sub(r"\b" + re.escape(k) + r"\b", f"@@LINKNAME{i}@@", t)
    for i, k in enumerate(cyc):
        t = t.replace(f"@@LINKNAME{i}@@", cyc[k])
    for old, new in ((o, n) for o, n in ren.items() if o not in cyc):
        if re.search(r"\b" + re.escape(new) + r"\b", t):
            # both names in the file (the draft declared the right one too): drop the old declaration line
            t = re.sub(r"^[^\n;{}]*\b" + re.escape(old) + r"\b[^\n;{}]*;\n", "", t, count=1, flags=re.M)
        t = re.sub(r"\b" + re.escape(old) + r"\b", new, t)
    path.write_text(t, encoding="utf-8", newline="\n")
    if lcf:
        old = LCF.read_text(encoding="utf-8") if LCF.exists() else ""
        add = [l for l in lcf if l.split(" =")[0] not in re.findall(r"^(\S+)\s*=", old, re.M)]
        if add:
            LCF.write_text(old.rstrip("\n") + "\n" + "\n".join(add) + "\n", encoding="utf-8", newline="\n")


def main():
    a = [x for x in sys.argv[1:] if x != "--write"]
    write = "--write" in sys.argv
    tab = symbol_table()
    names = known_names(tab)
    if a[0] == "--dir":
        files = sorted(Path(a[1]).glob("*.c")) + sorted(Path(a[1]).glob("*.cpp"))
        jobs = [(f.stem, f, None) for f in files]
    else:
        jobs = [(a[0], Path(a[1]), a[2] if len(a) > 2 else None)]
    for n, f, prof in jobs:
        src = f.read_text(encoding="utf-8-sig")
        m = re.match(r"\s*/\*\s*compiler:\s*(.*?)\s*\*/", src)
        prof = prof or (m.group(1) if m else "2.0/sp1p5")
        ren, lcf, msg = plan(n, src, prof, tab, names)
        if msg or ren or lcf:
            print(n, msg, ren, lcf)
        if write and (ren or lcf):
            apply(f, ren, lcf)


if __name__ == "__main__":
    main()
