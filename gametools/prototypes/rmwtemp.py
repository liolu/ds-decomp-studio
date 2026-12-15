"""rmwtemp.py NAME FILE OUT --profile P [--limit N]

Lever (HoM r60 c27, closed func_ov123_020b2478 1.2/sp4, 49 -> 0 diffs): a volatile register read-modify-write
`*(volatile T *)ADDR op= K;` gets a different vreg (so a different register, so a different post-RA schedule of
the next call's argument loads) when the read goes through a temp:
`{ u32 x = *(volatile T *)ADDR; *(volatile T *)ADDR = x op K; }` -- what an SDK inline setter with a
parameter (GXS_SetVisiblePlane(0)) produces. The script tries the temp form on each compound-assign volatile RMW
alone, then each run of consecutive RMWs on the same address together (the closing case needed both
`0x4001000 &= ~0x1f00; 0x4001000 &= ~0xe000;` at once), greedy (keeps each change that lowers the diff count),
writes OUT and prints the counts.
"""
import argparse, json, re, subprocess, sys
ap = argparse.ArgumentParser()
ap.add_argument('name'); ap.add_argument('file'); ap.add_argument('out')
ap.add_argument('--profile', required=True); ap.add_argument('--limit', type=int, default=40)
a = ap.parse_args()
def judge(src):
    tmp = a.out + '.tmp.c'; open(tmp, 'w').write(src)
    o = subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', a.profile, a.name, tmp], capture_output=True, text=True, timeout=110).stdout
    try: d = json.loads(o[o.find('{'):])
    except Exception: return 9999
    return 0 if d.get('match') else d['diffs'] if d.get('status') == 'near' else 9999
RX = re.compile(r'^(\s*)\*\(volatile (u\d+) \*\)(\w+) (&|\||\^|\+|-)= ([^;]+);\s*$')
lines = open(a.file).read().split('\n')
best = judge('\n'.join(lines)); print('base', best)
for i, l in enumerate(lines[:]):
    m = RX.match(l)
    if not m or a.limit <= 0: continue
    a.limit -= 1
    ind, ty, ad, op, k = m.groups()
    cand = lines[:]
    cand[i] = '%s{ %s x = *(volatile %s *)%s; *(volatile %s *)%s = x %s %s; }' % (ind, ty, ty, ad, ty, ad, op, k)
    n = judge('\n'.join(cand)); print('line', i + 1, n)
    if n < best:
        best, lines = n, cand
        if n == 0: break
def conv(L, i):
    ind, ty, ad, op, k = RX.match(L[i]).groups()
    L[i] = '%s{ %s x = *(volatile %s *)%s; *(volatile %s *)%s = x %s %s; }' % (ind, ty, ty, ad, ty, ad, op, k)
i = 0
while best and i < len(lines):
    m = RX.match(lines[i])
    j = i
    while m and j + 1 < len(lines) and RX.match(lines[j + 1]) and RX.match(lines[j + 1]).group(3) == m.group(3):
        j += 1
    if m and j > i:
        cand = lines[:]
        for q in range(i, j + 1): conv(cand, q)
        n = judge('\n'.join(cand)); print('run', i + 1, '-', j + 1, n)
        if n < best: best, lines = n, cand
    i = j + 1
open(a.out, 'w').write('\n'.join(lines)); print('best', best)
