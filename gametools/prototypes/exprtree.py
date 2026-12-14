"""exprtree.py NAME FILE.c OUT.c --line N --lhs "parity = " --op "^" --leaves "a;b;c" [--profile P] [-j 4] [--max K]

Enumerate every binary tree shape AND every leaf order of one associative/commutative expression
(`lhs (L op L op ... op L);` on source line N, 1-based) and judge each variant with workbench.py judge.
mwcc's operand order in the emitted `eor/orr/add/and rD, rA, rB` and its evaluation order (which value is computed
first, which register it gets) follow the source tree shape, not a canonical form, so when only commutative
operand pairs are swapped (eor r1, r2, r1 vs eor r1, r1, r2) the fix is one of the Catalan(n-1) * n! trees.
Leaves are separated by ';'. A leaf may list alternatives with '|' (e.g. "(i ^ prev) & 1|(prev ^ i) & 1").
Writes the best variant to OUT.c and prints the top 10 (diffs, tree).
Run from the game dir. Origin: HoM r60 c4 func_ov123_02090a5c (xor chain of 5 terms, 2 diffs).
"""
import argparse, itertools, json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

WB = str(Path('../../../../studio/gametools/workbench.py'))


def trees(leaves, op):
    if len(leaves) == 1:
        yield leaves[0]
        return
    for k in range(1, len(leaves)):
        for l in trees(leaves[:k], op):
            for r in trees(leaves[k:], op):
                yield f'({l} {op} {r})'


def judge(name, prof, path):
    out = subprocess.run([sys.executable, WB, 'judge', '--profile', prof, name, path],
                         capture_output=True, text=True).stdout
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except Exception:
        return 9999
    if d.get('match'):
        return 0
    if d.get('status') != 'near':
        return 1000 + d.get('diffs', 999)
    return d.get('diffs', 999)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name'); ap.add_argument('file'); ap.add_argument('out')
    ap.add_argument('--line', type=int, required=True)
    ap.add_argument('--lhs', required=True)
    ap.add_argument('--op', default='^')
    ap.add_argument('--leaves', required=True)
    ap.add_argument('--profile')
    ap.add_argument('-j', type=int, default=4)
    ap.add_argument('--max', type=int, default=5000)
    a = ap.parse_args()
    src = Path(a.file).read_text().splitlines(keepends=True)
    prof = a.profile or src[0].split('compiler:')[1].split('*/')[0].strip()
    indent = src[a.line - 1][:len(src[a.line - 1]) - len(src[a.line - 1].lstrip())]
    alts = [l.split('|') for l in a.leaves.split(';')]
    exprs = []
    for choice in itertools.product(*alts):
        for perm in itertools.permutations(choice):
            for t in trees(list(f'({x})' for x in perm), a.op):
                exprs.append(t)
    exprs = list(dict.fromkeys(exprs))[:a.max]
    print(f'{len(exprs)} variants, profile {prof}', flush=True)
    tmp = Path(a.out).with_suffix('')
    def job(ix):
        e = exprs[ix]
        lines = list(src)
        lines[a.line - 1] = f'{indent}{a.lhs}{e};\n'
        p = f'{tmp}.v{ix % (a.j * 2)}_{ix}.c'
        Path(p).write_text(''.join(lines))
        r = judge(a.name, prof, p)
        Path(p).unlink()
        return r, ix
    res = []
    with ThreadPoolExecutor(a.j) as ex:
        for n, (r, ix) in enumerate(ex.map(job, range(len(exprs)))):
            res.append((r, ix))
            if r == 0:
                print('MATCH', exprs[ix], flush=True)
            if n % 100 == 0:
                print(n, min(res)[0], flush=True)
    res.sort()
    for r, ix in res[:10]:
        print(r, exprs[ix])
    lines = list(src)
    lines[a.line - 1] = f'{indent}{a.lhs}{exprs[res[0][1]]};\n'
    Path(a.out).write_text(''.join(lines))


if __name__ == '__main__':
    main()
