"""bulkperm.py - decomp-permuter mutations judged in bulk: hundreds of variants per compiler call, one draft per family.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/bulkperm.py [--minutes 10] [--rounds 12] [--per 48] [--max-near 40]
                                                               [--only NAME ...] [--limit N] [-j N]

permute.py starts one compiler per variant (and only knows ARM). Here each worker keeps one function, mutates its 3 best
sources with the permuter's randomizer (tools/decomp-permuter/src), compiles --per variants in one mwccarm call and
starts again from the best ones. The mutations that only make fake matches (x ^ 0, if (1), dummy masks...) are off.
Start: build/hunt/abi_near[_ov].json (abisweep.py), one function per family (famport.py), many copies and few differences first.
Exact ones: build/hunt/versionsweep/found_perm.json; then famport.py for the twins, sweepcommit.py for all.
The next run takes the families tried the least first (build/hunt/perm_tried.json), with other random choices.
"""
import argparse, json, random, re, subprocess, sys, tempfile, time
from multiprocessing import Pool
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(GT / 'prototypes'), str(GT), str(GT.parent.parent / 'tools' / 'decomp-permuter')]
import versionsweep as vs  # noqa: E402
import famport  # noqa: E402  (puts the C flags back)
from abisweep import distance  # noqa: E402
from fakematch import fake_match  # noqa: E402
am, pc = vs.am, vs.pc
HUNT = am.ROOT / 'build' / 'hunt'
MARK = 'typedef int bulkperm_mark;'
WEIGHTS = dict(perm_temp_for_expr=100, perm_expand_expr=40, perm_reorder_stmts=40, perm_reorder_decls=30, perm_cast_simple=10,
               perm_refer_to_var=3, perm_randomize_internal_type=20, perm_randomize_function_type=5, perm_split_assignment=15,
               perm_condition=8, perm_factor_mult=2, perm_factor_shift=2, perm_commutative=20, perm_add_sub=4,
               perm_inequalities=8, perm_compound_assignment=8, perm_chain_assignment=8, perm_long_chain_assignment=2,
               perm_remove_var=10, perm_reverse_cond=8)
PRE = None


def init(pre):
    global PRE
    PRE = pre
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)


def compiled(srcs, name, prof):
    """[code or None], every source in one compiler call."""
    ver, extra = prof
    with tempfile.TemporaryDirectory() as t:
        w = Path(t)
        (w / 'o').mkdir()
        for i, s in enumerate(srcs):
            (w / f'v{i}.c').write_text(s, encoding='utf-8')
        r = am.run_limited(f'"{am.MWCC_ROOT / ver / "mwccarm.exe"}" -O4,p {pc.BASE_FLAGS} {extra} -nofail -i "{am.ROOT / "include"}" '
                           f'-c {" ".join(f"v{i}.c" for i in range(len(srcs)))} -o o', cwd=w, shell=True, timeout=20)
        if r.stderr == 'timeout' and len(srcs) > 1:
            h = len(srcs) // 2
            return compiled(srcs[:h], name, prof) + compiled(srcs[h:], name, prof)
        return [pc.compiled_function(o, name) if (o := w / 'o' / f'v{i}.o').exists() else None for i in range(len(srcs))]


