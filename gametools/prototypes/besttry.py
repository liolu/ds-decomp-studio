"""besttry.py : index "function name -> best earlier attempt" over every build/hunt/**/results.json of a game.
Run from the game dir.

  besttry.py build                   (re)build build/hunt/besttry.json (incremental: a results.json is re-read only if
                                     its mtime changed; first run on Heroes of Mana: 470 files)
  besttry.py NAME [NAME...]          the 5 best attempts of each name (status, diffs, profile, file)
  besttry.py judgedir DIR...          judge every NAME.c|.cpp of each DIR on its header profile -> DIR/results.json, then build
  besttry.py unsent OUT              seed every non-asm attempt that judged MATCH for a still-unmatched function
  besttry.py profcheck DIR           fix the -profile flag of every DIR/NAME.c|.cpp header against the target
  besttry.py seed DIR NAMES|@LIST    copy the best attempt of each name to DIR/NAME.c|.cpp (with its profile line),
                                     only where DIR has no file yet or holds a raw m2c draft (no better file there);
                                     --better: also replace a file when a missdb entry ranks first (old -> .prev)

Why (HoM r53, 2026-12-04): agents were told to "look for better earlier attempts under build/hunt/**"; the scan of 470
results.json took more than 2 minutes per agent and timed out, so they rewrote from raw m2c drafts. mk48.py also only
looked at the tour1 dirs when it picked the starting file. Rank: match < near < size < compile, then diffs. Files
without a results.json entry are not indexed (their status is unknown). Technique id: besttry-index.

The miss database (missdb.sqlite, every judged AI/hand miss) is merged in at lookup time: its entries show as
`missdb#ID` and `seed` writes their code. HoM r55 list9: missdb held far better starts than build/hunt (ov123 7 vs
20 diffs, e966c 6 vs 30, bb518 5 vs 17)."""
import json, os, re, shutil, sqlite3, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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
        if not isinstance(data, dict):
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


MISSDB = Path(os.environ.get('MISSDB') or Path(__file__).resolve().parents[3] / 'missdb.sqlite')


def _missdb(names):
    """name -> [[rank, diffs, profile, 'missdb#ID'], ...] for this game (near/size only, best first). One indexed
    query per name (misses_fn = game, func): a scan of the whole game reads GBs of code pages."""
    if not MISSDB.exists() or not names:
        return {}
    out = {}
    try:
        from project import ROOT
        c = sqlite3.connect(f'file:{MISSDB}?mode=ro', uri=True, timeout=30)
        for n in names:
            rows = c.execute("SELECT status, diffs, profile, id FROM misses WHERE game = ? AND func = ? AND status IN "
                             "('near', 'size') ORDER BY status != 'near', diffs LIMIT ?", (ROOT.name, n, KEEP)).fetchall()
            if rows:
                out[n] = [[RANK[st], d if d is not None else 9999, p, f'missdb#{i}'] for st, d, p, i in rows]
    except Exception as e:
        print(f'missdb: {e}', file=sys.stderr)
    return out


def _code(f):
    """(source, suffix) of an index entry: a file path or missdb#ID."""
    if f.startswith('missdb#'):
        from project import ROOT  # noqa: F401
        c = sqlite3.connect(f'file:{MISSDB}?mode=ro', uri=True, timeout=30)
        code = c.execute('SELECT code FROM misses WHERE id = ?', (int(f[7:]),)).fetchone()[0]
        return code, '.cpp' if re.search(r'::|\bclass\b|\btemplate\s*<', code) else '.c'
    return Path(f).read_text(encoding='utf-8-sig', errors='replace'), Path(f).suffix


def load(names=()):
    best = build(quiet=True) if not IDX.exists() else json.loads(IDX.read_text(encoding='utf-8'))['best']
    for n, rows in _missdb(names).items():
        best[n] = sorted(best.get(n, []) + rows, key=lambda x: (x[0], x[1]))[:KEEP]
    return best


def is_raw_draft(src):
    """m2c output nobody edited: M2C markers or its temp_rN / var_rN / sp names."""
    return bool(re.search(r'\bM2C_|\btemp_r\d|\bvar_r\d|/\* (?:compiler: )?m2c', src))


