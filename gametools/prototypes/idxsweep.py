"""idxsweep.py NAME FILE.c OUT.c [--lines A-B] [--forms u32,s32] [-j 6] : greedy search over the index form of each
array access `[x]` in a line range: as written, `[(u32)x]`, `[(s32)x]`.

mwcc does not share a computed index (`win * 0xd0`, `b11 * 0x1c`) between accesses whose index expressions differ only
by a cast, so the form of each access decides where the target recomputes a `mul`/`mla` and where it reuses a register
(technique recompute-mul-index). HoM r59 b14 scored 48 hand-written combinations of SyncPutMessageOneCharONE this way
(masked runs 41 -> 20); this does it for any function.
Pass 1 tries each access alone with each form (in parallel), pass 2 keeps every improvement in turn on top of the best
so far (greedy, from the best single change). The score is (judge diffs, size gap, register-masked runs, runs) from
fulldiff.py --score, lower is better. Only plain index expressions without casts or nested brackets are varied.
Run from the game dir.
Technique id: recompute-mul-index. Origin: Heroes of Mana r59 b14 (2026-12-09).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
IDX = re.compile(r'\[([A-Za-z_][\w.>\-]*)\]')


def score(name: str, text: str, prof: str, fname: str):
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / fname
        f.write_text(text, encoding='utf-8')
        r = subprocess.run([sys.executable, str(HERE / 'fulldiff.py'), name, str(f), '--score', '--profile', prof],
                           capture_output=True, text=True)
    out = r.stdout
    m = re.search(r'diffs (\d+) size (\d+) target (\d+)', out)
    if not m:
        if re.search(r'^match ', out, re.M):
            return (0, 0, 0, 0)
        return (10 ** 9,)
    s = re.search(r'runs (\d+) masked (\d+)', out)
    diffs, size, tsize = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return (diffs if size == tsize else 10 ** 6, abs(size - tsize), int(s.group(2)) if s else 0,
            int(s.group(1)) if s else 0)


def main() -> None:
    args = sys.argv[1:]
    opts = {}
    for k in ('--lines', '--forms', '-j', '--profile'):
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
    forms = opts.get('--forms', 'u32,s32').split(',')
    lines = text.split('\n')
    lo, hi = 1, len(lines)
    if '--lines' in opts:
        lo, hi = (int(x) for x in opts['--lines'].split('-'))
    # every index occurrence in the range: (absolute offset of the inner text, its text)
    occ = []
    pos = 0
    for n, line in enumerate(lines, 1):
        if lo <= n <= hi and not line.lstrip().startswith(('//', '/*', '#')):
            for m in IDX.finditer(line):
                if not m.group(1).isdigit():
                    occ.append((pos + m.start(1), pos + m.end(1), m.group(1)))
        pos += len(line) + 1
    if not occ:
        raise SystemExit('no plain index expression in that range')

    def apply(choice):  # choice: {occurrence index: form}
        t = text
        for k in sorted(choice, key=lambda k: -occ[k][0]):
            a, b, e = occ[k]
            t = t[:a] + f'({choice[k]}){e}' + t[b:]
        return t
    j = int(opts.get('-j', 6))
    base = score(name, text, prof, src.name)
    print(f'{len(occ)} accesses in lines {lo}-{hi}; as written: {base}', flush=True)
    singles = [({k: f}, None) for k in range(len(occ)) for f in forms]
    with ThreadPoolExecutor(j) as ex:
        res = list(ex.map(lambda c: (c[0], score(name, apply(c[0]), prof, src.name)), singles))
    good = sorted(((s, c) for c, s in res if s < base), key=lambda x: x[0])
    for s, c in good[:10]:
        k, f = next(iter(c.items()))
        print(f'  line-offset {occ[k][0]} [{occ[k][2]}] as ({f}): {s}', flush=True)
    best_s, best_c = base, {}
    for s, c in good:  # greedy: add each improving change on top of the best so far
        k = next(iter(c))
        if k in best_c:
            continue
        trial = {**best_c, **c}
        ts = s if not best_c else score(name, apply(trial), prof, src.name)
        if ts < best_s:
            best_s, best_c = ts, trial
            print(f'  kept [{occ[k][2]}] as ({c[k]}): {ts}', flush=True)
    out.write_text(apply(best_c), encoding='utf-8')
    print(f'best {best_s} with {len(best_c)} change(s); wrote {out}')


if __name__ == '__main__':
    main()
