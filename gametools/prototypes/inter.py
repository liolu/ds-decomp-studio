"""inter.py (GRP=regex: two groups, matching / not matching lines keep their relative order) BASE.c NAME PROFILE START END : judge every interleaving of the statements on lines START..END
(1-based, inclusive) that keeps the relative order of statements writing the same struct word group
(groups given by regex prefix in GROUPS env, default: by trailing digit of the field name)."""
import itertools, json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
base, name, prof, a, b = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
L = open(base).read().split('\n')
blk = L[a-1:b]
def grp(s):
    if os.environ.get('GRP'):
        return 'A' if re.search(os.environ['GRP'], s) else 'B'
    m = re.search(r'cfg\.([\w.]+)', s); f = m.group(1).replace(".","")
    return f[:2] if f[:1]=='w' else (f[-1] if f[-1].isdigit() else 'x')
groups = {}
for s in blk: groups.setdefault(grp(s), []).append(s)
keys = list(groups)
seqs = set()
def rec(cur, idx):
    if len(cur) == len(blk): seqs.add(tuple(cur)); return
    for k in keys:
        if idx[k] < len(groups[k]):
            idx[k] += 1; rec(cur + [groups[k][idx[k]-1]], idx); idx[k] -= 1
rec([], {k: 0 for k in keys})
if os.environ.get('FULL'): seqs = set(itertools.permutations(blk))
seqs = sorted(seqs)
print(len(seqs), 'variants', file=sys.stderr)
WB = '../../../../studio/gametools/workbench.py'
def run(i):
    fn = '%s.i%d.c' % (base, i)
    open(fn, 'w').write('\n'.join(L[:a-1] + list(seqs[i]) + L[b:]))
    r = subprocess.run([sys.executable, WB, 'judge', '--profile', prof, name, fn], capture_output=True, text=True)
    o = r.stdout
    try: j = json.loads(o[o.index('{'):]); return (j['diffs'], j['size'], i)
    except Exception: return (999, 0, i)
with ThreadPoolExecutor(6) as ex: res = sorted(ex.map(run, range(len(seqs))))
for d, sz, i in res[:8]: print(d, sz, i, ' | '.join(x.strip() for x in seqs[i]))
