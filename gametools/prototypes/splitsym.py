"""splitsym.py [VERSION] : find functions whose epilogue was split off as a separate symbol by dsd.

A symbol made only of epilogue instructions (add sp / pop / ldmfd sp! / bx lr / ldr pc,[sp],#4), that nothing calls,
branches to or loads (no reloc points at it, in any module), and that starts exactly where the previous function
ends, is the tail of that previous function: the C of the previous function emits those instructions too, so it can
never match (judge: identical body + N extra instructions) until symbols.txt is fixed (previous size += tail size,
tail symbol deleted). Run from the game dir; prints one line per case: module, function, tail, sizes, fix.

Origin: Heroes of Mana r55 list12 (2026-12-06): func_ov123_02070c78 (size 0xa8) + func_ov123_02070d20 (0xc =
`add sp,sp,#4; pop {r4-r9,lr}; bx lr`); the r41o C was identical over all 42 target instructions. Technique id:
split-symbol."""
import re, sys
from pathlib import Path

VER = sys.argv[1] if len(sys.argv) > 1 else 'eu'
CFG = Path('config') / VER / 'arm9'
EXT = Path('extract') / VER
SYM = re.compile(r'^(\S+) kind:function\((arm|thumb),size=0x([0-9a-f]+)\) addr:0x([0-9a-f]+)', re.M)


def arm_epi(w):
    return ((w & 0x0FFFF000) == 0x028DD000        # add sp, sp, #imm
            or (w & 0x0FFF0000) == 0x08BD0000     # ldmia sp!, {...} / pop
            or (w & 0x0FFFFFFF) == 0x012FFF1E     # bx lr
            or (w & 0x0FFFFFFF) == 0x049DF004)    # ldr pc, [sp], #4


def thumb_epi(h):
    return (h & 0xFF80) == 0xB000 or (h & 0xFE00) == 0xBC00 or h == 0x4770 or (h & 0xFF87) == 0x4700


def modules():
    yield 'main', CFG / 'symbols.txt', CFG / 'relocs.txt', EXT / 'arm9' / 'arm9.bin', 0x02000000
    for d in sorted((CFG / 'overlays').glob('ov*')):
        dl = (d / 'delinks.txt').read_text(encoding='utf-8')
        base = min(int(x, 16) for x in re.findall(r'start:0x([0-9a-f]+)', dl.split('\n\n')[0] if dl else ''))
        yield d.name, d / 'symbols.txt', d / 'relocs.txt', EXT / 'arm9_overlays' / f'{d.name}.bin', base


def main():
    targets = set()
    mods = list(modules())
    for _, _, rel, _, _ in mods:
        if rel.exists():
            targets |= {int(x, 16) for x in re.findall(r'to:0x([0-9a-f]+)', rel.read_text(encoding='utf-8'))}
    n = 0
    for mod, sym, _, binf, base in mods:
        if not sym.exists() or not binf.exists():
            continue
        data = binf.read_bytes()
        fs = sorted((int(a, 16), int(s, 16), nm, m) for nm, m, s, a in SYM.findall(sym.read_text(encoding='utf-8')))
        for (pa, ps, pn, pm), (a, s, nm, m) in zip(fs, fs[1:]):
            if pa + ps != a or s > 0x20 or a in targets or a + 1 in targets or m != pm:
                continue
            b = data[a - base:a - base + s]
            if len(b) != s:
                continue
            if m == 'arm':
                ok = all(arm_epi(int.from_bytes(b[i:i + 4], 'little')) for i in range(0, s, 4))
                last = int.from_bytes(b[-4:], 'little')
                ok = ok and ((last & 0x0FFFFFFF) in (0x012FFF1E, 0x049DF004) or (last & 0x0FFF8000) == 0x08BD8000)
            else:
                hs = [int.from_bytes(b[i:i + 2], 'little') for i in range(0, s, 2)]
                ok = all(thumb_epi(h) for h in hs) and ((hs[-1] & 0xFF00) == 0xBD00 or (hs[-1] & 0xFF87) == 0x4700)
            if ok:
                n += 1
                print(f'{mod:6} {pn} size=0x{ps:x} + tail {nm} size=0x{s:x} -> {pn} size=0x{ps + s:x}, delete {nm}')
    print(f'{n} split epilogues')


if __name__ == '__main__':
    main()
