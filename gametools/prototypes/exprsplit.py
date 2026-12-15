"""exprsplit.py NAME FILE OUT --profile P [--var V] [--max N]

Lever (HoM r60 c31, func_ov091_020d025c 15 -> 12 diffs): a local `p = a + b + c;` used at two call sites makes
mwcc CSE both uses into one value (one strength-reduced induction register). In the target the two sites were
DIFFERENT spellings of the same sum: one became the induction variable (`add sl, sl, #1` each loop), the other was
recomputed from a hoisted base (`add r0, r9, r4`). The script finds each single-assignment local `V = t1 + t2 [+ t3];`
(top-level `+` only), drops the assignment, and replaces each use of V by every permutation of the terms
(left-associated), greedy per use site (keeps a change that lowers the diff count), then writes OUT.
Run from the game dir. Each judge ~4 s: keep to one variable (--var) when the term count is 3+.
"""
import argparse, itertools, json, re, subprocess, sys

ap = argparse.ArgumentParser()
ap.add_argument('name'); ap.add_argument('file'); ap.add_argument('out')
ap.add_argument('--profile', required=True); ap.add_argument('--var'); ap.add_argument('--max', type=int, default=40)
a = ap.parse_args()
n_judged = 0


def judge(src):
    global n_judged
    n_judged += 1
    tmp = a.out + '.tmp.c'
    open(tmp, 'w').write(src)
    o = subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', a.profile,
                        a.name, tmp], capture_output=True, text=True, timeout=110).stdout
    try:
        d = json.loads(o[o.find('{'):])
    except Exception:
        return 9999
    return 0 if d.get('match') else d['diffs'] if d.get('status') == 'near' else 9999


def split_terms(e):
    depth, cur, out = 0, '', []
    i = 0
    while i < len(e):
        ch = e[i]
        if ch in '([':
            depth += 1
        elif ch in ')]':
            depth -= 1
        if depth == 0 and e[i:i + 3] == ' + ':
            out.append(cur.strip()); cur = ''; i += 3; continue
        cur += ch; i += 1
    out.append(cur.strip())
    return out


src = open(a.file).read()
best = judge(src)
print('base', best)
ASSIGN = re.compile(r'^(\s*)(\w+) = ([^;=]+);\s*$', re.M)
for m in list(ASSIGN.finditer(src)):
    v, expr = m.group(2), m.group(3)
    if a.var and v != a.var:
        continue
    terms = split_terms(expr)
    if len(terms) < 2:
        continue
    line = m.group(0)
    if line not in src:
        continue
    body = src.replace(line + '\n', '', 1) if line + '\n' in src else src.replace(line, '', 1)
    pos = src.find(line)
    # uses after the assignment, in the same text region
    nxt = re.search(r'\b%s = ' % v, body[pos:])
    end = pos + nxt.start() if nxt else len(body)
    uses = [u.start() for u in re.finditer(r'\b%s\b' % v, body) if pos <= u.start() < end]
    perms = [' + '.join(p) for p in itertools.permutations(terms)]
    choice = [perms[0]] * len(uses)

    def build(ch):
        s = body
        for off, rep in sorted(zip(uses, ch), reverse=True):
            s = s[:off] + rep + s[off + len(v):]
        return s
    cur = judge(build(choice))
    print(v, 'inlined', cur)
    for k in range(len(uses)):
        for p in perms:
            if n_judged >= a.max:
                break
            trial = list(choice); trial[k] = p
            d = judge(build(trial))
            print('  use', k, p, d)
            if d < cur:
                cur, choice = d, trial
    if cur < best:
        best, src = cur, build(choice)
        print('kept', v, best)
    break  # one assignment per run (positions of later ones change); rerun on OUT for the next
open(a.out, 'w').write(src)
print('best', best, 'judged', n_judged)
