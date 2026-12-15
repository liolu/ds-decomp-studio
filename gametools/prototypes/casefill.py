"""casefill.py NAME FILE.c OUT.c [--profile P] [--max 40] : add explicit empty `case k: break;` labels to a switch so
mwcc builds the same jump table / compare tree as the target.

mwcc (1.2 and 2.0) chooses between a jump table and a binary compare tree from the DENSITY of the case labels: a
target with `cmp r0,#0; addge pc,pc,r0,lsl #2` whose table entries mostly branch to the common exit had explicit
labels that only `break` (they are invisible in the asm because they jump where `default` jumps). For each switch in
FILE (the first one by default) the tool tries every contiguous run of missing values inside [0, max case] that
touches an existing case or 0 (length 1..8), inserted as `case a: ... case b: break;` at the top of the switch,
judges each with workbench.py judge, keeps the best (fewest diffs, size first) and writes OUT.c.
Closed: Heroes of Mana func_ov123_020b2ae4 (r60 c21, 1.2/sp3): cases 1-4 explicit -> 0..20 table split at 26 like
the target (0-3 / 0-4 / 0-2 gave the wrong split). Technique id: switch-casefill. Run from the game dir.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

WB = str(Path('../../../../studio/gametools/workbench.py'))


def judge(name, prof, text, tmp):
    tmp.write_text(text, encoding='utf-8')
    r = subprocess.run([sys.executable, WB, 'judge', '--profile', prof, name, str(tmp)], capture_output=True,
                       text=True, timeout=110)
    try:
        j = json.loads(r.stdout[r.stdout.index('{'):])
    except ValueError:
        return (9, 10 ** 6)
    if j.get('match'):
        return (0, 0)
    return (1 if j.get('size') == j.get('target_size') else 2, j.get('diffs', 10 ** 5))


def main():
    a = sys.argv[1:]
    prof, mx = None, 40
    if '--profile' in a:
        i = a.index('--profile'); prof = a[i + 1]; del a[i:i + 2]
    if '--max' in a:
        i = a.index('--max'); mx = int(a[i + 1]); del a[i:i + 2]
    name, src, out = a[0], Path(a[1]), Path(a[2])
    text = src.read_text(encoding='utf-8')
    if prof is None:
        m = re.match(r'/\* compiler: (.*?) \*/', text)
        prof = m.group(1) if m else '2.0/sp1p5'
    m = re.search(r'switch\s*\([^{]*\)\s*\{\n', text)
    if not m:
        raise SystemExit('no switch')
    # case labels of this switch (rough: up to the next 'switch' or end of file)
    rest = text[m.end():]
    nxt = re.search(r'\bswitch\s*\(', rest)
    body = rest[:nxt.start()] if nxt else rest
    cases = sorted({int(x, 0) for x in re.findall(r'\bcase\s+(-?(?:0x[0-9a-fA-F]+|\d+))\s*:', body)})
    top = min(max(cases), mx)
    missing = [v for v in range(0, top + 1) if v not in cases]
    runs = set()
    for lo in missing:
        for ln in range(1, 9):
            hi = lo + ln - 1
            if any(v not in missing for v in range(lo, hi + 1)):
                break
            if lo == 0 or (lo - 1) in cases or (hi + 1) in cases:
                runs.add((lo, hi))
    tmp = out.with_suffix('.casefill.tmp.c')
    best = (judge(name, prof, text, tmp), None)
    print('as is:', best[0], 'cases', cases, flush=True)
    for lo, hi in sorted(runs):
        lab = ''.join(f'    case {v}:\n' for v in range(lo, hi + 1)) + '        break;\n'
        v = text[:m.end()] + lab + text[m.end():]
        s = judge(name, prof, v, tmp)
        print(f'  {lo}-{hi}: {s}', flush=True)
        if s < best[0]:
            best = (s, v)
            if s == (0, 0):
                break
    tmp.unlink(missing_ok=True)
    if best[1]:
        out.write_text(best[1], encoding='utf-8')
        print('best', best[0], '-> wrote', out)
    else:
        print('no improvement')


if __name__ == '__main__':
    main()
