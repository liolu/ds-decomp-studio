"""clearscan.py [--report build/<ver>/report.json] : list the unmatched functions whose target asm holds mwcc's
inline byte-zero block, the code of the intrinsic `__builtin__clear(p, n)`:
  loop   `mov rC, #n/4` then 4x `strb rZ, [rP], #1` and `subs rC, rC, #1` / `bne`
  run    3+ `strb rZ, [rP, #k]` at consecutive offsets with the same zero register
memset, hand loops and struct copies never give that code (technique builtin-clear, HoM r59 b13: func_ov123_0207cdd4,
func_ov123_02081fd0 matched once the fill was written `__builtin__clear(p, n)`).
Prints NAME, size, kind and the line of the first instruction. Only the loop form is reliable: a run of strb #0
also comes from plain `x = 0` byte stores (HoM r59 b18: 7 run hits, none needed the intrinsic), so runs are listed only
with --runs. Run from the game dir.
Technique id: builtin-clear. Origin: Heroes of Mana r59 (2026-12-09).
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

STRB_POST = re.compile(r'^\s*strb\s+(\w+),\s*\[(\w+)\],\s*#(?:0x)?1\s*$')
STRB_OFF = re.compile(r'^\s*strb\s+(\w+),\s*\[(\w+)(?:,\s*#(0x[0-9a-f]+|\d+))?\]\s*$')


def scan(asm: str):
    lines = [l.split(';')[0].split('@')[0] for l in asm.splitlines()]
    found = []
    for i in range(len(lines) - 3):
        ms = [STRB_POST.match(lines[i + k]) for k in range(4)]
        if all(ms) and len({m.group(1) for m in ms}) == 1 and len({m.group(2) for m in ms}) == 1:
            found.append(('loop', i))
            break
    run, prev = [], None
    for i, l in enumerate(lines):
        m = STRB_OFF.match(l)
        if m:
            off = int(m.group(3), 0) if m.group(3) else 0
            if prev and m.group(1) == prev[0] and m.group(2) == prev[1] and off == prev[2] + 1:
                run.append(i)
            else:
                run = [i]
            prev = (m.group(1), m.group(2), off)
            if len(run) >= 3:
                found.append(('run', run[0]))
                break
        elif l.strip():
            prev, run = None, []
    return found


def main() -> None:
    import project
    import workbench as wb
    import auto_match as am
    args = sys.argv[1:]
    rep = Path(args[args.index('--report') + 1]) if '--report' in args else Path('build') / project.VERSION / 'report.json'
    r = json.loads(rep.read_text(encoding='utf-8'))
    todo = [(f['name'], int(f.get('size', 0))) for u in r['units'] for f in u.get('functions', [])
            if f.get('fuzzy_match_percent', 0) < 100]
    hits = 0
    for name, size in sorted(todo, key=lambda x: -x[1]):
        try:
            wb.select_module(name)
            asm = am.function_asm(name) or ''
        except (Exception, SystemExit):
            continue
        for kind, line in scan(asm):
            if kind == 'run' and '--runs' not in args:  # plain `= 0` byte stores give runs too (r59 b18: 0 of 7)
                continue
            hits += 1
            print(f'{name}\t{size}\t{kind}\tasm line {line}', flush=True)
    print(f'{hits} candidate(s) among {len(todo)} unmatched functions')


if __name__ == '__main__':
    main()
