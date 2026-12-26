"""ownstatic.py - the variable belongs to the function: extern -> function-local static / static / defined global, on near misses.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/ownstatic.py DRAFTS.json OUTDIR [--max-dist 30] [-j 6]

DRAFTS.json: [[name, distance, file, profile], ...]. mwcc schedules and addresses a variable it can see entirely (a static
nobody takes the address of) in another way than an `extern`: a store to it moves across volatile reads, and two variables
of the file's own .data/.bss share one pool word. A near miss with only a scheduling tie around a global is often that.
Every global of the draft is tried alone, then all together, in the 3 forms. An exact source goes to OUTDIR/NAME.ext: the
file must then own the variable's range in delinks.txt (and its initial value, when it is in .data).
Found on Heroes of Mana, CTRDGi_InitModuleInfo and MB_Init (2026-12-25).
"""
import argparse, json, re, sys
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
EXT = re.compile(r'^extern (?!"C")((?:const |volatile |struct |unsigned )*[A-Za-z_]\w*[ *]+)(\w+)((?:\[\w*\])*);[^\n]*$', re.M)


def forms(src, name):
    g = [m for m in EXT.finditer(src)]
    head = re.search(r'^[^\n;{}#]*\b%s\([^;{}]*\)\s*\{\n' % name, src, re.M)
    if not head or not g:
        return
    sets = [[m] for m in g] + ([g] if 1 < len(g) < 12 else [])
    for s in sets:
        for k in ('local', 'static', 'global'):
            q = src
            loc = ''
            for m in s:
                dim = m[3].replace('[]', '[16]')
                decl = f'{m[1]}{m[2]}{dim};'
                if k == 'local':
                    q = q.replace(m[0], '', 1)
                    loc += '    static ' + decl.replace('volatile ', 'volatile ') + '\n'
                else:
                    q = q.replace(m[0], ('static ' if k == 'static' else '') + decl, 1)
            if loc:
                h = re.search(r'^[^\n;{}#]*\b%s\([^;{}]*\)\s*\{\n' % name, q, re.M)
                q = q[:h.end()] + loc + q[h.end():]
            yield k + ' ' + ','.join(m[2] for m in s), q


def work(a):
    name, L, out = a
    import workbench as wb
    try:
        wb.select_module(name)
        res = []
        for _, d, f, p in L:
            src = Path(f).read_text(encoding='utf-8', errors='replace')
            d0 = wb.judge(name, src, p).get('diffs')
            if d0 is None:
                continue
            for k, q in forms(src, name):
                r = wb.judge(name, q, p).get('diffs')
                if r is not None:
                    res.append((r, d0, k, p, q, Path(f).suffix))
                if r == 0:
                    break
    except BaseException as e:  # noqa: BLE001
        return name, None, repr(e)[:100]
    if not res:
        return name, None, 'nothing to try'
    b = min(res, key=lambda r: r[0])
    if b[0] < min(r[1] for r in res):
        O = Path(out) / ('' if b[0] == 0 else 'tmp')
        O.mkdir(parents=True, exist_ok=True)
        (O / (name + b[5])).write_text(re.sub(r'^/\* compiler: .*?\*/', f'/* compiler: {b[3]} */', b[4]), encoding='utf-8', newline='\n')
    return name, (min(r[1] for r in res), b[0], b[2]), ''


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('drafts'); ap.add_argument('out'); ap.add_argument('--max-dist', type=int, default=30); ap.add_argument('-j', type=int, default=6)
    a = ap.parse_args()
    import hunt
    done = hunt.matched_names(); F = {}
    for x in sorted(json.load(open(a.drafts)), key=lambda x: x[1]):
        if x[0] not in done and x[1] <= a.max_dist and Path(x[2]).exists() and len(F.setdefault(x[0], [])) < 2:
            F[x[0]].append((x + ['2.0/sp1p5'])[:4])
    print(len(F), 'functions', flush=True)
    with Pool(a.j) as P:
        for n, r, e in P.imap_unordered(work, [(n, L, a.out) for n, L in F.items()]):
            if r and r[1] < r[0] or e and 'nothing' not in e:
                print(n, e or f'{r[0]} -> {r[1]} {r[2]}' + (' EXACT' if r[1] == 0 else ''), flush=True)