def fix_profile(name, p):
    """-profile only when the target calls __PROFILE_ENTRY in its prologue (HoM r55 list16: func_ov112_020e2370
    seeded with `1.2/sp2p3 -profile`, the target has no profile call: on plain 2.0/sp1p5 it matched; a size-equal
    miss on the wrong profile also ranks as a false "near"). Returns the corrected profile and a note."""
    if not p:
        return p, ''
    try:
        import auto_match as am
        asm = am.function_asm(name) or ''
    except Exception:
        return p, ''
    if not asm:
        return p, ''
    has = '__PROFILE_ENTRY' in '\n'.join(asm.splitlines()[:5])
    # -pid reserves r9 (sb): a target that saves r9/sb as an ordinary callee-saved register was not built with it
    # (HoM r57 list7 func_ov123_0208cfd0 RC4: profsweep picked `1.2/sp3 -pid` at 60 diffs, plain 1.2/sp3 = MATCH)
    if '-pid' in p.split() and re.search(r'^\s*(push|stmdb sp!,)\s*\{[^}]*\b(r9|sb)\b', asm, re.M):
        p = ' '.join(x for x in p.split() if x != '-pid')
    # compiler family: 2.0 pushes r3 as padding to keep 8-byte stack alignment (`push {r3, r4, ..., lr}`), 1.2 never
    # saves a caller-saved r3 (HoM r55 list26 CalcModelMatrix: every attempt was 1.2, MATCH on 2.0/sp1p5 -profile)
    pushes = [l for l in asm.splitlines()[1:8] if re.match(r'\s*(push|stmdb sp!,)\s*\{', l) and '{r0, lr}' not in l]
    if any(re.search(r'\{\s*r3\s*,', x) for x in pushes[:2]) and p.startswith('1.2/') and '-thumb' not in p.split():
        rest = ' '.join(x for x in p.split()[1:] if x not in ('-proc', 'arm7tdmi'))
        q, note = _profile_flag(f'2.0/sp1p5 {rest}'.strip(), has)
        return q, f' (1.2 -> 2.0: target pushes r3 for alignment){note}'
    return _profile_flag(p, has)


def _profile_flag(p, has):
    if '-profile' in p.split() and not has:
        return ' '.join(x for x in p.split() if x != '-profile'), ' (-profile dropped: target has no __PROFILE_ENTRY)'
    if '-profile' not in p.split() and has and '-thumb' not in p.split():
        v, _, rest = p.partition(' ')
        return f'{v} -profile {rest}'.strip(), ' (-profile added: target calls __PROFILE_ENTRY)'
    return p, ''


def seed(out, names, better=False):
    best = load(names); out = Path(out); out.mkdir(parents=True, exist_ok=True); n_ok = 0
    for n in names:
        if n not in best:
            continue
        r, d, p, f = best[n][0]
        cur = [out / (n + e) for e in ('.c', '.cpp') if (out / (n + e)).exists()]
        if cur and not is_raw_draft(cur[0].read_text(encoding='utf-8', errors='replace')):
            # --better: the dir file came from build/hunt (mk*.py picks the best of the index), a missdb entry ranked
            # above every build/hunt entry replaces it; the old file is kept as NAME.c.prev
            if not (better and f.startswith('missdb#')):
                continue
        for c in cur:
            c.replace(c.with_name(c.name + '.prev')) if better else c.unlink()
        src, suf = _code(f)
        p, note = fix_profile(n, p)
        # the header must name the profile the diffs were MEASURED with (results.json), not the one the file was
        # written with: fj often finds a better profile and leaves the old header (HoM r55 list3 func_ov123_020d1d80:
        # header 2.0/sp1p5 = 21 diffs, results profile `-O4,p -lang c99 -ipa file -inline on,noauto` = 5, then MATCH)
        if p:
            src = re.sub(r'^\s*/\*\s*compiler:.*?\*/[ \t]*\n', '', src, count=1)
            src = f'/* compiler: {p} */\n' + src
        (out / (n + suf)).write_text(src, encoding='utf-8', newline='\n')
        n_ok += 1
        print(f'{n}: {["match", "near", "size", "compile"][r]} {d} {p}  <- {f}{note}')
    print(f'{n_ok} seeded in {out}')


