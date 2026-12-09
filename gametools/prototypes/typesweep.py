"""typesweep.py NAME FILE.c OUT.c [--lines A-B] [-j 4] : flip the signedness of each local scalar declaration
(s32<->u32, s16<->u16, s8<->u8, int<->u32) one at a time, judge, and keep every improvement (greedy).

In mwcc 2.0 the spill-slot order and some register choices follow the locals' types, not their declaration order:
HoM GetSaveGameData's three stack slots came out in the target order only with two locals u32 and one s32, where
declaration and computation order did nothing (technique type-slot-order). Only declarations inside a function body
(indented, `T a, b;` or `T a = x;`) in the line range are varied. Score: (judge diffs at the right size, size gap,
register-masked runs, runs) from fulldiff.py --score. Run from the game dir.
Technique id: type-slot-order. Origin: Heroes of Mana r59 b15 (2026-12-09).
"""
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from idxsweep import score  # noqa: E402

# each type -> the types tried in its place: the other signedness, then the other widths (a u16 local made s32
# swapped two registers back in HoM Move_FlyArms, where the signedness flip alone found nothing)
ALT = {'s32': ['u32', 's16', 'u16'], 'u32': ['s32', 'u16', 's16'], 'int': ['u32', 's16', 'u16'],
       's16': ['u16', 's32', 'u32'], 'u16': ['s16', 's32', 'u32'], 's8': ['u8', 's32'], 'u8': ['s8', 's32', 'u32']}
DECL = re.compile(r'^([ \t]+)(s32|u32|s16|u16|s8|u8|int)(\s+[A-Za-z_]\w*\s*(?:=[^;]*)?(?:,\s*[A-Za-z_]\w*\s*(?:=[^;]*)?)*;)')


def main() -> None:
    args = sys.argv[1:]
    opts = {}
    for k in ('--lines', '-j', '--profile'):
        if k in args:
            i = args.index(k)
            opts[k] = args[i + 1]
            del args[i:i + 2]
    if len(args) < 3:
        raise SystemExit(__doc__)
    name, src, out = args[0], Path(args[1]), Path(args[2])
    text = src.read_text(encoding='utf-8')
    prof = opts.get('--profile') or (text.split('\n', 1)[0][len('/* compiler:'):].split('*/')[0].strip()
                                     if text.startswith('/* compiler:') else '2.0/sp1p5')
    lines = text.split('\n')
    lo, hi = 1, len(lines)
    if '--lines' in opts:
        lo, hi = (int(x) for x in opts['--lines'].split('-'))
    cand = [n for n in range(len(lines)) if lo <= n + 1 <= hi and DECL.match(lines[n])]
    if not cand:
        raise SystemExit('no local scalar declaration in that range')

    def apply(sel):  # sel: [(line index, new type)]
        ls = list(lines)
        for n, t in sel:
            m = DECL.match(ls[n])
            ls[n] = m.group(1) + t + ls[n][m.end(2):]
        return '\n'.join(ls)
    base = score(name, text, prof, src.name)
    trials = [(n, t) for n in cand for t in ALT[DECL.match(lines[n]).group(2)]]
    print(f'{len(cand)} declarations, {len(trials)} retypings; as written: {base}', flush=True)
    with ThreadPoolExecutor(int(opts.get('-j', 4))) as ex:
        res = list(ex.map(lambda c: (c, score(name, apply([c]), prof, src.name)), trials))
    good = sorted(((s, c) for c, s in res if s < base), key=lambda x: x[0])
    for s, (n, t) in good[:10]:
        print(f'  line {n + 1} {lines[n].strip()[:50]} -> {t}: {s}', flush=True)
    best_s, best = base, []
    for s, (n, t) in good:
        if any(n == b[0] for b in best):
            continue
        ts = s if not best else score(name, apply(best + [(n, t)]), prof, src.name)
        if ts < best_s:
            best_s, best = ts, best + [(n, t)]
            print(f'  kept line {n + 1} -> {t}: {ts}', flush=True)
    out.write_text(apply(best), encoding='utf-8')
    print(f'best {best_s} with {len(best)} change(s); wrote {out}')


if __name__ == '__main__':
    main()
