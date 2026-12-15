"""protosign.py NAME FILE OUT --profile P [-j 4] [--nocast]

Flips the signedness (s32<->u32, s16<->u16, s8<->u8, int->u32) of each parameter of each callee PROTOTYPE declared
in FILE (lines `extern T f(...);` or `T f(...);` at column 0, not the function being matched), one at a time, judges
every variant and keeps improvements greedily; writes the best to OUT.
With --nocast it also drops explicit `(s32)x` / `(u32)x` casts of plain identifiers in call arguments of that
callee when the cast is the whole argument (the implicit conversion through the prototype is then the only one).

Why: the implicit conversion of an argument to the callee's parameter type decides when mwcc 2.0 creates the vreg of
the converted value (u32 local passed to an s32 parameter = a conversion node; to a u32 parameter = the local's own
vreg). Vreg index order drives the optimistic colouring order (mwcc_ra NOTES.md), so one parameter's signedness swaps
two callee-saved registers between long-lived locals. Declaration order, local types and statement order did not.
Closed MoveScreenRGB_Aengine (HoM r60 c33): func_0202d478(s32, u32) with `tot` passed uncast (+ `(s32)cur` in the
multiplications) gave tot r5 / lo r6 / cur r7 like the target. Run from the game dir.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

WB = '../../../../studio/gametools/workbench.py'
FLIP = {'s32': 'u32', 'u32': 's32', 'int': 'u32', 's16': 'u16', 'u16': 's16', 's8': 'u8', 'u8': 's8'}
PROTO = re.compile(r'^((?:extern\s+)?[\w\s\*]+?\b(\w+)\s*\()([^)]*)(\)\s*;)', re.M)


def judge(name, path, prof):
    r = subprocess.run([sys.executable, WB, 'judge', '--profile', prof, name, path], capture_output=True, text=True,
                       timeout=115, env=dict(os.environ, WB_FULL='0'))
    for line in r.stdout.splitlines():
        if line.startswith('{'):
            d = json.loads(line)
            return (d.get('diffs') if d.get('diffs') is not None else 9999,
                    abs((d.get('size') or 0) - (d.get('target_size') or 0)), d.get('status'))
    return 9999, 9999, 'error'


def variants(src, name, nocast):
    out = []
    for m in PROTO.finditer(src):
        fn = m.group(2)
        if fn == name:
            continue
        params = m.group(3).split(',')
        for i, p in enumerate(params):
            toks = p.split()
            if not toks or toks[0] not in FLIP or '*' in p:
                continue
            np = list(params)
            np[i] = p.replace(toks[0], FLIP[toks[0]], 1)
            new = src[:m.start(3)] + ','.join(np) + src[m.end(3):]
            out.append((f'{fn} arg{i} {toks[0]}->{FLIP[toks[0]]}', new))
            if nocast:
                # drop (s32)/(u32) casts on identifiers inside calls of fn
                def strip(mm):
                    # only a whole argument that is a cast identifier: `, (s32)tot)` (keeps `d * (s32)cur`)
                    return re.sub(r'([(,]\s*)\((?:s32|u32|int)\)\s*(\w+)(\s*(?=[,)]))', r'\1\2\3', mm.group(0))
                new2 = re.sub(r'\b' + fn + r'\s*\([^;]*?\)\s*;', strip, new)
                if new2 != new:
                    out.append((f'{fn} arg{i} {toks[0]}->{FLIP[toks[0]]} nocast', new2))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('file')
    ap.add_argument('out')
    ap.add_argument('--profile', required=True)
    ap.add_argument('-j', type=int, default=4)
    ap.add_argument('--nocast', action='store_true')
    a = ap.parse_args()
    best = open(a.file).read()
    tmpdir = os.path.join(os.path.dirname(os.path.abspath(a.out)), 'protosign_tmp')
    os.makedirs(tmpdir, exist_ok=True)
    ext = os.path.splitext(a.file)[1]
    bp = os.path.join(tmpdir, 'base' + ext)
    open(bp, 'w').write(best)
    bs = judge(a.name, bp, a.profile)
    print('base', bs)
    improved = True
    while improved and bs[0] > 0:
        improved = False
        vs = variants(best, a.name, a.nocast)

        def run(iv):
            i, (lab, txt) = iv
            p = os.path.join(tmpdir, f'v{i}{ext}')
            open(p, 'w').write(txt)
            return lab, txt, judge(a.name, p, a.profile)
        with ThreadPoolExecutor(a.j) as ex:
            res = list(ex.map(run, enumerate(vs)))
        for lab, txt, s in res:
            print(f'{s[0]:5} {s[1]:3} {lab}')
        cand = min(res, key=lambda r: r[2][:2], default=None)
        if cand and cand[2][:2] < bs[:2]:
            best, bs, improved = cand[1], cand[2], True
            print('keep', cand[0], bs)
    open(a.out, 'w').write(best)
    print('best', bs, '->', a.out)


if __name__ == '__main__':
    main()
