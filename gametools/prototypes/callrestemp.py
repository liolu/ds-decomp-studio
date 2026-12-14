"""callrestemp.py NAME FILE.c OUT.c [--profile P] [--temp r] : route call results through a local before the store.

For every statement `LHS = f(...);` whose LHS is not a plain identifier (array element, field, *ptr), it writes
`T = f(...);` + `LHS = T;` instead, with T an existing local (--temp, default: the first local already used that way
in FILE, else a new `s32 _crt;` declared last). Judges: all statements rewritten, then greedy one by one (keeps every
rewrite that does not add diffs), with workbench.py judge and FILE's `/* compiler: */` profile; writes OUT.c (best).

Why: mwcc 2.0 gives the call result a user-local vreg (early index, coloured first) when it goes through a named
local, and a compiler temp otherwise; the store then reads it from another register / in another order. A draft that
stores `g.st[i] = f(...)` directly is off by a register pair on every such store.
Closed: Heroes of Mana func_ov120_020ea1f0 (12 -> 0, r60 c10, 2026-12-14, 2.0/sp1p5) = the shape of its matched
sibling func_ov117_020e2f00 (`r = f(k, b, p); g.st[off + k] = r;`). Technique id: callres-temp.
Run from the game dir.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

WB = str(Path('../../../../studio/gametools/workbench.py'))
STMT = re.compile(r'^(\s*)([^=;]*?[\[\].>*][^=;]*?)\s*=\s*([A-Za-z_]\w*\s*\(.*\));\s*$')


def judge(name, prof, path):
    r = subprocess.run([sys.executable, WB, 'judge', '--profile', prof, name, path], capture_output=True, text=True)
    out = r.stdout
    try:
        j = json.loads(out[out.index('{'):])
        return (0 if j.get('status') == 'match' else 1, j.get('diffs', 999) if j.get('size') == j.get('target_size') else 999)
    except Exception:
        return (1, 9999)


def main():
    a = sys.argv[1:]
    name, src, out = a[0], Path(a[1]), Path(a[2])
    text = src.read_text(encoding='utf-8')
    prof = None
    if '--profile' in a:
        prof = a[a.index('--profile') + 1]
    else:
        m = re.search(r'/\*\s*compiler:\s*(.*?)\s*\*/', text)
        prof = m.group(1) if m else '2.0/sp1p5'
    temp = a[a.index('--temp') + 1] if '--temp' in a else None
    lines = text.split('\n')
    if temp is None:
        for l in lines:
            m = re.match(r'^\s*([A-Za-z_]\w*)\s*=\s*[A-Za-z_]\w*\s*\(', l)
            if m:
                temp = m.group(1)
                break
    if temp is None or not re.search(r'^\s+\w[\w\s\*]*\b' + re.escape(temp) + r'\s*;', text, re.M):
        temp = '_crt'
        for i, l in enumerate(lines):
            if re.match(r'^\w.*\b' + re.escape(name) + r'\s*\(.*\)\s*\{\s*$', l):
                j = i + 1
                while j < len(lines) and re.match(r'^\s+[A-Za-z_][\w\s\*]*;\s*$', lines[j]):
                    j += 1
                lines.insert(j, '    s32 _crt;')
                break
    sites = [i for i, l in enumerate(lines) if STMT.match(l)]
    print(len(sites), 'call stores, temp', temp, 'profile', prof)

    def build(sel):
        res = []
        for i, l in enumerate(lines):
            m = STMT.match(l) if i in sel else None
            if m:
                res.append(f'{m.group(1)}{temp} = {m.group(3)};')
                res.append(f'{m.group(1)}{m.group(2)} = {temp};')
            else:
                res.append(l)
        return '\n'.join(res)

    tmp = out.with_suffix('.try.c')
    tmp.write_text(build(set()), encoding='utf-8')
    best = judge(name, prof, str(tmp))
    bsel = set()
    print('base', best)
    tmp.write_text(build(set(sites)), encoding='utf-8')
    s = judge(name, prof, str(tmp))
    print('all', s)
    if s <= best:
        best, bsel = s, set(sites)
    for i in sites:
        sel = bsel ^ {i}
        tmp.write_text(build(sel), encoding='utf-8')
        s = judge(name, prof, str(tmp))
        print('toggle line', i + 1, s)
        if s < best:
            best, bsel = s, sel
    out.write_text(build(bsel), encoding='utf-8')
    print('best', best, 'rewritten lines', sorted(x + 1 for x in bsel), '->', out)


if __name__ == '__main__':
    main()
