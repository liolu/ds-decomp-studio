"""shapesweep.py NAME BASE.c VARIANTS.txt [-j 4] : judge hand-written source shapes of one spot, a second each.

Run from the game's folder. VARIANTS.txt holds blocks `OLD\\n----\\nNEW` separated by lines `====`: each block replaces
OLD (must occur in BASE.c) with NEW and judges the result with BASE.c's `/* compiler: ... */` profile; the variant
files go next to VARIANTS.txt as vN.c. Prints `N status diffs size target_size`. Threads + one workbench subprocess
per variant, so it also works where multiprocessing is refused. From HoM r59 n2 (run.py): 16 shapes of one address
in 30 s found `*(u16 *)((u8 *)(i * 2) + (u32)map)` for `ldrh rD, [Ridx, Rbase]` (MapScrolByPress) and
`((s32 *)&arr)[n << 1]` (func_ov007_020d09f4)."""
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

WB = Path(__file__).resolve().parent.parent / 'workbench.py'


def judge(name, prof, fn):
    env = dict(os.environ, WB_FULL='0')
    r = subprocess.run([sys.executable, str(WB), 'judge', '--profile', prof, name, fn], capture_output=True,
                       text=True, env=env, timeout=110)
    out = r.stdout
    try:
        j = json.loads(out[out.index('{'):])
        return f"{j.get('status')} {j.get('diffs')} {j.get('size')} {j.get('target_size')}"
    except Exception:
        return 'ERR ' + (out[-200:] + r.stderr[-200:]).replace('\n', ' ')


def main():
    a = sys.argv[1:]
    if len(a) < 3:
        print(__doc__)
        sys.exit(1)
    name, base, varf = a[:3]
    j = int(a[a.index('-j') + 1]) if '-j' in a else 4
    src = open(base, encoding='utf-8').read()
    m = re.match(r'/\*\s*compiler:\s*(.*?)\s*\*/', src)
    if not m:
        sys.exit(f'{base}: no /* compiler: ... */ first line')
    prof = m.group(1)
    jobs = []
    for i, v in enumerate(open(varf, encoding='utf-8').read().split('\n====\n')):
        if '\n----\n' not in v:
            continue
        old, new = v.split('\n----\n', 1)
        if old.strip() not in src:
            print(i, 'OLD NOT FOUND', flush=True)
            continue
        fn = os.path.join(os.path.dirname(os.path.abspath(varf)), f'v{i}.c')
        open(fn, 'w', encoding='utf-8').write(src.replace(old.strip(), new.strip()))
        jobs.append((i, fn))
    with ThreadPoolExecutor(j) as ex:
        for i, res in zip([i for i, _ in jobs], ex.map(lambda x: judge(name, prof, x[1]), jobs)):
            print(i, res, flush=True)


if __name__ == '__main__':
    main()
