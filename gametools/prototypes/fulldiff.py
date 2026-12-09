"""fulldiff.py NAME FILE.c [--profile P] [--regs] [--from N] [--to N] : align the target's and the candidate's whole
listings and print only the differing runs, side by side.

workbench's own diff stops after about 90 lines and a missing instruction shifts every later line, so on a 4-7 KB
function the real differences are lost in the noise. This judges FILE (WB_FULL=1 workbench judge: same compiler,
same miss database) and runs difflib over the two full listings with addresses and pool offsets masked, so an
inserted or dropped instruction shows as one run and everything after it lines up again.
  --regs      also mask register names: what is left is instruction shape/order (a right-size version whose diffs
              all vanish with --regs is a register-colouring problem; declperm, var-presence, hoist-field-read)
  --from/--to only runs whose target line index is in [from, to)
  --score     no listing: one line `runs N masked M lines L` (both counts), to rank variants (HoM r59 b12 scored
              index-form variants by hand with --regs)
Three agents of HoM r59 (b2 dv.py, b6 dd.py, b8 dd.py) wrote this for themselves: one copy for everyone.
The profile defaults to FILE's `/* compiler: */` line. Run from the game dir.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def main() -> None:
    args = sys.argv[1:]
    opts = {}
    for k in ('--profile', '--from', '--to'):
        if k in args:
            i = args.index(k)
            opts[k] = args[i + 1]
            del args[i:i + 2]
    regs = '--regs' in args
    score = '--score' in args
    args = [a for a in args if a not in ('--regs', '--score')]
    if len(args) < 2:
        raise SystemExit(__doc__)
    name, f = args[0], args[1]
    text = Path(f).read_text(encoding='utf-8', errors='replace')
    prof = opts.get('--profile')
    if prof is None:
        prof = text.split('\n', 1)[0][len('/* compiler:'):].split('*/')[0].strip() \
            if text.startswith('/* compiler:') else '2.0/sp1p5'
    wb = Path(__file__).resolve().parent.parent / 'workbench.py'
    r = subprocess.run([sys.executable, str(wb), 'judge', '--profile', prof, name, f], capture_output=True, text=True,
                       env=dict(os.environ, WB_FULL='1'))
    out = r.stdout
    try:
        d = json.loads(out[out.index('{'):])
    except ValueError:
        raise SystemExit(f'judge gave no JSON:\n{out}{r.stderr}')
    print(d.get('status'), 'diffs', d.get('diffs'), 'size', d.get('size'), 'target', d.get('target_size'))
    if 'full' not in d:
        return
    T = [re.sub(r'@.*', '', x).strip() for x in d['full']['t']]
    C = [re.sub(r'@.*', '', x).strip() for x in d['full']['c']]

    def norm(s, masked=None):
        s = re.sub(r'0x[0-9a-f]+', 'X', s)
        if 'pc' in s:
            s = re.sub(r'#-?\d+', '#N', s)
        if regs if masked is None else masked:
            s = re.sub(r'\b(?:r\d+|ip|lr|fp|sb|sl)\b', 'R', s)
        return s
    import difflib
    if score:
        res = []
        for m in (False, True):
            ops = difflib.SequenceMatcher(None, [norm(x, m) for x in T], [norm(x, m) for x in C],
                                          autojunk=False).get_opcodes()
            res.append([o for o in ops if o[0] != 'equal'])
        lines = sum(max(i2 - i1, j2 - j1) for _o, i1, i2, j1, j2 in res[0])
        print(f'runs {len(res[0])} masked {len(res[1])} lines {lines}')
        return
    sm = difflib.SequenceMatcher(None, [norm(x) for x in T], [norm(x) for x in C], autojunk=False)
    lo, hi = int(opts.get('--from', 0)), int(opts.get('--to', 1 << 30))
    runs = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == 'equal' or not (lo <= i1 < hi):
            continue
        runs += 1
        print(f'--- {op} target {i1}-{i2} cand {j1}-{j2}')
        for k in range(max(i2 - i1, j2 - j1)):
            a = T[i1 + k] if i1 + k < i2 else ''
            b = C[j1 + k] if j1 + k < j2 else ''
            print(f'  {a:44s} | {b}')
    print(f'{runs} differing run(s)' + (' (registers masked)' if regs else ''))


if __name__ == '__main__':
    main()
