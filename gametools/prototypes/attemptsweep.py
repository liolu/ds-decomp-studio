"""attemptsweep.py OUT [-j 8] [--only PREFIX] [--no-sweep] [--skip DIR]... : rejudge EVERY earlier attempt of every unmatched function.

Why (HoM r48 list26, 2026-12-03): SetUpFactoryData and IconPalTransInShip had matched in r41o (agent dirs a28/a35)
and were never submitted: collect scripts only read the round they were written for. And list21-26 showed many
near misses were right C with the wrong profile (RedrawTrentSeedKazu: 2.0/sp1 instead of 2.0/sp1p5;
PutMessageNextIcon: -O2,p; flags no-opt_loop_invariants / no-opt_common_subs / no-opt_strength_reduction).

Phase 1: every unique build/hunt/**/NAME.c|.cpp (and build/drafts) of an unmatched NAME, judged with the profile of
its first line (`/* compiler: P */`). Phase 2 (unless --no-sweep): the best (fewest diffs) file of each function still
unmatched, judged on PROFILES (+ ` -profile` when any attempt of it used -profile, `-thumb` for Thumb functions).
Matches -> OUT/NAME.c|.cpp (compiler marker first line) + OUT/results.json, for `workbench.py submit-many OUT`.
Run from the game dir. Technique id: profile-sweep.
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PROFILES = [
    '2.0/sp1p5', '2.0/sp1', '2.0/base', '1.2/sp3', '1.2/sp4', '1.2/sp2p3',
    '2.0/sp1p5 -flag no-opt_propagation', '2.0/sp1p5 -flag no-opt_loop_invariants',
    '2.0/sp1p5 -flag no-opt_common_subs', '2.0/sp1p5 -flag no-opt_dead_assignments',
    '2.0/sp1p5 -flag no-opt_strength_reduction', '2.0/sp1p5 -O2,p',
    '1.2/sp3 -flag no-opt_propagation', '1.2/sp3 -proc arm7tdmi',
]
HDR = re.compile(r'^\s*/\*\s*(?:compiler|near start|earlier best)\s*:?\s*(.*?)\s*\*/[ \t]*\n')


def _strip(src):
    src = src.lstrip('﻿')
    m = HDR.match(src)
    prof = None
    if m and m.group(0).lstrip().startswith('/* compiler'):
        prof = m.group(1).strip() or None
    return (src[m.end():] if m else src), prof


def _judge(a):
    name, body, profs = a
    import workbench as wb
    wb.select_module(name)
    best = None
    for p in profs:
        try:
            r = wb.judge(name, body, p)
        except (Exception, SystemExit):  # noqa: BLE001
            continue
        if r.get('match'):
            return name, body, p or r.get('profile'), 0
        d = r.get('diffs')
        if isinstance(d, int) and (best is None or d < best[1]):
            best = (p, d)
    return name, body, best[0] if best else None, best[1] if best else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out'); ap.add_argument('-j', type=int, default=8)
    ap.add_argument('--only', default=''); ap.add_argument('--no-sweep', action='store_true')
    ap.add_argument('--skip', action='append', default=[], help='collected dir whose functions are skipped')
    a = ap.parse_args()
    import project
    import auto_match as am
    rep = json.loads(gzip.open(project.ROOT / 'progress' / 'report.json.gz').read())
    un = {f['name'] for u in rep['units'] for f in (u.get('functions') or []) if f.get('fuzzy_match_percent', 0) < 100}
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    taken = set()
    for d in a.skip:  # rounds already collected (being submitted): their functions are not swept again
        taken |= {p.stem for p in Path(d).glob('*.c*')}
    thumb = set()
    for f in project.ARM9.rglob('symbols.txt'):
        thumb |= set(re.findall(r'^(\S+) kind:function\(thumb', f.read_text(encoding='utf-8', errors='replace'), re.M))
    # every attempt file, one walk
    import workbench as wb
    refused = wb.load_refused()  # (name, source) pairs submit-many could not keep: never handed in again
    att, seen, profiled = {}, set(), set()
    roots = [project.ROOT / 'build' / 'hunt', project.ROOT / 'build' / 'drafts']
    for root in roots:
        for dp, dn, fn in os.walk(root):
            if Path(dp) == out:
                continue
            for f in fn:
                n, ext = os.path.splitext(f)
                if ext not in ('.c', '.cpp') or n not in un or not n.startswith(a.only) or n in taken:
                    continue
                if n == 'func_ov123_02094ad0':  # NitroDWC (forbidden source)
                    continue
                raw = Path(dp, f).read_text(encoding='utf-8', errors='replace')
                if re.search(r'^\s*asm\b', raw, re.M):
                    continue
                body, prof = _strip(raw)
                if wb.source_key(body) in refused.get(n, ()):
                    continue
                h = hashlib.md5((body + '\0' + (prof or '')).encode()).hexdigest()
                if h in seen:
                    continue
                seen.add(h)
                if prof and '-profile' in prof:
                    profiled.add(n)
                att.setdefault(n, []).append((body, prof))
    print(f'{len(att)} functions, {sum(map(len, att.values()))} unique attempts', flush=True)
    res, best = {}, {}

    def keep(n, body, p):
        ext = '.cpp' if am.is_cpp_source(body) else '.c'
        (out / f'{n}{ext}').write_text(f'/* compiler: {p} */\n' + body, encoding='utf-8', newline='\n')
        res[n] = {'status': 'match', 'match': True, 'profile': p, 'k': [0, 0]}
        (out / 'results.json').write_text(json.dumps(res, indent=0), encoding='utf-8')
        print('MATCH', n, p, flush=True)

    jobs = [(n, b, [p]) for n, lst in att.items() for b, p in lst]
    with Pool(a.j) as pool:
        for n, body, p, d in pool.imap_unordered(_judge, jobs, chunksize=4):
            if n in res:
                continue
            if d == 0:
                keep(n, body, p)
            elif d is not None and d < best.get(n, (None, 9e9))[1]:
                best[n] = (body, d)
        print(f'phase 1: {len(res)} matches', flush=True)
        if not a.no_sweep:
            jobs2 = []
            for n, (body, d) in best.items():
                if n in res:
                    continue
                if n in thumb:
                    profs = [p + ' -thumb' for p in PROFILES if p.startswith('1.2/') and '-proc' not in p]
                else:
                    profs = [p + (' -profile' if n in profiled else '') for p in PROFILES]
                jobs2.append((n, body, profs))
            print(f'phase 2: {len(jobs2)} functions x {len(PROFILES)} profiles', flush=True)
            for n, body, p, d in pool.imap_unordered(_judge, jobs2):
                if d == 0 and n not in res:
                    keep(n, body, p)
    (out / 'results.json').write_text(json.dumps(res, indent=0), encoding='utf-8')
    print(f'{len(res)} matches -> {out}')


if __name__ == '__main__':
    main()
