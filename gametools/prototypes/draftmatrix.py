"""draftmatrix.py DRAFTS.json OUTDIR [-j 14] [--max-dist 400] [--only NAME,NAME] : judges EVERY draft of a function
under every likely compiler profile, with and without padded global structs.

Why: the draft with the fewest diffs can sit on the wrong compiler and send everybody down a dead end.
UpDateParamVSByParent (Heroes of Mana, 2026-12-25) was stuck at 5 diffs under `1.2/sp3 -profile`; its plain bitfield
version had 32 diffs under the right compiler (2.0/sp1p5) and 0 once the two global structs were declared at their
real size. mwcc 2.0 treats a field as "may alias anything" when sizeof(struct) < 2 * (offset + size) (see aliaspad.py),
and one cause hides the other: only the pair (compiler, padding) moves.

DRAFTS.json = [[name, diffs, path, profile], ...] (several drafts per function are welcome, as autoperm.py takes it).
For each draft: profiles = its own + the ones usual in the module (compilers.txt), text = as is / the struct types of
the extern globals padded / every struct type padded / (near drafts) each struct type padded alone. Drafts better than the best known are written to OUTDIR/NAME.ext (exact) or
OUTDIR/tmp/NAME.ext, with `/* compiler: ... */`, and listed in OUTDIR/drafts.json (same format, for autoperm.py).
Run from the game folder. Technique id: draft-matrix."""
import argparse
import json
import re
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import workbench as wb  # noqa: E402

EXT = re.compile(r'^\s*extern\s+(?:const\s+|volatile\s+)*(\w+)\s+(\w+)\s*;', re.M)
MARK = re.compile(r'^/\* compiler: .*?\*/\n')


def paddable(text):
    """Struct typedefs whose size can change without moving anything: not an array element, not embedded in another
    struct, not a local, not in a sizeof, no pointer arithmetic hint (p++ / p + n is left to the judge)."""
    out = []
    for t in re.findall(r'^\}\s*(\w+)\s*;', text, re.M):
        used = re.sub(r'^\}\s*' + t + r'\s*;', '', text, flags=re.M)
        if re.search(r'\bsizeof\s*\(\s*' + t + r'\s*\)', used) or re.search(r'\b' + t + r'\s+\w+\s*\[', used):
            continue
        if re.search(r'^\s+(?:volatile\s+)?' + t + r'\s+\w+\s*[;,=:]', used, re.M):
            continue
        out.append(t)
    return out


def grow(text, types):
    for t in types:
        m = list(re.finditer(r'^\}\s*' + re.escape(t) + r'\s*;', text, re.M))
        text = text[:m[-1].start()] + '    u8 _aliaspad[0x4000];\n' + text[m[-1].start():]
    return text


def padded(text, how):
    """how: 'globals' (types of plain extern globals), 'all' (pointed-to structs too), or one type's name."""
    T = paddable(text)
    if how == 'globals':
        T = [t for t in T if t in {x for x, _ in EXT.findall(text)}]
    elif how != 'all':
        T = [t for t in T if t == how]
    return grow(text, T)


def job(x):
    name, path, prof, pad = x
    text = MARK.sub('', Path(path).read_text(encoding='utf-8', errors='replace'))
    if pad:
        p = padded(text, pad)
        if p == text:
            return x, None, None
        text = p
    try:
        wb.select_module(name)
        r = wb.judge(name, text, prof)
    except (Exception, SystemExit):  # noqa: BLE001 - a draft that breaks the judge is just not a candidate
        return x, None, None
    if r.get('match'):
        return x, 0, text
    d = r.get('diffs')
    if d is None:
        return x, None, None
    return x, d if r.get('size') == r.get('target_size') else 1000 + d + abs(r['size'] - r['target_size']), text


def module_profiles():
    """{module: usual profiles, most frequent first} read from the matched files."""
    out = {}
    for line in Path(wb.am.COMPILERS_TXT).read_text(encoding='utf-8').splitlines():
        f, _, p = line.partition(' ')
        m = re.search(r'func_(ov\d+)_', f)
        out.setdefault(m.group(1) if m else '', Counter())[p.strip()] += 1
    return {k: [p for p, _ in c.most_common(6)] for k, c in out.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('drafts')
    ap.add_argument('out')
    ap.add_argument('-j', type=int, default=14)
    ap.add_argument('--max-dist', type=int, default=400)
    ap.add_argument('--only', default='')
    ap.add_argument('--single', type=int, default=60, help='pad each struct type alone too, up to N diffs')
    a = ap.parse_args()
    D = [d for d in json.loads(Path(a.drafts).read_text(encoding='utf-8')) if d[1] <= a.max_dist]
    if a.only:
        D = [d for d in D if d[0] in a.only.split(',')]
    usual = module_profiles()
    best, jobs = {}, []
    for name, diffs, path, prof in D:
        best[name] = min(best.get(name, 10 ** 9), diffs)
        m = re.search(r'func_(ov\d+)_', name)
        hooked = '-profile' in prof
        one = paddable(Path(path).read_text(encoding='utf-8', errors='replace'))
        P = [prof] + usual.get(m.group(1) if m else '', []) + ['2.0/sp1p5', '1.2/sp3', '1.2/sp2p3']
        P = [re.sub(r' -profile\b', '', p) + (' -profile' if hooked else '') for p in P if '-thumb' not in p]
        for p in dict.fromkeys(P):
            jobs += [(name, path, p, h) for h in ['', 'globals', 'all'] + (one if diffs <= a.single and p == prof else [])]
    jobs = list(dict.fromkeys(jobs))
    O = Path(a.out)
    (O / 'tmp').mkdir(parents=True, exist_ok=True)
    top = {}
    with Pool(a.j) as pool:
        for x, d, text in pool.imap_unordered(job, jobs, 4):
            if d is not None and (d < top.get(x[0], (10 ** 9,))[0]):
                top[x[0]] = (d, x, text)
    print(len(jobs), 'judged,', len(best), 'functions')
    res = []
    for n, (d, x, text) in sorted(top.items(), key=lambda t: t[1][0]):
        f = O / ('' if d == 0 else 'tmp') / (n + Path(x[1]).suffix)
        f.write_text(f'/* compiler: {x[2]} */\n{text}', encoding='utf-8', newline='\n')
        res.append([n, d, f.as_posix(), x[2]])
        if d < best[n]:
            print(n, best[n], '->', d, x[2], 'padded: ' + x[3] if x[3] else '', Path(x[1]).name, flush=True)
    (O / 'drafts.json').write_text(json.dumps(res), encoding='utf-8')


if __name__ == '__main__':
    main()