def _judge_job(j):
    import hunt
    f, n, src, p = j
    try:
        return hunt._judge((n, src, p))
    except Exception as e:
        return {'status': 'compile', 'why': repr(e)}


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(1)
    if a[0] == 'build':
        build()
    elif a[0] == 'profcheck':
        for f in sorted(Path(a[1]).glob('*.c*')):
            if f.suffix not in ('.c', '.cpp'):
                continue
            src = f.read_text(encoding='utf-8-sig', errors='replace')
            m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', src)
            if not m:
                continue
            p, note = fix_profile(f.stem, m.group(1))
            if note:
                f.write_text(f'/* compiler: {p} */\n' + src[m.end():], encoding='utf-8', newline='\n')
                print(f'{f.stem}: {m.group(1)} -> {p}{note}')
    elif a[0] == 'seed':
        better = '--better' in a
        a = [x for x in a if x != '--better']
        names = [m for x in a[2:] for m in (open(x[1:], encoding='utf-8').read().split() if x.startswith('@') else [x])]
        seed(a[1], names, better)
    elif a[0] == 'judgedir':
        # HoM 2026-12-08: agent dirs (r56/r57 aK) hold improved files (GetHookAooNo 48 -> 23) but no results.json, so
        # the index never saw them and the next list maker seeded older, worse files. Judge each NAME.c|.cpp on its
        # header profile, write DIR/results.json, then rebuild the index.
        from multiprocessing import Pool
        import hunt
        jobs = []
        for d in a[1:]:
            for f in sorted(list(Path(d).glob('*.c')) + list(Path(d).glob('*.cpp'))):
                if '.' in f.stem:
                    continue
                raw = f.read_text(encoding='utf-8-sig', errors='replace')
                m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
                jobs.append((str(f), f.stem, raw[m.end():] if m else raw, m.group(1) if m else None))
        with Pool(6, initializer=hunt._init, initargs=(True,)) as pool:
            res = pool.map(_judge_job, jobs, chunksize=2)
        per = {}
        for (f, n, _, p), r in zip(jobs, res):
            per.setdefault(str(Path(f).parent), {})[n] = {'status': r.get('status') or ('match' if r.get('match') else 'compile'),
                                                     'diffs': r.get('diffs'), 'profile': p, 'match': bool(r.get('match'))}
        for d, v in per.items():
            (Path(d) / 'results.json').write_text(json.dumps(v, indent=1), encoding='utf-8')
            print(d, ' '.join(f'{n}:{x["status"]}/{x["diffs"]}' for n, x in sorted(v.items())), flush=True)
        build()
        sys.stdout.flush(); os._exit(0)
    elif a[0] == 'unsent':
        # HoM 2026-12-08: func_ov123_02094ad0 judged MATCH in r49 (1.2/sp3 -flag no-opt_propagation) and was never
        # submitted; 19 other "match" rows were tour1 asm thunks. Seeds every non-asm match row of a still-unmatched
        # function into OUT, with its measured profile, ready for collect/submit-many.
        rep = json.load(open('build/eu/report.json'))
        un = sorted(f['name'] for u in rep['units'] for f in u.get('functions', [])
                    if f.get('fuzzy_match_percent', 0) < 100 and not f['name'].startswith('_dsd'))
        best = load(un)
        names = []
        for n in un:
            if best.get(n) and best[n][0][0] == 0:
                src, _ = _code(best[n][0][3])
                if re.search(r'^\s*asm\b', src, re.M):
                    continue
                names.append(n)
        print(len(names), 'unsent matches:', ' '.join(names))
        seed(a[1], names)
    else:
        best = load(a)
        for n in a:
            print(n)
            for r, d, p, f in best.get(n, []):
                print(f'  {["match", "near", "size", "compile"][r]:7} {d:5} {p or "":45} {f}')
