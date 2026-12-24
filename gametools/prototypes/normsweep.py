"""normsweep.py - every correction of shapes.py at once on the drafts, instead of one that must pay alone (ARM games).

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/normsweep.py [-j N] [--prof "1.2/sp4"] [--cap 60] [--start FILE ...] [--range A-B ...]

armsweep.py rules keeps a variant only when the distance drops at once. A draft with a lost argument, an unfinished division
and a wrong width is right only once the three are repaired: each repair alone changes the registers and looks worse, and a
draft that was "improved" by dropping arguments never comes back. Here the repairs (shapes.NORMAL) are combined, from the
best draft so far AND from abisweep's first drafts (never touched by the rules).
Exact ones: build/hunt/versionsweep/found_norm.json (sweepcommit.py); closer ones go back to build/hunt/abi_near.json.
Why: Cooking Mama, 2026-12-24.
"""
import argparse
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import armsweep  # noqa: E402 - sets the ARM distance
import abisweep  # noqa: E402
import shapes  # noqa: E402

am, vs = abisweep.am, abisweep.vs


def expand(job):
    name, srcs, asm, cap = job
    out = []
    for s in srcs:
        out += shapes.combos(s, asm, cap)
    return name, list(dict.fromkeys(out))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-j', type=int, default=8)
    ap.add_argument('--prof', default='2.0/sp1p5')
    ap.add_argument('--cap', type=int, default=90, help='variants per draft')
    ap.add_argument('--start', type=Path, nargs='*', default=[], help='other abi_near files to start from')
    ap.add_argument('--range', nargs='*', default=[], help='only these addresses: 0x02000000-0x02018000 (a library built with another version)')
    ap.add_argument('--rounds', type=int, default=3)
    a = ap.parse_args()
    t0 = time.time()
    prof = tuple((a.prof + ' ').split(' ', 1))
    prof = (prof[0], prof[1].strip())
    near = abisweep.HUNT / 'abi_near.json'
    rows = {x[0]: list(x) for x in json.loads(near.read_text(encoding='utf-8'))}
    done = {p.stem for p in (am.ROOT / 'src').rglob('*.c*')} | {x[0] for r in vs.OUT.glob('found*.json') for x in json.loads(r.read_text(encoding='utf-8'))}
    rows = {n: x for n, x in rows.items() if n not in done}
    spans = [tuple(int(v, 16) for v in r.split('-')) for r in a.range]
    other = [x for x in rows.values() if spans and not any(s <= x[3] < e for s, e in spans)]
    if spans:  # judged again with this compiler
        rows = {n: [n, 99998, *x[2:]] for n, x in rows.items() if any(s <= x[3] < e for s, e in spans)}
    asm = vs.asm_index(rows)
    srcs = {n: [x[4]] if not x[5] else [] for n, x in rows.items()}
    for f in a.start:
        for x in json.loads(f.read_text(encoding='utf-8')):
            if x[0] in srcs and not x[5] and x[4] not in srcs[x[0]]:
                srcs[x[0]].append(x[4])
    start = {n: x[1] for n, x in rows.items()}
    with Pool(a.j) as p:
        for rnd in range(a.rounds):  # first a few of every draft, then many of the best four
            cap = 5 if not rnd and a.start else a.cap
            items = [(n, rows[n][2], rows[n][3], s) for n, v in p.imap_unordered(expand, [(n, s, asm.get(n, ''), cap) for n, s in srcs.items() if s], chunksize=4) for s in v]
            targets = {n: am.pc.target_bytes(rows[n][3], rows[n][2]) for n in rows}
            items.sort(key=lambda x: x[0])
            parts = [(items[i:i + 60], prof, abisweep._c_flags, {k: targets[k] for k in {y[0] for y in items[i:i + 60]}}) for i in range(0, len(items), 60)]
            seen, srcs = {}, {}
            for part, res in zip(parts, p.imap(abisweep.judge_part, parts)):
                for it, (bad, code) in zip(part[0], res):
                    if bad is not None:
                        seen.setdefault(it[0], {}).setdefault(code, (bad, it[3]))
            for n, v in seen.items():
                best = sorted(v.values())
                if best[0][0] < rows[n][1]:
                    rows[n][1], rows[n][4], rows[n][5] = best[0][0], best[0][1], False
                if rows[n][1]:
                    srcs[n] = [s for d, s in best[:4] if d <= best[0][0] + 14]
            print(f'round {rnd + 1}: {len(items)} variants, {sum(not x[1] for x in rows.values())} exact, '
                  f'{sum(x[1] < start[n] for n, x in rows.items())} of {len(rows)} closer, {time.time() - t0:.0f}s', flush=True)
    mark = '' if prof == tuple(am.COMPILERS[0]) else f'{am.MARKER}{am.prof_str(prof)} */\n'
    out = vs.OUT / 'found_norm.json'
    old = json.loads(out.read_text(encoding='utf-8')) if out.exists() else []
    found = [(n, x[2], x[3], mark + x[4]) for n, x in rows.items() if not x[1]]
    out.write_text(json.dumps(old + found), encoding='utf-8')
    near.write_text(json.dumps(other + [x for x in rows.values() if x[1]]), encoding='utf-8')
    print(f'{len(found)} exact, {sum(x[1] for x in found)} bytes')


if __name__ == '__main__':
    main()
