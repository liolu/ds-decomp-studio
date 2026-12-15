"""profquick.py NAME FILE [--family 1.2|2.0|all] [--extra "P1;P2"] : judge FILE on a short fixed list of
profiles of the same compiler family (each judge ~5 s, whole run < 2 min), print status/diffs per profile, best first.

Why: a draft's `/* compiler: */` header is often a leftover of an earlier round, chosen when the C shape was still
wrong (a -O4,s or -flag variant that happened to score best on a bad shape). Once the shape is fixed (fulldiff --regs
shows only register runs), re-judge on the plain profiles: the extra flag may be what spills the wrong vregs.
Closed func_ov123_02071a70 (r60 c19): header 1.2/sp2p3 -O4,s gave 60 diffs (consts 0/1 spilled instead of
size/out16), plain 1.2/sp2p3 = match.
Family is read from the file's header when not given; -profile is appended to every profile when the header has it.
Run from the game dir.
"""
import json
import os
import re
import subprocess
import sys

WB = os.path.join('..', '..', '..', '..', 'studio', 'gametools', 'workbench.py')
FAM = {
    '1.2': ['1.2/sp2p3', '1.2/sp3', '1.2/sp4', '1.2/base', '1.2/sp2', '1.2/sp2p3 -O4,s', '1.2/sp3 -O4,s',
            '1.2/sp2p3 -O3', '1.2/sp3 -O3'],
    '2.0': ['2.0/sp1p5', '2.0/sp1p5 -O4,s', '2.0/sp1p5 -O2,p', '2.0/sp1', '2.0/base',
            '2.0/sp1p5 -flag no-opt_propagation', '2.0/sp1p5 -flag no-opt_strength_reduction',
            '2.0/sp1p5 -flag no-opt_common_subs', '2.0/sp1p5 -flag no-opt_dead_assignments',
            '2.0/sp1p5 -flag no-opt_loop_invariants'],
}


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        sys.exit(1)
    name, path = a[0], a[1]
    fam = None
    extra = []
    if '--family' in a:
        fam = a[a.index('--family') + 1]
    if '--extra' in a:
        extra = [x for x in a[a.index('--extra') + 1].split(';') if x]
    head = open(path, encoding='utf-8', errors='replace').readline()
    m = re.search(r'compiler:\s*(.*?)\s*\*/', head)
    hp = m.group(1) if m else '2.0/sp1p5'
    prof = '-profile' in hp.split()
    if fam is None:
        fam = hp[:3]
    lst = []
    for f in (['1.2', '2.0'] if fam == 'all' else [fam]):
        lst += FAM.get(f, [])
    lst += extra
    if hp not in lst:
        lst.insert(0, hp)
    res = []
    for p in lst:
        q = p + ' -profile' if prof and '-profile' not in p.split() else p
        try:
            out = subprocess.run([sys.executable, WB, 'judge', '--profile', q, name, path],
                                 capture_output=True, text=True, timeout=60).stdout
            d = json.loads(out.strip().splitlines()[-1])
            res.append((0 if d.get('match') else d.get('diffs', 999), d.get('status'), d.get('size'), q))
        except Exception as e:
            res.append((9999, 'error', None, q))
        print('%-55s %s %s %s' % (q, res[-1][1], res[-1][0], res[-1][2]), flush=True)
    res.sort(key=lambda r: r[0])
    print('BEST', res[0])


if __name__ == '__main__':
    main()