def work(job):
    name, size, addr, tgt, src, prof, rounds, per, stop, seed = job
    from src.candidate import Candidate
    from src.perm.perm import EvalState
    from src import randomizer
    weights = {k: WEIGHTS.get(k, 0) for k in dir(randomizer) if k.startswith('perm_')}
    try:
        body = subprocess.run(['gcc', '-E', '-P', '-I', str(am.ROOT / 'include'), '-x', 'c', '-'], input=src.replace('#include "m2c.h"', f'#include "m2c.h"\n{MARK}'),
                              capture_output=True, text=True).stdout.split(MARK, 1)[1]
    except (IndexError, OSError):
        return name, None, None, 0
    rng, tried = random.Random(f'{name} {seed}'), 0
    first = compiled(['#include "m2c.h"\n' + body], name, prof)[0]
    if first is None:
        return name, None, None, 1
    beam, seen, still = [(distance(tgt, first, addr), body)], set(), 0
    start = beam[0][0]
    for r in range(rounds):
        if time.time() > stop or still >= 5:
            break
        out = {}
        for k in range(per * 2):
            if len(out) >= per:
                break
            try:
                c = Candidate.from_source(f'{PRE}\n{MARK}\n{rng.choice(beam)[1]}', EvalState(), name, weights, rng.getrandbits(30))
                for _ in range(rng.choice((1, 1, 2, 3))):
                    c.randomize_ast()
                s = c.get_source().split(MARK, 1)[1]
            except Exception:  # noqa: BLE001 - no mutation possible, or a construct it does not parse
                continue
            if s not in seen and 'volatile' not in s:  # rule R17: no invented volatile
                seen.add(s)
                out[s] = 1
        if not out:
            break
        srcs = list(out)
        tried += len(srcs)
        res = [(distance(tgt, c, addr), s, c) for c, s in zip(compiled(['#include "m2c.h"\n' + s for s in srcs], name, prof), srcs) if c]
        old, codes, new = beam[0][0], set(), []
        for d, s, c in sorted(res, key=lambda x: (x[0], len(x[1]))):
            if c not in codes and len(new) < 3:
                codes.add(c)
                new.append((d, s))
        beam = sorted(beam + new, key=lambda x: (x[0], len(x[1])))[:3]
        still = 0 if beam[0][0] < old else still + 1
        if not beam[0][0]:
            break
    return name, start, beam[0], tried


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--minutes', type=float, default=10)
    ap.add_argument('--rounds', type=int, default=12)
    ap.add_argument('--per', type=int, default=48)
    ap.add_argument('--max-near', type=int, default=40, help='differing halfwords, or bytes of size difference')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--prof', default='2.0/sp1p6 -thumb')
    ap.add_argument('-j', type=int, default=8)
    a = ap.parse_args()
    t0 = time.time()
    import workbench as wb
    done = {p.stem for p in (am.ROOT / 'src').rglob('*.c*')}
    vs.OUT.mkdir(parents=True, exist_ok=True)
    for r in vs.OUT.glob('found*.json'):
        done |= {x[0] for x in json.loads(r.read_text(encoding='utf-8'))}
    files = {t: HUNT / f'abi_near{t}.json' for t in ('', '_ov')}
    near = {x[0]: (t, x) for t, f in files.items() if f.exists() for x in json.loads(f.read_text(encoding='utf-8'))}
    tried_file = HUNT / 'perm_tried.json'
    tries = json.loads(tried_file.read_text(encoding='utf-8')) if tried_file.exists() else {}
    pick = []
    for v in famport.families().values():
        w = [x for x in v if x[0] in near and x[0] not in done]
        c = [near[x[0]][1] for x in w if near[x[0]][1][1] < 99999 and not near[x[0]][1][5]]
        c = [x for x in c if x[1] % 1000 <= a.max_near and (not a.only or x[0] in a.only)]
        if c:
            x = min(c, key=lambda x: x[1])
            pick.append((len(w) / (1 + 2 * tries.get(x[0], 0)) / (4 + (x[1] if x[1] < 1000 else 4 + x[1] % 1000)) ** 1.5, len(w), x))  # the time grows with the size too
    pick.sort(key=lambda x: -x[0])
    pick = pick[:a.limit or None]
    prof = (a.prof + ' ').split(' ', 1)
    prof = (prof[0], prof[1].strip())
    pre = subprocess.run(['gcc', '-E', '-P', '-I', str(am.ROOT / 'include'), '-x', 'c', str(am.ROOT / 'include' / 'm2c.h')],
                         capture_output=True, text=True, check=True).stdout
    jobs, stop = [], t0 + a.minutes * 60
    for _, k, (n, b, size, addr, src, cpp) in pick:
        wb.select_module(n)
        jobs.append((n, size, addr, pc.target_bytes(addr, size), src, prof, a.rounds, a.per, stop, tries.get(n, 0)))
    print(f'{len(jobs)} families, {sum(k * x[2] for _, k, x in pick)} bytes', flush=True)
    copies, found, tried, better, last = {x[2][0]: x[1] for x in pick}, [], 0, 0, t0
    mark = '' if prof == tuple(am.COMPILERS[0]) else f'{am.MARKER}{am.prof_str(prof)} */\n'
    with Pool(a.j, initializer=init, initargs=(pre,)) as p:
        for i, (n, start, best, k) in enumerate(p.imap_unordered(work, jobs), 1):
            tried += k
            if k > 1:
                tries[n] = tries.get(n, 0) + 1
            if best and best[0] < start:
                x = near[n][1]
                src = '#include "m2c.h"\n' + re.sub(r'^\s*;\n', '', best[1], flags=re.M)
                if best[0]:
                    better += 1  # not kept: mutated drafts lose the shape the rules of abisweep.py read
                elif not fake_match(src, wb.STD_HEAD, n):
                    found.append((n, x[2], x[3], mark + src))
            if time.time() - last > 30 or i == len(jobs):
                last = time.time()
                print(f'{i} families: {len(found)} exact ({sum(copies[f[0]] for f in found)} with the twins, '
                      f'{sum(copies[f[0]] * f[1] for f in found)} bytes), {better} closer, {tried} variants, {last - t0:.0f}s', flush=True)
    out = vs.OUT / 'found_perm.json'
    old = json.loads(out.read_text(encoding='utf-8')) if out.exists() else []
    out.write_text(json.dumps([x for x in old if x[0] not in {f[0] for f in found}] + found), encoding='utf-8')
    tried_file.write_text(json.dumps(tries), encoding='utf-8')


if __name__ == '__main__':
    main()
