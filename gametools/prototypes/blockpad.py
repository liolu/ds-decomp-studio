"""blockpad.py NAME FILE OUT --profile P [--base o] [--lines A-B]

Block-cut lever (+1 raw pcode, no final instruction). mwcc 2.0/sp1p5 starts a new scheduling block when a statement
BEGINS with > 100 raw pcodes in the current block (stmtcount.py). If the target's cut falls one statement EARLIER than
ours (postsched.py --target shows an order that differs only around one store, and the block boundaries differ by
one statement), we need +1 pcode before that point. A call to an identity inline `static inline T *bp_id(T *p) {
return p; }` costs exactly one copy pcode at codegen (coalesced away later: same final code).

The tool finds the type of BASE (parameter or local `T *BASE`), and for every statement line in the range that
contains `BASE->`, rewrites its first `BASE->` to `bp_id(BASE)->`, judges, and keeps the best (lowest diffs) in OUT.
Each result is printed. Run from the game dir.

Closed func_ov004_020bf9e0 (HoM r60 c41, 9 -> 0): `self(o)->v1c = V3(0, 0, 0);` moved the v1c.z store into block 2
(the statement started at 101 pcodes instead of 100), matching the target's str [r5,#0x20] placement.
"""
import argparse, json, re, subprocess, sys

ap = argparse.ArgumentParser()
ap.add_argument('name'); ap.add_argument('file'); ap.add_argument('out')
ap.add_argument('--profile', required=True)
ap.add_argument('--base', default='o')
ap.add_argument('--lines', default=None)
a = ap.parse_args()

src = open(a.file).read().replace('\r\n', '\n')
lines = src.split('\n')
m = re.search(r'([A-Za-z_]\w*)\s*\*\s*' + re.escape(a.base) + r'\b\s*[,)=;]', src)
if not m:
    sys.exit('type of %s not found' % a.base)
T = m.group(1)
helper = 'static inline %s *bp_id(%s *p) { return p; }\n' % (T, T)
# helper goes right before the function definition
fdef = re.search(r'^[^\n;{}]*\b' + re.escape(a.name) + r'\s*\([^;{]*\)\s*\{', src, re.M)
if not fdef:
    sys.exit('definition of %s not found' % a.name)
def_line = src[:fdef.start()].count('\n')
lo, hi = (map(int, a.lines.split('-')) if a.lines else (def_line + 2, len(lines)))
ext = '.cpp' if a.file.endswith('.cpp') else '.c'


def judge(path):
    out = subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', a.profile,
                          a.name, path], capture_output=True, text=True).stdout
    try:
        j = json.loads(out)
        return (0 if j.get('match') else j.get('diffs', 9999)), j.get('status')
    except Exception:
        return 9999, 'error'


best = judge(a.file) + ('base',)
print('base', best[1], best[0], flush=True)
best_src = src
for ln in range(lo, min(hi, len(lines)) + 1):
    L = lines[ln - 1]
    tok = a.base + '->'
    k = L.find(tok)
    if k < 0 or (k > 0 and (L[k - 1].isalnum() or L[k - 1] == '_')):
        continue
    nl = list(lines)
    nl[ln - 1] = L[:k] + 'bp_id(%s)->' % a.base + L[k + len(tok):]
    nl.insert(def_line, helper.rstrip('\n'))
    s = '\n'.join(nl)
    tmp = a.out.rsplit('.', 1)[0] + '_try' + ext
    open(tmp, 'w').write(s)
    d, st = judge(tmp)
    print('line %d: %s %s | %s' % (ln, st, d, L.strip()[:70]), flush=True)
    if d < best[0]:
        best = (d, st, ln); best_src = s
        if d == 0:
            break
open(a.out, 'w').write(best_src)
print('BEST', best)
