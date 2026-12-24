"""Named rules of shapes_o1.py alone on the open drafts, greedily, round after round (Toy Shop Tycoon, 2026-12-25).

beamsweep.py tries everything it knows on every draft; this one tries only the rules asked for, so a new rule is
measured in a minute: the table says how many drafts each rule brings closer and how many it finishes.

  python rulesweep.py --max-dist 60 --rules call_order,moved        measure only
  python rulesweep.py --max-dist 400 --rounds 4 --save              keep the best of each draft in abi_near.json

An exact draft is saved with distance 1: `armsweep.py abisweep --near` judges it again, sweepcommit.py submits it.
"""
import argparse
import inspect
import json
import time
from multiprocessing import Pool

import armsweep
import abisweep
import shapes_o1
import versionsweep as vs
import workbench as wb

RULES = ('width same_kind tested text_var by_value small_types random_ drop_arg give_back hidden_args some_first moved call_order '
         'counted early backwards wide in_place bytes_ address swapped one_var').split()


def make(job):
    name, src, asm, rules, most = job
    out = {}
    for r in rules:
        f = getattr(shapes_o1, r)
        try:
            for v in (f(src, asm) if len(inspect.signature(f).parameters) > 1 else f(src))[:most]:
                if v != src:
                    out.setdefault(v, r)
        except Exception as e:  # noqa: BLE001 - a rule that trips on an odd draft gives nothing
            print(r, name, repr(e)[:100], flush=True)
    return name, list(out.items())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--prof', default='2.0/sp1p5')
    ap.add_argument('--rules', default=','.join(RULES))
    ap.add_argument('--max-dist', type=int, default=60)
    ap.add_argument('--most', type=int, default=80, help='variants of one rule on one draft')
    ap.add_argument('--rounds', type=int, default=1)
    ap.add_argument('--save', action='store_true')
    ap.add_argument('-j', type=int, default=8)
    a = ap.parse_args()
    prof, near = (a.prof.partition(' ')[0], a.prof.partition(' ')[2]), abisweep.HUNT / 'abi_near.json'
    todo = None
    with Pool(a.j) as pool:
        for n in range(a.rounds):
            t0 = time.time()
            data = json.loads(near.read_text(encoding='utf-8'))
            rows = {x[0]: x for x in data if 0 < x[1] <= a.max_dist and not x[5] and (todo is None or x[0] in todo)}
            asm, targets, items = vs.asm_index(rows), {}, []
            for f, x in rows.items():
                wb.select_module(f)
                targets[f] = abisweep.am.pc.target_bytes(x[3], x[2])
            for f, vs_ in pool.imap_unordered(make, [(f, x[4], asm.get(f, ''), a.rules.split(','), a.most) for f, x in rows.items()]):
                items += [(f, rows[f][2], rows[f][3], v, r) for v, r in vs_]
            parts, best = [items[i:i + 60] for i in range(0, len(items), 60)], {}
            for part, res in zip(parts, pool.imap(abisweep.judge_part, [([i[:4] for i in p], prof, abisweep._c_flags, targets) for p in parts])):
                for i, (bad, _) in zip(part, res):
                    if bad is not None and bad < rows[i[0]][1]:
                        for k in ((i[0], i[4]), (i[0], '')):
                            if bad < best.get(k, (99999,))[0]:
                                best[k] = (bad, i[3])
            for r in a.rules.split(','):
                won = sorted((f, rows[f][1], b[0]) for (f, k), b in best.items() if k == r)
                if won:
                    print(f'{r:12} {len(won):3} closer, {sum(w[2] == 0 for w in won):3} exact  {won[:6]}')
            whole = {f: b for (f, k), b in best.items() if not k}
            print(f'round {n + 1}: {len(rows)} drafts, {len(items)} variants, {len(whole)} closer, '
                  f'{sum(b[0] == 0 for b in whole.values())} exact, {time.time() - t0:.0f}s', flush=True)
            if not a.save or not whole:
                break
            data = json.loads(near.read_text(encoding='utf-8'))
            near.write_text(json.dumps([[x[0], max(1, whole[x[0]][0]), x[2], x[3], whole[x[0]][1], x[5]] if x[0] in whole else x for x in data]), encoding='utf-8')
            todo = {f for f, b in whole.items() if b[0]}


if __name__ == '__main__':
    main()
