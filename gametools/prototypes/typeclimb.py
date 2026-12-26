"""`int` against `s32` (long): greedy climb over the integer type of every declaration of a draft.

    python ../../../../studio/gametools/prototypes/typeclimb.py NAME FILE.c "PROFILE" [--secs 60] [--out DIR]
    python ../../../../studio/gametools/prototypes/typeclimb.py --all DRAFTS.json OUTDIR [-j 6] [--max-dist 60] [--per 2] [--secs 50]

m2c.h has `typedef long s32`. mwcc keeps `int` and `long` expressions apart in its common subexpressions, so the same C with another
of the two types gets other registers. Starts: as is, every s32 -> int, the same without (u32)/(s32) casts; then one `s32`/`int`/
`u32` word at a time. Origin: HoM MessageRectChange (8 differences -> 0), 2026-12-25."""
import argparse, difflib, json, random, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
WORD = re.compile(r'\b(s32|int|u32)\b')


def climb(name: str, file: str, prof: str, secs: float, out: str) -> None:
    import workbench as w
    w.select_module(name)
    src = Path(file).read_text(encoding='utf-8')
    seen = {}

    def score(s: str) -> int:
        if s not in seen:
            r = w.judge(name, s, prof)
            d = r.get('diffs')
            seen[s] = 0 if r.get('match') else 9999 if d is None else max(d, 1) + abs((r.get('size') or 0) - (r.get('target_size') or 0)) * 2
        return seen[s]

    i = [m.end() for m in re.finditer(r'^\s*typedef[^;{]*;', src, re.M)]  # leave the plain typedefs alone
    head, body = (src[:i[-1]], src[i[-1]:]) if i and '{' not in src[:i[-1]] else ('', src)
    base = score(src)
    allint = re.sub(r'\bs32\b', 'int', body)
    starts = [body, allint, re.sub(r'\((?:u32|s32|int)\)\s*(?=[\w(])', '', allint), re.sub(r'\((?:u32|s32|int)\)\s*(?=[\w(])', '', body)]
    order = sorted(starts, key=lambda b: score(head + b))
    best, bb, end, rnd = score(head + order[0]), order[0], time.time() + secs, random.Random(name)
    for cur in order[:2]:
        cs = score(head + cur); better = True
        while better and best and time.time() < end:
            better = False
            pos = [(m.start(), m.end(), m[1]) for m in WORD.finditer(cur)]
            rnd.shuffle(pos)
            for a, b, t in pos:
                for n in ('int', 's32') if t == 'u32' else ('int' if t == 's32' else 's32', 'u32'):
                    v = cur[:a] + n + cur[b:]
                    x = score(head + v)
                    if x < cs:
                        cur, cs, better = v, x, True
                        break
                if better or time.time() > end:
                    break
            if cs < best:
                best, bb = cs, cur
    print(f'{name} {base} -> {best} ({len(seen)} tries) {Path(file).name}' + ('  EXACT' if best == 0 else ''), flush=True)
    if out and best < base:
        (Path(out) / f'{name}__{best}{Path(file).suffix}').write_text(f'/* compiler: {prof} */\n' + re.sub(r'^/\* compiler:.*?\*/\n', '', head + bb), encoding='utf-8')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('a', nargs='+'); ap.add_argument('--all', action='store_true'); ap.add_argument('--secs', type=float, default=60)
    ap.add_argument('-j', type=int, default=6); ap.add_argument('--max-dist', type=int, default=60); ap.add_argument('--per', type=int, default=2); ap.add_argument('--out', default='')
    a = ap.parse_args()
    if a.all:
        Path(a.a[1]).mkdir(parents=True, exist_ok=True); J = []; k = {}
        for n, x, f, p in sorted(json.loads(Path(a.a[0]).read_text()), key=lambda t: t[1]):
            if 0 < x <= a.max_dist and Path(f).is_file() and k.get(n, 0) < a.per:
                k[n] = k.get(n, 0) + 1; J.append((n, f, p))
        run = lambda t: print(subprocess.run([sys.executable, __file__, *t, '--secs', str(a.secs), '--out', a.a[1]], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip(), flush=True)
        with ThreadPoolExecutor(a.j) as ex:
            list(ex.map(run, J))
    else:
        climb(*a.a[:3], a.secs, a.out)
