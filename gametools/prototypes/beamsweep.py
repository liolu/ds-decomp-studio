"""beamsweep.py - the source rules together: a beam search over shapes.py, armsweep.py and abisweep.py variants (ARM games).

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/beamsweep.py [--max-dist 60] [--max-size 700] [--rounds 6] [--beam 5]
                                                               [--only NAME,NAME] [-j N] [--prof "2.0/sp1p5"] [--minutes 9]

armsweep.py rules and abisweep.py --near only keep a variant that is better at once; many functions need two changes that do
not pay alone (`for` + `break`, one exit + a stored flag). Here every function keeps its best --beam drafts with different
machine code, each new one is expanded once, and a draft may be a little worse than the best (+12).
Reads and updates build/hunt/abi_near[_ov].json, exact ones go to build/hunt/versionsweep/found_beam.json (sweepcommit.py).
Why: Hotel Dusk, 2026-12-24.
"""
import argparse, json, os, re, sys, time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import abisweep  # noqa: E402
import armsweep  # noqa: E402
import cppsweep  # noqa: E402
import shapes  # noqa: E402
import shapes_cpp  # noqa: E402
import shapes_o1  # noqa: E402

LIMIT = 160  # variants of one draft


def frame(asm):
    m = re.search(r'^\s+sub sp, sp, #(\w+)', asm, re.M)
    return int(m[1], 0) if m else 0


def expand(job):
    (name, size, addr), asm, src, cpp, target = job
    out, more, o1 = [], [], False
    try:
        o1 = bool(os.environ.get('SHAPES_O1'))
        out = shapes_o1.variants(src, asm)[:LIMIT * 3] if o1 else []
        out += shapes_cpp.variants(src, asm)  # read from the asm: first, before the LIMIT
        out += armsweep.variants(src, asm)
        c, cc = abisweep.improve(((name, size, addr), asm, src, cpp, True))
        out += [x[3] for x in (cc if cpp else c)]
        if cpp and (p := shapes.plain_c(src)):
            out += []
        if not cpp and '(**)(' in src and (c := cppsweep.convert(name, src, frame(asm))):  # an indirect call left in C
            more = [c, *shapes_cpp.variants(c, asm)][:LIMIT]
    except Exception as e:  # noqa: BLE001 - one odd draft must not end the run
        print('expand', name, repr(e)[:150], flush=True)
    return name, [(cpp, s) for s in list(dict.fromkeys(out))[:LIMIT * (1 + 3 * o1)]] + [(True, s) for s in more]


