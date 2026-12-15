"""thunkchain.py GAME_DIR... : submit the thunks judged by `thunkgen.py all --unmatched --out build/hunt/thunks` in
each game, one game after the other (one build at a time), and record each step in build/hunt/thunkchain.json.

Per game: skip it if config/ or src/ has changes nobody committed (someone else's work); canary = submit ONE thunk
(build/hunt/thunkc) so that a broken config (Rayman RR2: a dsd function size overlapping the next symbol ->
`_dsd_gap sum of all symbol sizes exceed section size`) costs 1 build, not a bisection of hundreds; then the rest
(build/hunt/thunkb); `workbench.py commit`; `match.py progress --rebuild` + progress/report.json.gz; commit; push;
ByteMatch upload. Run from anywhere: GAME_DIR is relative to All-nds-decomp-games/games (H/heroes-of-mana-usa).
Why (2026-12-14): the C++ MI thunk lever (tools/thunkobj.py) matched ~1800 thunks in 17 games.
"""
import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # decomp ds
GAMES = ROOT / 'All-nds-decomp-games' / 'games'
WB = ROOT / 'studio' / 'gametools' / 'workbench.py'
TRAILER = '\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>'


def run(cmd, cwd, log):
    with open(log, 'a', encoding='utf-8') as f:
        f.write(f'\n$ {" ".join(map(str, cmd))}\n'); f.flush()
        return subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT).returncode


def git(cwd, *a):
    return subprocess.run(['git', *a], cwd=cwd, capture_output=True, text=True).stdout


def batch(g, src: dict, names, out):
    d = g / 'build' / 'hunt' / out
    shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
    res = {}
    for n in names:
        shutil.copy(g / 'build' / 'hunt' / 'thunks' / f'{n}.cpp', d)
        v = dict(src[n]); v.pop('submit', None); res[n] = v
    (d / 'results.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    return d


def last(log):
    t = Path(log).read_text(encoding='utf-8', errors='replace').strip().splitlines()
    for l in reversed(t):
        if l.startswith('{'):
            try:
                return json.loads(l)
            except ValueError:
                pass
    return {}


def game(rel):
    g = GAMES / rel
    log = g / 'build' / 'hunt' / 'thunkchain.log'
    st = {'game': rel}
    dirty = git(g, 'status', '--porcelain', '--', 'config', 'src').strip()
    if dirty:
        st['skip'] = 'uncommitted config/src changes'; return st
    rj = g / 'build' / 'hunt' / 'thunks' / 'results.json'
    if not rj.exists():
        st['skip'] = 'no thunks'; return st
    src = json.loads(rj.read_text(encoding='utf-8'))
    names = sorted(n for n in src if (g / 'build' / 'hunt' / 'thunks' / f'{n}.cpp').exists())
    if not names:
        st['skip'] = 'no thunks'; return st
    d = batch(g, src, names[:1], 'thunkc')
    run([sys.executable, WB, 'submit-many', d], g, log)
    r = last(log)
    if not r.get('submitted'):
        st['skip'] = f'canary refused {names[0]}'; return st
    if len(names) > 1:
        d = batch(g, src, names[1:], 'thunkb')
        run([sys.executable, WB, 'submit-many', d], g, log)
        st['batch'] = last(log)
    run([sys.executable, WB, 'commit'], g, log)
    st['commit'] = last(log).get('committed', [])
    if not st['commit']:
        return st
    run([sys.executable, '../../../tools/match.py', 'progress', '--rebuild'], g, log)
    ver = next((p.parent.name for p in g.glob('build/*/report.json')), None)
    if ver:
        (g / 'progress').mkdir(exist_ok=True)
        (g / 'progress' / 'report.json.gz').write_bytes(
            gzip.compress((g / 'build' / ver / 'report.json').read_bytes(), 9, mtime=0))
        subprocess.run(['git', 'add', 'README.md', 'progress/report.json.gz'], cwd=g)
        subprocess.run(['git', 'commit', '-q', '-m', f'{g.name}: progress report ({len(st["commit"])} C++ MI thunks via '
                        f'thunkobj){TRAILER}', '--', 'README.md', 'progress/report.json.gz'], cwd=g)
    run(['git', 'push', '-q'], g, log)
    st['head'] = git(g, 'log', '--oneline', '-1').strip()
    p = subprocess.run([sys.executable, '-c', f"from dsstudio import games, bytematch; print(bytematch.upload(games.get('{g.name}')))"],
                       cwd=ROOT / 'studio', capture_output=True, text=True)
    st['bytematch'] = (p.stdout + p.stderr).strip()[-200:]
    return st


if __name__ == '__main__':
    out = GAMES.parent / 'build' / 'thunkchain.json'
    out.parent.mkdir(exist_ok=True)
    done = json.loads(out.read_text(encoding='utf-8')) if out.exists() else []
    for rel in sys.argv[1:]:
        try:
            st = game(rel)
        except Exception as e:  # noqa: BLE001  one game must not stop the chain
            st = {'game': rel, 'error': repr(e)}
        done.append(st)
        out.write_text(json.dumps(done, indent=1), encoding='utf-8')
        print(json.dumps(st)[:400], flush=True)
