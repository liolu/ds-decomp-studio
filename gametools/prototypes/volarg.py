"""volarg.py NAME FILE.c [--profile P] | --dir DIR... : read call arguments through volatile to keep their load order.

Under mwcc 1.2 the scheduler hoists one argument load (often the one from the pointer a call just returned in r0)
above the others. Reading every argument of the call through a volatile pointer keeps the loads in source order:
HoM r56 list3 func_ov123_020a2118 MATCH with
  func_ov123_020a20b0(L.buf, ((volatile G *)a)->f200, ((volatile G *)b)->a16, ((volatile G *)c)->a15);
For each call with field-read arguments (`p->f` with `T *p` declared in FILE, `M2C_FIELD(b, T *, o)`) it judges:
all of them volatile, then each one alone. The best variant is kept when better (old -> .prevolarg).
Technique id: volatile-arg-order."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

CALL = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
KW = {"if", "while", "for", "switch", "return", "sizeof", "M2C_FIELD"}


def _args(s, i):
    """split the argument list that starts after s[i] == '(' -> (list of (start, end), end index of ')')"""
    depth, a0, out, k = 0, i + 1, [], i + 1
    while k < len(s):
        c = s[k]
        if c in "([": depth += 1
        elif c in ")]":
            if depth == 0:
                out.append((a0, k)); return out, k
            depth -= 1
        elif c == "," and depth == 0:
            out.append((a0, k)); a0 = k + 1
        k += 1
    return None, None


def ptr_types(src):
    """local / param pointer declarations: name -> pointee type text"""
    t = {}
    for m in re.finditer(r"(?<![\w>.])((?:const\s+)?(?:struct\s+)?[A-Za-z_]\w*)\s*\*\s*([A-Za-z_]\w*)\s*(?=[;,)=\[])", src):
        if m.group(1) not in ("return", "else"):
            t.setdefault(m.group(2), m.group(1))
    return t


def vol(arg, types):
    """volatile form of one argument, or None"""
    a = arg.strip()
    m = re.fullmatch(r"M2C_FIELD\((.+),\s*((?:const\s+)?[A-Za-z_]\w*\s*\*),\s*([^,]+)\)", a)
    if m and "volatile" not in m.group(2):
        return arg.replace(a, f"M2C_FIELD({m.group(1)}, volatile {m.group(2)}, {m.group(3)})")
    m = re.fullmatch(r"([A-Za-z_]\w*)->(\w+(?:\[[^\]]+\])?(?:\.\w+)*)", a)
    if m and m.group(1) in types:
        return arg.replace(a, f"((volatile {types[m.group(1)]} *){m.group(1)})->{m.group(2)}")
    return None


def variants(src):
    types = ptr_types(src)
    out = []
    for m in CALL.finditer(src):
        if m.group(1) in KW:
            continue
        spans, end = _args(src, m.end() - 1)
        if not spans:
            continue
        vs = [(a, b, vol(src[a:b], types)) for a, b in spans]
        vs = [x for x in vs if x[2]]
        if not vs:
            continue
        subsets = [vs] + ([[x] for x in vs] if len(vs) > 1 else [])
        for sub in subsets:
            s = src
            for a, b, v in sorted(sub, reverse=True):
                s = s[:a] + v + s[b:]
            out.append(s)
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'])
    if not vs: return {'result': 'skip', 'note': 'no call with field-read arguments'}
    best, bsrc = score(ctx['base']), None
    for v in vs[:60]:
        s = score(ctx['judge'](v))
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': 'volatile-arg-order'}
        if s < best: best, bsrc = s, v
    if bsrc: return {'result': 'better', 'diffs': best - 1, 'profile': ctx['profile'], 'src': bsrc, 'note': 'volatile-arg-order'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'volatile-arg-order {len(vs)}'}


def one(name, f, prof=None, limit=60):
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    hp, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    prof = prof or hp
    vs = variants(src)
    if not vs:
        return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    best, bsrc = a, None
    for v in vs[:limit]:
        s = score(hunt._judge((name, v, prof)))
        if s < best:
            best, bsrc = s, v
        if s == 0:
            break
    if bsrc:
        Path(f).replace(f + '.prevolarg')
        open(f, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + bsrc)
        return f'{name}: BETTER {a} -> {best}' + (' MATCH' if best == 0 else '')
    return f'{name}: {a}, {min(len(vs), limit)} variants, none better'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    hunt._init()
    if a[0] == '--dir':
        for d in a[1:]:
            for f in sorted(Path(d).glob('*.c')):
                print(one(f.stem, str(f)), flush=True)
    else:
        prof = a[a.index('--profile') + 1] if '--profile' in a else None
        print(one(a[0], a[1], prof))
    import os; sys.stdout.flush(); os._exit(0)
