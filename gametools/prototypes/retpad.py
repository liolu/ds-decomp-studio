"""retpad.py NAME FILE OUT --profile P [--max 8]

Block-cut lever, the reverse of voidsweep: give void callees a s32 or s64 return type. mwcc 2.0/sp1p5 emits a copy
pcode for every call result (1 for s32, 2 for s64: r0 and r1), even unused; the copies are dead and vanish from the
final code, but they count in the raw-pcode total that decides where a scheduling block is cut (a statement starting
past 100 raw pcodes opens a new block, see mwcc_ra/stmtcount.py). One block more = flag-setting peepholes
(mov+cmp -> movs) and scheduling no longer cross that point.

The tool lists the void prototypes of FILE that NAME calls, then judges: all -> s32, all -> s64, then the s64 set
grown one callee at a time in call order (first calls first), then each single callee s32/s64. It keeps the best
(lowest diffs) in OUT and prints every result. Run from the game dir.

Closed func_ov004_020c80c4 (HoM r60 c45, 1 -> 0 on 2.0/sp1p5): the if (p != 0) after operator new began at 93 raw
pcodes; 4 void callees (ctor-like inits) declared s64 = +8 -> 101, the if opened block 2 and the target's
mov r7,r0; cmp r7,#0 stayed unfused (with sp4/sp8 declaration order swapped for the 2.0 stack slots).
"""
import argparse, json, re, subprocess, sys

ap = argparse.ArgumentParser()
ap.add_argument('name'); ap.add_argument('file'); ap.add_argument('out')
ap.add_argument('--profile', required=True)
ap.add_argument('--max', type=int, default=8)
a = ap.parse_args()

src = open(a.file).read().replace('\r\n', '\n')
fdef = re.search(r'^[^\n;{}]*\b' + re.escape(a.name) + r'\s*\([^;{]*\)\s*\{', src, re.M)
if not fdef:
    sys.exit('definition of %s not found' % a.name)
body = src[fdef.end():]
protos = [m.group(1) for m in re.finditer(r'^\s*(?:extern\s+)?void\s+(\w+)\s*\([^;{]*\)\s*;', src[:fdef.start()], re.M)]
calls = sorted((body.find(p + '('), p) for p in protos if p + '(' in body)
callees = [p for _, p in calls][:a.max]
if not callees:
    sys.exit('no void callee')
ext = '.cpp' if a.file.endswith('.cpp') else '.c'
tmp = a.out + '.try' + ext


def variant(assign):
    s = src
    for p, t in assign.items():
        s = re.sub(r'^(\s*(?:extern\s+)?)void(\s+' + re.escape(p) + r'\s*\()', r'\g<1>' + t + r'\2', s, count=1, flags=re.M)
    return s


def judge(text):
    open(tmp, 'w').write(text)
    out = subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', a.profile,
                          a.name, tmp], capture_output=True, text=True).stdout
    try:
        j = json.loads(out)
        return (0 if j.get('match') else j.get('diffs', 9999)), j.get('status'), j.get('size')
    except Exception:
        return 9999, 'error', None


tries = [{}, {p: 's32' for p in callees}, {p: 's64' for p in callees}]
for i in range(1, len(callees)):
    tries.append({p: 's64' for p in callees[:i]})
for p in callees:
    tries += [{p: 's32'}, {p: 's64'}]
best = None
for t in tries:
    d, st, size = judge(variant(t))
    print('%5s %-6s size %s  %s' % (d, st, size, ','.join('%s=%s' % kv for kv in t.items()) or '(base)'), flush=True)
    if best is None or d < best[0]:
        best = (d, t)
    if d == 0:
        break
open(a.out, 'w').write(variant(best[1]))
print('best', best[0], best[1], '->', a.out)
