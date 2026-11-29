"""profdecl.py DIR [--max-perm 120] [-j 6] [--profiles P1,P2,...] : profile x local-declaration-order sweep, batched.

For every NAME.c of DIR (any module: overlay/ITCM through workbench.select_module), the leading local declarations
(declperm.split_decls) are permuted (all orders up to --max-perm, else that many random ones) and every variant is
compiled under each base profile (1.2/sp3, 1.2/sp2p3, 2.0/sp1p5; `-profile` kept when the file's header has it) in
ONE compiler call per (function, profile) (nearsweep.compile_diffs). Matches go to DIR/match/NAME.c (first line =
compiler marker) with a results.json for `workbench.py submit-many DIR/match`; closer variants to DIR/better/.
Why (HoM r41o, 2026-11-29): Opus agents kept finding the same two-step fix — the header profile was wrong (ov123 is
1.2/sp3 more often than the near file says) AND the local order had to change under the right profile. Neither a
profile re-judge nor declperm on the header profile finds those; this does both, mechanically, for every near miss.
Technique ids: profile-sweep + decl-order.
"""
import argparse
import itertools
import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GT)); sys.path.insert(0, str(GT / 'prototypes'))
_argv, sys.argv = sys.argv, sys.argv[:1]
import auto_match as am  # noqa: E402
sys.argv = _argv
import workbench as wb  # noqa: E402
import nearsweep  # noqa: E402
import declperm  # noqa: E402

HEAD = re.compile(r'/\*\s*(?:compiler:|near start:.*?with profile "|earlier best:.*?with profile ")\s*([^"*]+)')


def variants(src, name, cap, seed=1):
    lines = src.split('\n')
    try:
        i0, i1, decl = declperm.split_decls(lines, name)
    except Exception:  # noqa: BLE001
        return [src]
    if len(decl) < 2:
        return [src]
    perms = itertools.permutations(decl) if len(decl) <= 5 else None
    out = {src}
    if perms is not None:
        for p in perms:
            out.add('\n'.join(lines[:i0] + list(p) + lines[i1:]))
            if len(out) >= cap:
                break
    else:
        rnd = random.Random(seed)
        while len(out) < cap:
            p = decl[:]; rnd.shuffle(p)
            out.add('\n'.join(lines[:i0] + p + lines[i1:]))
    return list(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir'); ap.add_argument('--max-perm', type=int, default=120); ap.add_argument('-j', type=int, default=6)
    ap.add_argument('--profiles', default='1.2/sp3,1.2/sp2p3,2.0/sp1p5')
    a = ap.parse_args()
    d = Path(a.dir); (d / 'match').mkdir(exist_ok=True); (d / 'better').mkdir(exist_ok=True)
    bases = [p.strip() for p in a.profiles.split(',') if p.strip()]
    won, closer, done = {}, 0, 0
    files = sorted(d.glob('*.c'))
    for p in files:
        name = p.stem
        src = p.read_text(encoding='utf-8', errors='replace')
        m = HEAD.match(src)
        head_prof = ' '.join(m.group(1).split()) if m else ''
        m2 = re.match(r'/\* near start: (\d+) diffs', src)
        start = int(m2.group(1)) if m2 else 10 ** 6
        if '-thumb' in head_prof:
            continue
        body = re.sub(r'^/\*[^\n]*\*/\n', '', src, count=1)  # header line off: the variants are judged bare
        mod = wb.select_module(name)
        try:
            fd = wb.function(name)
        except Exception:  # noqa: BLE001
            continue
        vs = variants(body, name, a.max_perm)
        extra = ' -profile' if '-profile' in head_prof else ''
        jobs = []
        for b in bases:
            v, _, e = (b + extra).partition(' ')
            mwcc = am.MWCC_ROOT / v / 'mwccarm.exe'
            if mwcc.exists():
                jobs.append((b + extra, mwcc, e.strip()))
        items = [(name, fd['size'], fd['addr'], s) for s in vs]

        def run(job):
            prof, mwcc, e = job
            return prof, nearsweep.compile_diffs(items, mwcc, e)
        with ThreadPoolExecutor(max(1, min(a.j, len(jobs)))) as ex:
            res = list(ex.map(run, jobs))
        best = (start, None, None)
        for prof, ds in res:
            for s, dd in zip(vs, ds):
                if dd is not None and dd < best[0]:
                    best = (dd, prof, s)
        done += 1
        if best[1] is not None:
            dd, prof, s = best
            if dd == 0:
                won[name] = prof
                (d / 'match' / f'{name}.c').write_text(f'{am.MARKER}{prof} */\n' + s, encoding='utf-8', newline='\n')
                print(f'MATCH {name} {prof} ({mod})', flush=True)
            else:
                closer += 1
                (d / 'better' / f'{name}.c').write_text(f'/* near start: {dd} diffs with profile "{prof}" */\n' + s,
                                                        encoding='utf-8', newline='\n')
                print(f'closer {name} {start} -> {dd} {prof}', flush=True)
        wb.select_module('main')
    (d / 'match' / 'results.json').write_text(json.dumps(
        {n: {'status': 'match', 'match': True, 'profile': pr, 'k': [0, 0]} for n, pr in won.items()}, indent=0),
        encoding='utf-8')
    print(f'{done} functions swept, {len(won)} matches, {closer} closer')


if __name__ == '__main__':
    main()
