"""constlocal.py NAME FILE.c|.cpp [--n 60] : give a literal its own local, assigned earlier than its use, judged with
`-flag no-opt_propagation`.

  s->f = 0xFF;    ->    u32 cK;  ...  cK = 0xFF;  (some statements earlier, same block)  ...  s->f = cK;

Candidates: each integer literal VALUE of the function body that the target builds with `mov`/`mvn rX, #K` gets one
local shared by all its uses, assigned at each top-level statement boundary before its first use (and right before
it), so it runs on every path that reaches a use. Without -flag no-opt_propagation the constant is propagated back to its use and
nothing changes, so the flag is added to the file's profile. Best kept when it beats the file (old -> .preconst).

Origin: HoM r58 list1 func_ov004_020cbc84 (2026-12-08): the target makes `mov r1,#255` well before the store; the best
earlier file read an uninitialised `ff` there; `u32 ff; ... ff = 0xFF;` right after the 0x38 store on
`2.0/sp1p5 -flag no-opt_propagation` = MATCH. Technique id: const-local-noprop."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

LIT = re.compile(r'(?<![\w.])(0x[0-9A-Fa-f]+|\d+)[uUlL]*(?![\w.])')


def target_consts(name):
    import workbench as wb
    import auto_match as am
    try:
        wb.select_module(name)
    except (Exception, SystemExit):
        pass
    asm = am.function_asm(name) or ''
    out = set()
    for m in re.finditer(r'\b(movs?|mvns?)\s+r\d+,\s*#(-?(?:0x[0-9a-f]+|\d+))', asm):
        v = int(m.group(2), 0)
        out.add(v & 0xffffffff)
        out.add((~v) & 0xffffffff if m.group(1).startswith('mvn') else v & 0xffffffff)
    return out


def variants(src, name, consts, n=60):
    """one local per literal VALUE (all its uses share it, as in the origin: `ff` stored twice), assigned at each
    top-level statement boundary before its first use (nearest first)"""
    sp = hunt.body_span(src, name)
    if not sp:
        return []
    hs, bs, be, _ = sp
    body = src[bs:be - 1]
    lines = body.split('\n')
    DECL = re.compile(r'^\s*(?:const\s+|unsigned\s+|signed\s+|struct\s+|volatile\s+)*[A-Za-z_]\w*[\s\*]+\w+(\[\w*\])?\s*(=[^;]*)?;\s*$')
    base = None
    for l in lines:  # the indentation of the body's top-level statements
        if l.strip():
            base = re.match(r'[ \t]*', l).group(0); break
    if base is None:
        return []
    uses = {}  # value -> [(line, start, end, text)]
    for i, l in enumerate(lines):
        if DECL.match(l) or re.match(r'\s*(case|default)\b', l):
            continue
        for m in LIT.finditer(l):
            v = int(m.group(1), 0)
            if v >= 2 and v & 0xffffffff in consts:
                uses.setdefault(v, []).append((i, m.start(), m.end(), m.group(1)))
    out = []
    for k, (v, us) in enumerate(sorted(uses.items(), key=lambda kv: kv[1][0][0])):
        var = f'cl{k}'
        first = us[0][0]
        rep = lines[:]
        for i, a, b, t in sorted(us, key=lambda x: (x[0], -x[1])):  # right to left inside a line
            rep[i] = rep[i][:a] + var + rep[i][b:]
        lit = us[0][3]
        # top-level boundaries before the first use: after a top-level line ending with ';' or '}' (not a decl)
        pos = [j for j in range(first) if re.match(r'[ \t]*', lines[j]).group(0) == base and
               lines[j].strip().endswith((';', '}')) and not DECL.match(lines[j])]
        # the line just before the first use when it is in the same block as the use
        cands = sorted(set(pos + [first - 1]), reverse=True)
        for j in cands:
            ind = re.match(r'[ \t]*', lines[j + 1] if j + 1 < len(lines) else '').group(0) or base
            if j + 1 == first:
                ind = re.match(r'[ \t]*', lines[first]).group(0)
            elif ind != base:
                ind = base
            new = rep[:j + 1] + [f'{ind}{var} = {lit};'] + rep[j + 1:]
            # declaration first in the body
            nb = '\n'.join(new)
            nb = re.sub(r'^(\s*\n)?', lambda mm: (mm.group(0) or '') + f'{base}u32 {var};\n', nb, count=1)
            out.append(src[:bs] + nb + src[be - 1:])
            if len(out) >= n:
                return out
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def noprop(p):
    p = p or '2.0/sp1p5'
    return p if 'no-opt_propagation' in p else f'{p} -flag no-opt_propagation'


def one(name, f, n=60):
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    vs = variants(src, name, target_consts(name), n)
    if not vs:
        return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    q = noprop(prof)
    best = (min(a, score(hunt._judge((name, src, q)))), None)
    for v in vs:
        s = score(hunt._judge((name, v, q)))
        if s < best[0]: best = (s, v)
        if s == 0: break
    if best[1] is not None:
        Path(f).replace(f + '.preconst')
        open(f, 'w', encoding='utf-8', newline='\n').write(f'/* compiler: {q} */\n' + best[1])
        return f'{name}: {"MATCH" if best[0] == 0 else "BETTER"} {a} -> {best[0]} ({len(vs)} variants)'
    return f'{name}: {a} kept old ({len(vs)} variants)'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    hunt._init()
    n = int(a[a.index('--n') + 1]) if '--n' in a else 60
    if a[0] == '--dir':
        for d in [x for x in a[1:] if not x.startswith('--') and not x.isdigit()]:
            for f in sorted(list(Path(d).glob('*.c')) + list(Path(d).glob('*.cpp'))):
                if '.' in f.stem: continue
                print(one(f.stem, str(f), n), flush=True)
    else:
        print(one(a[0], a[1], n))
    import os; sys.stdout.flush(); os._exit(0)
