#!/usr/bin/env python3
"""Gives their real names to the float / double / 64-bit helpers of the compiler's runtime (_fadd, _fls, _dleq...).

    python <studio>/gametools/prototypes/fpnames.py             # the table only
    python <studio>/gametools/prototypes/fpnames.py --apply     # rename, rebuild, undo everything if the ROM differs

Why it matters: m2c turns `bl _fls` + `bhs` into `a < b` by the NAME of the helper. With `func_020d8b9c` it reads a flag
nobody set and gives up ("Read from unset register $hi"), and `func_020d9184(x)` stays a call instead of `(f32) x`.
Hotel Dusk 2026-12-24: 213 -> 629 of its 673 functions without a draft can be drafted, by these names alone.

How: the same bytes (branch offsets left out) as a helper that already has its name in another game of the
monorepo; then the comparisons no game names, by their place (the runtime is one object, always in the same order).
"""
import argparse
import collections
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import find_culprits as fc  # noqa: E402
import names  # noqa: E402
import project  # noqa: E402
from pipeline_lock import journal_begin, journal_created, journal_end, pipeline_lock  # noqa: E402

REAL = re.compile(r"_[fd](add|sub|rsub|mul|div|rdiv|sqrt|rnd|flt|fltu|fix|fixu|ls|gr|leq|geq|eq|neq)|_f2d|_d2f"
                  r"|_ll_(mod|div|udiv|umod|ufrom_d|sfrom_d|uto_[fd]|sto_[fd])|_[su]32_div_f")
SYM = re.compile(r"^(\S+) kind:function\(arm,size=(0x[0-9a-f]+)[^)]*\) addr:(0x[0-9a-f]+)", re.M)
# (name before, size of the unknown one, its name)
AFTER = {"_feq": (0x68, "_fneq"), "_fmul": (0xE4, "_fsqrt"), "_dmul": (0x19C, "_dsqrt")}


def load(config: Path):
    """(functions of the main module, its bytes, its address)"""
    config = config.resolve()
    b = config.parents[2] / "extract" / config.parent.name / "arm9" / "arm9.bin"
    d = config / "delinks.txt"
    if not b.exists() or not d.exists():
        return None
    base = min(int(x, 16) for x in re.findall(r"^\s+\.\w+\s+start:(0x\w+)", d.read_text(encoding="utf-8"), re.M))
    text = (config / "symbols.txt").read_text(encoding="utf-8", errors="replace")
    return [(n, int(s, 16), int(a, 16)) for n, s, a in SYM.findall(text)], b.read_bytes(), base


def code(game, size, addr):
    _f, data, base = game
    b = data[addr - base:addr - base + size] if addr >= base else b""
    # bl / b: the offset depends on where the function is
    return tuple(w & 0xFF000000 if (w >> 25) & 7 == 5 else w for (w,) in struct.iter_unpack("<I", b[:len(b) // 4 * 4]))


def find():
    here = project.CONFIG / "arm9"
    me = load(here)
    want = collections.defaultdict(list)
    for n, s, a in me[0]:
        if s >= 0x20 and re.fullmatch(r"func_\w+", n):
            want[code(me, s, a)].append(n)
    votes = collections.defaultdict(collections.Counter)
    games = next(p for p in project.ROOT.parents if p.name == "games")
    for c in games.glob("*/*/config/*/arm9"):
        if c.resolve() == here.resolve() or not (g := load(c)):
            continue
        for n, s, a in g[0]:
            if REAL.fullmatch(n) and s >= 0x20:
                for w in want.get(code(g, s, a), ()):
                    votes[w][n] += 1
    out = {w: v.most_common(1)[0][0] for w, v in votes.items() if len(v) == 1 and len(want[code(me, *next((s, a) for n, s, a in me[0] if n == w))]) == 1}
    order = sorted(me[0], key=lambda f: f[2])
    have = {n for n, _s, _a in me[0]} | set(out.values())
    for x, y in zip(order, order[1:]):
        size, name = AFTER.get(out.get(x[0], x[0]), (0, ""))
        if name and y[1] == size and y[0].startswith("func_") and name not in have:
            out[y[0]] = name
    taken = collections.Counter(out.values()) + collections.Counter(n for n, _s, _a in me[0])
    return {k: v for k, v in out.items() if taken[v] == 1}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    ren = find()
    clash = names.clashes(ren)
    for k, v in sorted(ren.items()):
        print(k, v, "(already used in a source: left out)" if k in clash else "")
    ren = {k: v for k, v in ren.items() if k not in clash}
    if not args.apply or not ren:
        return
    with pipeline_lock("fpnames"):
        touched = [*project.CONFIG.rglob("symbols.txt"), *project.CONFIG.rglob("delinks.txt"), project.COMPILERS_TXT,
                   project.ROOT / ".studio" / "blocks.json", *names.source_files()]
        journal_begin([p for p in touched if p.exists()])
        saved, created, _uses = names.apply(ren)
        journal_created(created)
        names.clang_format(names.sources_of([*saved, *created]))
        out = names.build()
        if not fc.rom_ok(out):
            for c in fc.find(out)[:30]:
                print(c["file"], c["reasons"][:2])
            print("\n".join(line for line in out.splitlines() if re.search(r"error|not found", line, re.I))[:3000])
            names.undo(saved, created)
            journal_end()
            names.build()
            sys.exit("The ROM differs: every name is put back.")
        journal_end()
        names.WORK.mkdir(parents=True, exist_ok=True)
        with open(names.WORK / "renamed.tsv", "a", encoding="utf-8", newline="\n") as f:
            f.writelines(f"{a}\t{b}\n" for a, b in ren.items())
        names.rename_drafts(ren)
        print(f"ROM OK: {len(ren)} helpers renamed in {len(saved)} files")


if __name__ == "__main__":
    main()
