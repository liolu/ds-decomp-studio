"""draftlist.py [--report build/VER/report.json] [--lists DIR --per 8] : unmatched functions whose best attempt
(besttry: dirs + missdb) is only a SIZE miss or a COMPILE error, i.e. still a raw m2c/errfix draft, smallest first.

Why: HoM r59 (2026-12-08/09): such functions were never handed to agents (lists came from same-size near misses), yet a
clean rewrite from the target asm with typed structs matched AppearOneUnit (444 instructions) and PutUnitStatusInShip
on the first judge. Skips asm_allowed, refused, __sinit, asm-only targets. --lists DIR writes DIR/dlistK.txt.
Technique id: draft-rewrite.
"""
import glob
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_match as am  # noqa: E402
import besttry  # noqa: E402

RUNTIME = {'_dadd', '_ll_udiv', '_u32_div_f', '__strtoull', '_ll_sdiv', '_fadd', '_deq'}


def rows(report):
    r = json.load(open(report))
    un = sorted({f['name'] for u in r['units'] for f in u.get('functions', [])
                 if f.get('fuzzy_match_percent', 0) < 100 and not f['name'].startswith('_dsd')})
    allowed = set()
    if Path('config/asm_allowed.txt').exists():
        allowed = {l.split()[0] for l in open('config/asm_allowed.txt', encoding='utf-8')
                   if l.strip() and not l.startswith('#')}
    ref = set(json.load(open('build/workbench/refused.json'))) if Path('build/workbench/refused.json').exists() else set()
    best = besttry.load(un)
    out = []
    for n in un:
        if n in allowed or n in ref or n in RUNTIME or '__sinit' in n or n.startswith(('func_01ff', 'lbl_')):
            continue
        b = best.get(n)
        rk, d, p, f = b[0] if b else (3, 9999, None, None)
        if rk not in (2, 3):  # 0 = judge match (pending/refused), 1 = same-size near miss
            continue
        asm = am.function_asm(n) or ''
        if not asm or am.ASM_ONLY.search(asm):
            continue
        out.append((asm.count('\n'), n, 'size' if rk == 2 else 'compile', d, p, str(f)))
    return sorted(out)


def main():
    a = sys.argv[1:]
    rep = a[a.index('--report') + 1] if '--report' in a else (sorted(glob.glob('build/*/report.json')) or [None])[0]
    if not rep:
        print(__doc__)
        return
    rs = rows(rep)
    for x in rs:
        print(*x)
    print(len(rs), 'draft-only functions', flush=True)
    if '--lists' in a:
        d = Path(a[a.index('--lists') + 1])
        d.mkdir(parents=True, exist_ok=True)
        per = int(a[a.index('--per') + 1]) if '--per' in a else 8
        names = [x[1] for x in rs]
        for k in range(0, len(names), per):
            (d / f'dlist{k // per + 1}.txt').write_text('\n'.join(names[k:k + per]) + '\n', encoding='utf-8')
        print((len(names) + per - 1) // per, 'lists in', d)


if __name__ == '__main__':
    main()
