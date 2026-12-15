"""declorder.py NAME FILE.c PROFILE VAR1,VAR2,... [--max N]

Permutes the declaration lines of the named locals (in place, keeping the other declarations where they are),
judges each permutation with workbench judge, prints diffs per order and writes the best to FILE.best.c.
In mwcc 2.0 the declaration order drives both stack slot order (last declared = lowest slot) and the vreg
colouring order, so once the SHAPE is right (fulldiff --regs shows only register names) permuting 3-5 locals
closes the function in under a minute (much faster than declperm for a short list).
Closed in HoM r60 c39: PutMessageEnd (rc/buf/x/y, 24 orders, match at #18) and setOneMojiChr1_x
(acc/keep/carry/bits/bandx/k/r: reversed order took 31 -> 7 diffs, then a statement move matched).
Run from the game dir. Stops at the first match.
"""
import sys, re, json, itertools, subprocess

def main():
    name, path, prof, names = sys.argv[1:5]
    mx = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 60
    names = names.split(',')
    src = open(path).read().split('\n')
    idx = {}
    for i, l in enumerate(src):
        for n in names:
            if re.match(r'^\s+[\w\s\*]+?\b%s\s*(\[[^\]]*\])?\s*;\s*$' % re.escape(n), l):
                idx[n] = i  # last match: locals come after struct fields
    missing = [n for n in names if n not in idx]
    if missing:
        sys.exit('declarations not found: %s' % missing)
    slots = sorted(idx[n] for n in names)
    lines = {n: src[idx[n]] for n in names}
    best = None
    for k, perm in enumerate(itertools.permutations(names)):
        if k >= mx:
            break
        out = list(src)
        for s, n in zip(slots, perm):
            out[s] = lines[n]
        tmp = path + '.perm.c'
        open(tmp, 'w').write('\n'.join(out))
        r = subprocess.run(['python', '../../../../studio/gametools/workbench.py', 'judge', '--profile', prof, name, tmp],
                           capture_output=True, text=True, timeout=100, stdin=subprocess.DEVNULL)
        try:
            d = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            continue
        diffs = 0 if d.get('match') else d.get('diffs', 999)
        print(k, d['status'], diffs, ','.join(perm), flush=True)
        if best is None or diffs < best[0]:
            best = (diffs, out)
            open(path + '.best.c', 'w').write('\n'.join(out))
        if diffs == 0:
            break
    print('BEST', best[0] if best else None, '->', path + '.best.c')

if __name__ == '__main__':
    main()