def judge(job):
    return abisweep.judge_part(job)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--max-dist', type=int, default=60)
    ap.add_argument('--min-dist', type=int, default=0)
    ap.add_argument('--max-size', type=int, default=700)
    ap.add_argument('--rounds', type=int, default=6)
    ap.add_argument('--beam', type=int, default=5)
    ap.add_argument('--minutes', type=float, default=9)
    ap.add_argument('--only', default='')
    ap.add_argument('--prof', default='2.0/sp1p5')
    ap.add_argument('-j', type=int, default=10)
    a = ap.parse_args()
    t0 = time.time()
    if '-O1' in a.prof:
        os.environ['SHAPES_O1'] = '1'  # read by the workers
    am, vs = abisweep.am, abisweep.vs
    import workbench as wb
    ver, _, extra = a.prof.partition(' ')
    done = {p.stem for p in (am.ROOT / 'src').rglob('*.c*')} | {x[0] for r in vs.OUT.glob('found*.json') for x in json.loads(r.read_text(encoding='utf-8'))}
    rows, only = {}, set(filter(None, a.only.split(',')))
    for tag in ('', '_ov'):
        f = abisweep.HUNT / f'abi_near{tag}.json'
        for x in json.loads(f.read_text(encoding='utf-8')) if f.exists() else []:
            if x[0] not in done and a.min_dist <= x[1] <= a.max_dist and x[2] <= a.max_size and (not only or x[0] in only):
                rows[x[0]] = [x[1], x[2], x[3], x[4], x[5], tag]
    asm, targets = vs.asm_index(rows), {}
    for n, x in rows.items():
        wb.select_module(n)
        targets[n] = am.pc.target_bytes(x[2], x[1])
    wb.select_module('main')
    beam = {n: {} for n in rows}  # name -> {code hash: (distance, source, C++?)}
    seen = {n: set() for n in rows}
    opened, found = set(), {}
    fresh = []
    for n, x in rows.items():
        fresh.append((n, x[4], x[3]))
        if x[4] and (c := shapes.plain_c(x[3])):
            fresh.append((n, False, c[0]))
    tried = 0
    p = Pool(a.j)
    try:
        for rnd in range(a.rounds + 1):
            parts = []
            for cpp in (False, True):
                items = [(n, rows[n][1], rows[n][2], s) for n, c, s in fresh if c == cpp and s not in seen[n] and n not in found]
                for it in items:
                    seen[it[0]].add(it[3])
                pr = (ver, f'{extra} {abisweep.cs.CPP}') if cpp else (ver, extra)
                fl = abisweep.CPP_FLAGS if cpp else abisweep._c_flags
                for i in range(0, len(items), 50):
                    q = items[i:i + 50]
                    parts.append((q, pr, fl, {k: targets[k] for k in {y[0] for y in q}}, cpp))
                tried += len(items)
            for part, res in zip(parts, p.imap(judge, [q[:4] for q in parts])):
                for it, (bad, code) in zip(part[0], res):
                    if bad is None:
                        continue
                    b = beam[it[0]]
                    if bad == 0:
                        found.setdefault(it[0], (it[3], part[4]))
                    if code not in b or bad < b[code][0]:
                        b[code] = (bad, it[3], part[4])
            jobs = []
            for n, b in beam.items():
                if n in found or not b:
                    continue
                top = sorted(b.items(), key=lambda x: x[1][0])[:a.beam]
                best = top[0][1][0]
                beam[n] = dict(top)
                for code, (d, s, cpp) in top:
                    if d <= best + 12 and (n, code) not in opened:
                        opened.add((n, code))
                        jobs.append(((n, rows[n][1], rows[n][2]), asm.get(n, ''), s, cpp, None))
            closer = sum(bool(b) and min(v[0] for v in b.values()) < rows[n][0] for n, b in beam.items())
            print(f'round {rnd}: {tried} variants, {len(found)} exact, {closer} of {len(rows)} closer, {len(jobs)} drafts to open, {time.time() - t0:.0f}s', flush=True)
            if not jobs or rnd == a.rounds or time.time() - t0 > a.minutes * 60:
                break
            fresh, wait = [], [(j[0][0], p.apply_async(expand, (j,))) for j in jobs]
            last = time.time()
            while wait and time.time() - last < 20:  # a regex that never ends on one draft must not stop the others
                ready = [x for x in wait if x[1].ready()]
                if ready:
                    last = time.time()
                    fresh += [(n, cpp, s) for _, r in ready for n, l in [r.get()] for cpp, s in l]
                    wait = [x for x in wait if x not in ready]
                time.sleep(0.05)
            if wait:
                stuck = {n for n, _ in wait}
                print('stuck, left out:', sorted(stuck)[:20], flush=True)
                for n in stuck:
                    beam[n], rows[n][0] = {}, rows[n][0]
                p.terminate()
                p = Pool(a.j)
    finally:
        p.terminate()
    mark = '' if (ver, extra) == tuple(am.COMPILERS[0]) else f'{am.MARKER}{am.prof_str((ver, extra))} */\n'
    out = vs.OUT / 'found_beam.json'
    old = json.loads(out.read_text(encoding='utf-8')) if out.exists() else []
    out.write_text(json.dumps(old + [(n, rows[n][1], rows[n][2], mark + s) for n, (s, _) in found.items()]), encoding='utf-8')
    for tag in ('', '_ov'):
        f = abisweep.HUNT / f'abi_near{tag}.json'
        if not f.exists():
            continue
        new = []
        for x in json.loads(f.read_text(encoding='utf-8')):
            if x[0] in found:
                continue
            b = beam.get(x[0])
            m = min(b.values(), key=lambda v: v[0]) if b else None
            new.append([x[0], m[0], x[2], x[3], m[1], m[2]] if m and m[0] < x[1] else x)
        f.write_text(json.dumps(new), encoding='utf-8')
    print(f'{len(found)} exact, {sum(rows[n][1] for n in found)} bytes: {sorted(found)[:60]}')


if __name__ == '__main__':
    main()
