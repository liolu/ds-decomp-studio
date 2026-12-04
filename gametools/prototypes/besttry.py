"""besttry.py : index "function name -> best earlier attempt" over every build/hunt/**/results.json of a game.
Run from the game dir.

  besttry.py build                   (re)build build/hunt/besttry.json (incremental: a results.json is re-read only if
                                     its mtime changed; first run on Heroes of Mana: 470 files)
  besttry.py NAME [NAME...]          the 5 best attempts of each name (status, diffs, profile, file)
  besttry.py seed DIR NAMES|@LIST    copy the best attempt of each name to DIR/NAME.c|.cpp (with its profile line),
                                     only where DIR has no file yet or holds a raw m2c draft (no better file there)

Why (HoM r53, 2026-12-04): agents were told to "look for better earlier attempts under build/hunt/**"; the scan of 470
results.json took more than 2 minutes per agent and timed out, so they rewrote from raw m2c drafts. mk48.py also only
looked at the tour1 dirs when it picked the starting file. Rank: match < near < size < compile, then diffs. Files
without a results.json entry are not indexed (their status is unknown). Technique id: besttry-index."""
import json, os, re, shutil, sys
from pathlib import Path

HUNT = Path('build/hunt')
IDX = HUNT / 'besttry.json'
RANK = {'match': 0, 'near': 1, 'size': 2, 'compile': 3}
KEEP = 5


def _diffs(v):
    k = v.get('k')
    if isinstance(k, list) and len(k) > 1 and isinstance(k[1], (int, float)):
        return int(k[1])
    d = v.get('diffs')
    return int(d) if isinstance(d, (int, float)) else 9999


def build(quiet=False):
    old = json.loads(IDX.read_text(encoding='utf-8')) if IDX.exists() else {}
    seen = old.get('files', {})  # results.json path -> [mtime, [[name, rank, diffs, profile, file], ...]]
    files = {}
    for root, dirs, fs in os.walk(HUNT):
        dirs[:] = [d for d in dirs if d not in ('proto', 'tt', '__pycache__')]
        if 'results.json' not in fs:
            continue
        rj = os.path.join(root, 'results.json').replace('\\', '/')
        mt = os.path.getmtime(rj)
        if rj in seen and seen[rj][0] == mt:
            files[rj] = seen[rj]; continue
        try:
            data = json.load(open(rj, encoding='utf-8'))
        except (OSError, ValueError):
            continue
        rows = []
        for n, v in data.items():
            if not isinstance(v, dict):
                continue
            st = v.get('status') or ('match' if v.get('match') else None)
            if st not in RANK:
                continue
            for ext in ('.c', '.cpp'):
                f = os.path.join(root, n + ext).replace('\\', '/')
                if os.path.exists(f):
                    rows.append([n, RANK[st], 0 if st == 'match' else _diffs(v), v.get('profile'), f]); break
        files[rj] = [mt, rows]
    best = {}
    for _, rows in files.values():
        for n, r, d, p, f in rows:
            best.setdefault(n, []).append([r, d, p, f])
    for n in best:
        best[n] = sorted(best[n], key=lambda x: (x[0], x[1]))[:KEEP]
    IDX.write_text(json.dumps({'files': files, 'best': best}), encoding='utf-8')
    if not quiet:
        print(f'{len(files)} results.json, {len(best)} functions -> {IDX}')
    return best


def load():
    if not IDX.exists():
        return build(quiet=True)
    return json.loads(IDX.read_text(encoding='utf-8'))['best']


def is_raw_draft(src):
    """m2c output nobody edited: M2C markers or its temp_rN / var_rN / sp names."""
    return bool(re.search(r'\bM2C_|\btemp_r\d|\bvar_r\d|/\* (?:compiler: )?m2c', src))


def seed(out, names):
    best = load(); out = Path(out); out.mkdir(parents=True, exist_ok=True); n_ok = 0
    for n in names:
        if n not in best:
            continue
        r, d, p, f = best[n][0]
        cur = [out / (n + e) for e in ('.c', '.cpp') if (out / (n + e)).exists()]
        if cur and not is_raw_draft(cur[0].read_text(encoding='utf-8', errors='replace')):
            continue
        for c in cur:
            c.unlink()
        src = Path(f).read_text(encoding='utf-8-sig', errors='replace')
        if p and not src.lstrip().startswith('/* compiler:'):
            src = f'/* compiler: {p} */\n' + src
        (out / (n + Path(f).suffix)).write_text(src, encoding='utf-8', newline='\n')
        n_ok += 1
        print(f'{n}: {["match", "near", "size", "compile"][r]} {d} {p}  <- {f}')
    print(f'{n_ok} seeded in {out}')


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(1)
    if a[0] == 'build':
        build()
    elif a[0] == 'seed':
        names = [m for x in a[2:] for m in (open(x[1:], encoding='utf-8').read().split() if x.startswith('@') else [x])]
        seed(a[1], names)
    else:
        best = load()
        for n in a:
            print(n)
            for r, d, p, f in best.get(n, []):
                print(f'  {["match", "near", "size", "compile"][r]:7} {d:5} {p or "":45} {f}')
