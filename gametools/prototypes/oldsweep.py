"""oldsweep.py OUT [--profiles P1;P2;...] [-j 8] : judge the best near-miss file (or the m2c draft) of every unmatched
function on the OLD compiler builds (1.2/base, 1.2/b56: never in the usual sweeps), Thumb functions with `-thumb`.

Why (HoM r41o list39, 2026-11-30): func_ov123_020a72a0 only matched on `1.2/base -thumb` (or 1.2/b56): only those
builds emit the Thumb jump table `add r0,pc; bx r0` and the `pop {r3}; bx r3` returns; sp2p3/sp3/2.0 come out 4 bytes
short. Matches go to OUT/NAME.c (compiler marker first line) + OUT/results.json for `workbench.py submit-many OUT`.
Run from the game dir.
--profiles "1.2/sp4" (HoM r44 list5: func_ov123_02091824 matched only on 1.2/sp4, a build no sweep tried).
"""
import argparse
import gzip
import json
import re
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ARM = ['1.2/base', '1.2/b56']
THUMB = ['1.2/base -thumb', '1.2/b56 -thumb']


def _job(a):
    name, path, thumb, prof_hint, arm, thumbp = a
    import workbench as wb
    src = Path(path).read_text(encoding='utf-8', errors='replace').lstrip('\ufeff')
    src = re.sub(r'^/\*\s*(near start|earlier best|compiler)[^\n]*\*/\n', '', src)
    wb.select_module(name)
    extra = ' -profile' if '-profile' in prof_hint else ''
    best = None
    for p in (thumbp if thumb else arm):
        prof = p + extra if not thumb else p
        try:
            r = wb.judge(name, src, prof)
        except Exception:  # noqa: BLE001
            continue
        if r.get('match'):
            return name, prof, 0, src
        d = r.get('diffs')
        if d is not None and (best is None or d < best[0]):
            best = (d, prof)
    return name, best, None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out'); ap.add_argument('-j', type=int, default=8)
    ap.add_argument('--profiles', default='', help='ARM builds separated by ; (Thumb = same + -thumb), e.g. 1.2/sp4')
    ap.add_argument('--only', default='', help='name prefix filter, e.g. func_ov123_')
    a = ap.parse_args()
    import project
    rep = json.loads(gzip.open(project.ROOT / 'progress' / 'report.json.gz').read())
    un = {f['name'] for u in rep['units'] for f in (u.get('functions') or []) if f.get('fuzzy_match_percent', 0) < 100}
    thumb_names = set()
    for f in project.ARM9.rglob('symbols.txt'):
        thumb_names |= set(re.findall(r'^(\S+) kind:function\(thumb', f.read_text(encoding='utf-8', errors='replace'), re.M))
    best = {}
    for res in (project.ROOT / 'build' / 'hunt').glob('*/all/results.json'):
        for n, x in json.loads(res.read_text()).items():
            f = res.parent / f'{n}.c'
            if n in un and f.exists():
                k = (x.get('k') or [9e9, 9e9])[1]
                if k < best.get(n, (9e9,))[0]:
                    best[n] = (k, str(f), x.get('profile') or '')
    drafts = project.ROOT / 'build' / 'drafts'
    for n in un:
        if n not in best and (drafts / f'{n}.c').exists():
            best[n] = (9e9, str(drafts / f'{n}.c'), '')
    arm = [x.strip() for x in a.profiles.split(';') if x.strip()] or ARM
    thumbp = [x + ' -thumb' for x in arm] if a.profiles else THUMB
    jobs = [(n, f, n in thumb_names, p, arm, thumbp) for n, (k, f, p) in best.items()
            if n != 'func_ov123_02094ad0' and n.startswith(a.only)]
    print(f'{len(jobs)} functions ({sum(1 for j in jobs if j[2])} Thumb)', flush=True)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    res = {}
    with Pool(a.j) as pool:
        for n, prof, d, src in pool.imap_unordered(_job, jobs):
            if d == 0:
                (out / f'{n}.c').write_text(f'/* compiler: {prof} */\n' + src, encoding='utf-8', newline='\n')
                res[n] = {'status': 'match', 'match': True, 'profile': prof, 'k': [0, 0]}
                print('MATCH', n, prof, flush=True)
    (out / 'results.json').write_text(json.dumps(res, indent=0), encoding='utf-8')
    print(f'{len(res)} matches -> {out}')


if __name__ == '__main__':
    main()
