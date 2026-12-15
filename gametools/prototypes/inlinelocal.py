"""inlinelocal.py NAME FILE OUT --profile P [--vars a,b]

Lever test (HoM r60 c31, SetYUMIworkBoth): a local copied once from a field (`y = p->e;`) is a separate vreg whose
number (creation order) drives mwcc's colouring; the original may read the field at each use instead (CSE then
makes the vreg at the first use). For each local `V = EXPR;` assigned once (EXPR free of side effects: a field or
array read), drop its declaration and assignment and use EXPR at each use; alone, then all subsets of pairs, greedy.
Writes OUT (best), prints counts.
"""
import argparse, itertools, json, re, subprocess, sys

ap = argparse.ArgumentParser()
ap.add_argument('name'); ap.add_argument('file'); ap.add_argument('out')
ap.add_argument('--profile', required=True); ap.add_argument('--vars')
a = ap.parse_args()


def judge(src):
    tmp = a.out + '.tmp.c'
    open(tmp, 'w').write(src)
    o = subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', a.profile,
                        a.name, tmp], capture_output=True, text=True, timeout=110).stdout
    try:
        d = json.loads(o[o.find('{'):])
    except Exception:
        return 9999
    return 0 if d.get('match') else d['diffs'] if d.get('status') == 'near' else 9999


src = open(a.file).read()
cands = {}
for m in re.finditer(r'^\s*(\w+) = ([\w\->\[\]\.]+);\s*$', src, re.M):
    v, e = m.group(1), m.group(2)
    if len(re.findall(r'\b%s = ' % v, src)) == 1 and re.search(r'^\s*[\w ]+\b%s;\s*$' % v, src, re.M):
        cands[v] = (m.group(0), e)
if a.vars:
    cands = {k: v for k, v in cands.items() if k in a.vars.split(',')}
print('candidates', {k: v[1] for k, v in cands.items()})


def apply(s, names):
    for v in names:
        line, e = cands[v]
        s = s.replace(line + '\n', '\n', 1)
        s = re.sub(r'^\s*[\w ]+\b%s;\s*\n' % v, '', s, count=1, flags=re.M)
        s = re.sub(r'(?<![\w>.])%s\b' % v, '(%s)' % e, s)
    return s


best = judge(src); bsrc = src
print('base', best)
names = list(cands)
for r in (1, 2, 3):
    for combo in itertools.combinations(names, r):
        d = judge(apply(src, combo))
        print(combo, d)
        if d < best:
            best, bsrc = d, apply(src, combo)
open(a.out, 'w').write(bsrc)
print('best', best)
