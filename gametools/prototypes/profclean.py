"""profclean.py VERSION [--lib VERSION] [--apply] - one default compiler for the game, compilers.txt only for the files that need another.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/profclean.py 1.2/sp4 --lib 1.2/sp2p3 --apply

A game matched for months with several guesses keeps a compilers.txt with one line per file (Cooking Mama: 950 lines, 12
profiles) and a wrong default, that every tool then tries first. Each source is compiled with VERSION, then with --lib: the
default when it is exact, else --lib, else the profile it has now. Then configure.py, ninja, match.py verify.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import versionsweep as vs  # noqa: E402

am = vs.am


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('version')
    ap.add_argument('--lib', default='')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('-j', type=int, default=8)
    a = ap.parse_args()
    toml = Path('game.toml')
    text = toml.read_text(encoding='utf-8')
    old = re.search(r'^mwcc_version = "([^"]+)"', text, re.M)[1]
    cfg = am.COMPILERS_TXT
    lines = cfg.read_text(encoding='utf-8').splitlines()
    now = {p[0]: p[1] for l in lines if l.strip() and not l.startswith('#') and len(p := l.split(None, 1)) == 2}
    syms = {}
    for m in re.finditer(r'^(\S+) kind:function\((\w+),size[=:](0x\w+)[^\n]*? addr:(0x\w+)', (am.CONFIG_DIR if hasattr(am, 'CONFIG_DIR') else cfg.parent / 'arm9').joinpath('symbols.txt').read_text(encoding='utf-8'), re.M):
        syms[m[1]] = (m[2], int(m[3], 16), int(m[4], 16))
    from collections import Counter
    out, items, paths = {}, [], []
    for f in sorted(Path('src').rglob('*.c*')):
        rel = f.as_posix()
        s = syms.get(f.stem)
        if s and s[0] == 'arm':
            items.append((f.stem, s[1], s[2], f.read_text(encoding='utf-8')))
            paths.append(rel)
        else:  # data, several functions, Thumb: as it is
            out[rel] = now.get(rel, old)
    profs = [(v, '') for v in (a.version, a.lib) if v]
    r = vs.sweep(items, profs, a.j)
    for i, rel in enumerate(paths):
        win = next((p[0] for p in profs if r[p][i][0] == 0), None)
        out[rel] = win or now.get(rel, old)
    keep = {k: v for k, v in out.items() if v != a.version}
    print(len(out), 'files;', Counter(out.values()).most_common())
    if a.apply:
        head = [l for l in lines if l.startswith('#') or not l.strip()]
        cfg.write_text('\n'.join([l for l in head if l.strip()] + [f'{k} {v}' for k, v in sorted(keep.items())]) + '\n', encoding='utf-8', newline='\n')
        toml.write_text(text.replace(f'mwcc_version = "{old}"', f'mwcc_version = "{a.version}"'), encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
