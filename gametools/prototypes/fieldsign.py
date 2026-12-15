"""fieldsign.py NAME FILE OUT --profile P [--max N] [--only a,b]

Flips the signedness of each 16/8-bit struct field or local (s16 <-> u16, s8 <-> u8) of FILE one at a time, judges every
variant with workbench judge and writes the best one (lowest diffs, then smallest size gap) to OUT.

Why: mwcc 2.0 CSEs the narrowing of a value stored to two fields of the SAME type: `o->a = e; o->b = e;` with s32 e
and both fields s16 gives `lsl r,#16; asr r,#16` once and two strh, where the target has a plain ldr + two strh.
Giving the two fields different signedness (one u16, one s16) makes the two narrowings different expressions, no
CSE, no conversion code. The same flip also turns ldrsh <-> ldrh reads.
Closed SetOneFlyArmWork (HoM r60 c22, h22 u16 next to h4c s16).
Run from the game dir.
"""
import argparse
import json
import re
import subprocess
import sys

WB = '../../../../studio/gametools/workbench.py'
FLIP = {'s16': 'u16', 'u16': 's16', 's8': 'u8', 'u8': 's8'}
FIELD = re.compile(r'^(\s+)(s16|u16|s8|u8)(\s+)(\w+)\s*;', re.M)


def judge(name, path, prof):
    out = subprocess.run([sys.executable, WB, 'judge', '--profile', prof, name, path],
                         capture_output=True, text=True, timeout=115).stdout
    for line in out.splitlines():
        if line.startswith('{'):
            d = json.loads(line)
            return d.get('status'), d.get('diffs', 9999), abs(d.get('size', 0) - d.get('target_size', 0))
    return 'error', 9999, 9999


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('file')
    ap.add_argument('out')
    ap.add_argument('--profile', required=True)
    ap.add_argument('--max', type=int, default=12)
    ap.add_argument('--only', default='')
    a = ap.parse_args()
    src = open(a.file).read()
    only = set(x for x in a.only.split(',') if x)
    best = (judge(a.name, a.file, a.profile), src, 'base')
    print('base', best[0])
    tmp = a.out + '.try.c'
    n = 0
    for m in FIELD.finditer(src):
        if only and m.group(4) not in only:
            continue
        if n >= a.max:
            break
        n += 1
        var = src[:m.start(2)] + FLIP[m.group(2)] + src[m.end(2):]
        open(tmp, 'w').write(var)
        r = judge(a.name, tmp, a.profile)
        print(m.group(4), m.group(2), '->', FLIP[m.group(2)], r)
        if (r[0] == 'match') or (r[2], r[1]) < (best[0][2], best[0][1]):
            best = (r, var, m.group(4))
            if r[0] == 'match':
                break
    open(a.out, 'w').write(best[1])
    print('best', best[2], best[0])


if __name__ == '__main__':
    main()
