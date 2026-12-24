"""normalize.py - shapes_o1.normal() on every open draft, judged: the drafts that get closer are replaced.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/normalize.py [--prof "2.0/sp1p5 -O1,s -sym off"] [-j N]

One pass of whole-function repairs (loops, stack frame, 64-bit fixed point), any size and any distance: seconds, where
beamsweep.py needs minutes and leaves the long functions out. Reads and updates build/hunt/abi_near[_ov].json; run
`armsweep.py abisweep --near` after it, which also reports the exact ones. Origin: Toy Shop Tycoon, 2026-12-24.
"""
import argparse, json, sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
_argv, sys.argv = sys.argv, sys.argv[:1]
import armsweep  # noqa: E402,F401 - sets the ARM distance of abisweep
import abisweep  # noqa: E402
import beamsweep  # noqa: E402
import shapes_o1  # noqa: E402
sys.argv = _argv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prof', default='2.0/sp1p5')
    ap.add_argument('-j', type=int, default=8)
    a = ap.parse_args()
    am, vs = abisweep.am, abisweep.vs
    import workbench as wb
    ver, _, extra = a.prof.partition(' ')
    for tag in ('', '_ov'):
        f = abisweep.HUNT / f'abi_near{tag}.json'
        rows = {x[0]: x for x in json.loads(f.read_text(encoding='utf-8'))} if f.exists() else {}
        if not rows:
            continue
        asm, targets, items = vs.asm_index(rows), {}, {False: [], True: []}
        for n, x in rows.items():
            wb.select_module(n)
            targets[n] = am.pc.target_bytes(x[3], x[2])
            for s in dict.fromkeys([x[4], *shapes_o1.normal(x[4], asm.get(n, ''))]):
                items[bool(x[5])].append((n, x[2], x[3], s))
        wb.select_module('main')
        parts = []
        for cpp, its in items.items():
            pr, fl = ((ver, f'{extra} {abisweep.cs.CPP}'), abisweep.CPP_FLAGS) if cpp else ((ver, extra), abisweep._c_flags)
            for i in range(0, len(its), 40):
                q = its[i:i + 40]
                parts.append((q, pr, fl, {y[0]: targets[y[0]] for y in q}))
        best, first = {}, {}
        with Pool(a.j) as p:
            for part, res in zip(parts, p.imap(beamsweep.judge, parts)):
                for it, (bad, _) in zip(part[0], res):
                    b = 99999 if bad is None else bad
                    first.setdefault(it[0], b)
                    if b < best.get(it[0], (100000,))[0]:
                        best[it[0]] = (b, it[3])
        closer = [n for n in best if best[n][0] < first[n]]
        for n, (b, s) in best.items():
            rows[n][1], rows[n][4] = max(b, 1), s
        f.write_text(json.dumps(list(rows.values())), encoding='utf-8')
        print(f'{f.name}: {len(rows)} drafts, {len(closer)} closer, {sum(best[n][0] == 0 for n in best)} exact, '
              f'{sum(first[n] == 99999 > best[n][0] for n in best)} compile now; {[(n, first[n], best[n][0]) for n in closer][:24]}')


if __name__ == '__main__':
    main()
