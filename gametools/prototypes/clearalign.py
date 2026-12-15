"""clearalign.py NAME FILE OUT --profile P [--judge]

Lever (HoM r60 c27, closed func_ov123_020ac0e4 with 1.2/base -thumb): mwcc's __builtin__clear(X, n) picks its
store width from the ALIGNMENT OF THE DECLARED OBJECT X, not from a cast at the call: with `extern u8 X[]` it
emits a byte loop (movs r0,#n; strb; adds; subs; bne), with `extern u32 X[]` (or a u32 struct) it emits
`adds r0,rZ,#0; adds r1,rZ,#0; stmia r2!,{r0,r1}` x n/8 (thumb) from the zero register. A cast
`(K32 *)X` at the call does not help.
This script: (1) rewrites zeroing loops `for (d = (u64 *)X, i = 0; i < N; i++) *d++ = 0;` and
memset(X, 0, n) into __builtin__clear(X, bytes); (2) re-declares every cleared `extern u8 X[]` as
`extern u32 X[]` and turns the other `(X + off)` uses into `((u8 *)X + off)` so offsets stay bytes;
(3) with --judge, judges FILE and OUT and prints both diff counts.
"""
import argparse, json, re, subprocess, sys
ap = argparse.ArgumentParser()
ap.add_argument('name'); ap.add_argument('file'); ap.add_argument('out')
ap.add_argument('--profile', required=True); ap.add_argument('--judge', action='store_true')
a = ap.parse_args()
s = open(a.file).read()
cleared = set()
def loop(m):
    cleared.add(m.group(2)); return '__builtin__clear(%s, %d);' % (m.group(2), int(m.group(3), 0) * 8)
s = re.sub(r'for \((\w+) = \(u64 \*\)(\w+), \w+ = 0; \w+ < (\w+); \w+\+\+\) \*\1\+\+ = 0;', loop, s)
def ms(m):
    cleared.add(m.group(1)); return '__builtin__clear(%s, %s);' % (m.group(1), m.group(2))
s = re.sub(r'memset\((\w+), 0, (\w+)\);', ms, s)
for x in cleared:
    if re.search(r'extern u8 %s\[\];' % x, s):
        s = s.replace('extern u8 %s[];' % x, 'extern u32 %s[];' % x)
        s = re.sub(r'\(%s \+ ' % x, '((u8 *)%s + ' % x, s)
open(a.out, 'w').write(s)
print('cleared:', sorted(cleared))
if a.judge:
    for f in (a.file, a.out):
        o = subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', a.profile, a.name, f], capture_output=True, text=True, timeout=110).stdout
        d = json.loads(o[o.find('{'):]); print(f, d['status'], d['diffs'])
