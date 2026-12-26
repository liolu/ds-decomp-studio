"""Return type of the callees: flip each `void f(...)` declaration of a draft to `s32` (and back), judge every variant.

    python ../../../../studio/gametools/prototypes/rettype.py NAME FILE.c "PROFILE" [--pairs]
    python ../../../../studio/gametools/prototypes/rettype.py --all DRAFTS.json OUTDIR [-j 4] [--max-dist 40]

A non-void call adds a raw pcode, so it moves mwcc's 100-pcode block cut and with it the schedule of a long function. Exact variants
whose flip agrees with the definition in src/ are the ones to keep. Origin: HoM func_ov026_020d0b9c (GetXZOfUnit), 2026-12-25."""
import argparse, itertools, json, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
DECL = re.compile(r'^(\s*(?:extern\s+(?:"C"\s+)?)?)(void|s32|int|M2C_UNK)(\s+)(\w+)(\s*\([^;{]*\)\s*;)', re.M)


def flip(src: str, names: tuple) -> str:
    return DECL.sub(lambda m: m[1] + ('s32' if m[2] == 'void' else 'void') + m[3] + m[4] + m[5] if m[4] in names else m[0], src)


def real(name: str) -> str:
    for e in ('.c', '.cpp'):
        p = Path('src/auto') / (name + e)
        if p.is_file():
            m = re.search(r'^([\w *]+?)\s*\b' + re.escape(name) + r'\s*\([^;]*?\)\s*\{', p.read_text(encoding='utf-8', errors='replace'), re.M)
            return m[1] if m else '?'
    return '?'


def one(name: str, file: str, prof: str, pairs: bool) -> None:
    import workbench as w
    w.select_module(name)
    src = Path(file).read_text(encoding='utf-8')
    score = lambda s: (lambda r: r['diffs'] if r.get('diffs') is not None and r.get('size') == r.get('target_size') else 9999)(w.judge(name, s, prof))
    base = score(src)
    calls = [m[4] for m in DECL.finditer(src) if m[4] != name and (m[2] == 'void' or not re.search(r'[=(,?&|+<>!-]\s*' + m[4] + r'\(|return\s+' + m[4], src[m.end():]))]
    sets = [(c,) for c in calls] + (list(itertools.combinations(calls, 2))[:400] if pairs else [])
    res = sorted((score(flip(src, s)), s) for s in sets)
    best = res[0] if res else (base, ())
    print(name, base, '->', best[0], *(f'{"+".join(s)}[{",".join(real(x) for x in s)}]' for d, s in res[:6] if d < base or d == 0), flush=True)
    if OUT and best[0] < base:
        (Path(OUT) / f'{name}__{best[0]}{Path(file).suffix}').write_text(f'/* compiler: {prof} */\n' + flip(src, best[1]), encoding='utf-8')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('a', nargs='+'); ap.add_argument('--all', action='store_true'); ap.add_argument('--pairs', action='store_true')
    ap.add_argument('-j', type=int, default=4); ap.add_argument('--max-dist', type=int, default=40); ap.add_argument('--out', default='')
    a = ap.parse_args(); OUT = a.out
    if a.all:
        Path(a.a[1]).mkdir(parents=True, exist_ok=True); D = {}
        for n, x, f, p in sorted(json.loads(Path(a.a[0]).read_text()), key=lambda t: t[1]):
            if 0 < x <= a.max_dist and Path(f).is_file():
                D.setdefault(n, (f, p))
        run = lambda t: print(subprocess.run([sys.executable, __file__, t[0], *t[1], '--out', a.a[1]] + ['--pairs'] * a.pairs, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip(), flush=True)
        with ThreadPoolExecutor(a.j) as ex:
            list(ex.map(run, D.items()))
    else:
        one(*a.a[:3], a.pairs)
