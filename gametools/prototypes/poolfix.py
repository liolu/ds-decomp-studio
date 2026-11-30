"""poolfix.py IN OUT [-j 6] : repair judge matches whose literal pool points to the wrong data (relcheck DIFFERENT,
submit says "ROM differs"). IN = a submit-many folder (NAME.c + results.json with profiles); fixed files that judge
MATCH and relcheck SAME go to OUT/NAME.c + OUT/results.json, ready for `workbench.py submit-many OUT`.

Two repairs, from relcheck's pool alignment (target .word list vs the candidate's .text ABS32 relocations):
  1. '@N' vs a data symbol T: the C wrote a string literal, the original points to the game's own string T (already
     matched as data, so the literal is a second copy and shifts the overlay). The literal whose text equals T's
     bytes becomes T, with `extern char T[];` added.
  2. X vs B+0xK: X is a symbol that does not exist (or another module's symbol at that address); the original uses
     an offset into B. Every use of X becomes `(*(TYPE *)((u8 *)&B + 0xK))` (arrays: `((TYPE *)((u8 *)&B + 0xK))`)
     and its extern goes away.
Why (HoM r45, 2026-11-30): 25 of 56 matches (mostly sweep matches without AI) were byte-identical but "ROM differs";
relcheck had passed them because it never read the overlays' symbols.txt (fixed). Run from the game dir.
"""
import argparse
import json
import re
import subprocess
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))


def c_string(raw):
    """C literal text for bytes up to the first zero (escapes as mwcc reads them)."""
    out = []
    for b in raw.split(b'\0', 1)[0]:
        out.append(chr(b))
    return ''.join(out)


def unescape(lit):
    try:
        return bytes(lit, 'latin-1').decode('unicode_escape')
    except Exception:  # noqa: BLE001
        return None


def data_string(name):
    r = subprocess.run([sys.executable, str(HERE.parent / 'workbench.py'), 'data', name], capture_output=True,
                       text=True)
    try:
        d = json.loads(r.stdout.lstrip('﻿'))
    except Exception:  # noqa: BLE001
        return None
    return d.get('string')


def fix(src, words, cand):
    """Return (new source, notes) or (None, reason)."""
    cand = [c for c in cand if not c.startswith('.')]
    if len(words) != len(cand):
        return None, f'pool length differs {len(words)} vs {len(cand)}'
    notes, externs = [], []
    for w, c in zip(words, cand):
        if w == c:
            continue
        if c.startswith('@'):
            s = data_string(w)
            if s is None:
                return None, f'{w}: no string'
            lits = [m for m in re.finditer(r'"((?:[^"\\\n]|\\.)*)"', src) if unescape(m.group(1)) == s]
            if not lits:
                return None, f'{w}: no literal "{s[:30]}"'
            m = lits[0]
            src = src[:m.start()] + w + src[m.end():]
            externs.append(f'extern char {w}[];')
            notes.append(f'literal -> {w}')
            continue
        m = re.match(r'(\w+)\+(0x[0-9a-fA-F]+)$', w)
        if m:
            base, off = m.group(1), m.group(2)
            d = re.search(r'^\s*extern\s+([^;()]+?)\s+(\**)\b' + re.escape(c) + r'\b\s*(\[[^\]]*\])?\s*;[^\n]*\n', src,
                          re.M)
            if not d:
                return None, f'{c}: no extern'
            typ = d.group(1).strip() + ' ' + d.group(2)
            src = src[:d.start()] + src[d.end():]
            if d.group(3):
                rep = f'(({typ.strip()} *)((u8 *)&{base} + {off}))'
            else:
                rep = f'(*({typ.strip()} *)((u8 *)&{base} + {off}))'
            src = re.sub(r'\b' + re.escape(c) + r'\b', rep, src)
            if not re.search(r'\b' + re.escape(base) + r'\b', src.replace(rep, '')):
                externs.append(f'extern u8 {base}[];')
            notes.append(f'{c} -> {base}+{off}')
            continue
        return None, f'unhandled {c} vs {w}'
    if not notes:
        return None, 'nothing to fix'
    lines = src.split('\n')
    at = max((i for i, l in enumerate(lines) if l.startswith('#include')), default=0) + 1
    lines[at:at] = sorted(set(externs))
    return '\n'.join(lines), notes


def job(a):
    name, path, prof = a
    import relcheck
    import workbench as wb
    src = Path(path).read_text(encoding='utf-8', errors='replace').lstrip('﻿')
    wb.select_module(name)
    same, words, cand, msg = relcheck.check(name, src, prof)
    if same is None or same:
        return name, None, msg or 'already SAME'
    new, notes = fix(src, words, cand)
    if new is None:
        return name, None, notes
    r = wb.judge(name, new, prof)
    if not r.get('match'):
        return name, None, f'no longer matches ({r.get("diffs")} diffs) after {notes}'
    same2, w2, c2, _ = relcheck.check(name, new, prof)
    if not same2:
        return name, None, f'still DIFFERENT {w2} vs {c2}'
    return name, new, notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('inp', nargs='+'); ap.add_argument('--out', required=True); ap.add_argument('-j', type=int, default=6)
    a = ap.parse_args()
    jobs = []
    for d in map(Path, a.inp):
        res = json.loads((d / 'results.json').read_text(encoding='utf-8'))
        for n, v in res.items():
            if (d / f'{n}.c').exists() and v.get('match'):
                jobs.append((n, str(d / f'{n}.c'), v.get('profile') or '2.0/sp1p5'))
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    got = {}
    with Pool(a.j) as pool:
        for n, new, notes in pool.imap_unordered(job, jobs):
            print(('FIXED ' if new else 'skip  ') + n, notes, flush=True)
            if new:
                prof = next(p for x, _, p in jobs if x == n)
                body = re.sub(r'^/\*\s*compiler:[^\n]*\*/\n', '', new)
                (out / f'{n}.c').write_text(f'/* compiler: {prof} */\n' + body, encoding='utf-8', newline='\n')
                got[n] = {'status': 'match', 'match': True, 'profile': prof, 'k': [0, 0]}
    (out / 'results.json').write_text(json.dumps(got, indent=0), encoding='utf-8')
    print(f'{len(got)}/{len(jobs)} fixed -> {out}')


if __name__ == '__main__':
    main()
