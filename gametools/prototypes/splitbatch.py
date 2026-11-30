"""splitbatch.py DIR [--max 150] : split a submit-many folder (NAME.c + results.json) into one folder per module
(main, itcm, ov000...), big modules cut into chunks of --max, as DIR_<module>[_<k>]/ . Prints the folders in order.

Why (HoM USA/JP 2026-11-29): one submit-many of 1400 files spends a full ROM rebuild (~1 min) for each culprit
group it removes, and one crash at the end (delinks.txt write) lost the whole batch. Small per-module batches
localise the failures and keep what passed (each batch is pending on its own; one `workbench commit` at the end).
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import workbench as wb  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir'); ap.add_argument('--max', type=int, default=150)
    a = ap.parse_args()
    sys.stdout.reconfigure(newline=chr(10))  # Windows text mode writes CR LF; bash keeps the CR in $(...)
    d = Path(a.dir)
    res = json.loads((d / 'results.json').read_text(encoding='utf-8'))
    groups = {}
    for n, v in res.items():
        if not v.get('match') or not (d / f'{n}.c').exists():
            continue
        m = wb.select_module(n)
        groups.setdefault(m, []).append(n)
    wb.select_module('main')
    order = sorted(groups, key=lambda m: (m != 'main', m != 'itcm', m))
    for m in order:
        names = sorted(groups[m])
        for k in range(0, len(names), a.max):
            part = names[k:k + a.max]
            out = Path(f'{d}_{m}' + (f'_{k // a.max}' if len(names) > a.max else ''))
            out.mkdir(exist_ok=True)
            sub = {}
            for n in part:
                shutil.copy(d / f'{n}.c', out / f'{n}.c')
                v = dict(res[n]); v.pop('submit', None); sub[n] = v
            (out / 'results.json').write_text(json.dumps(sub, indent=0), encoding='utf-8')
            print(out.as_posix())


if __name__ == '__main__':
    main()
