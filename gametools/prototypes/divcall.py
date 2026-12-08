"""divcall.py NAME FILE.c|.cpp | --dir DIR... : write explicit calls to the division helpers as the `/` operator.

  func_0202d478(a, b) / _s32_div_f(a, b)   ->  ((s32) (a) / (s32) (b))
  func_0202d684(a, b) / _u32_div_f(a, b)   ->  ((u32) (a) / (u32) (b))

mwcc emits `bl _s32_div_f` for a signed `/` it cannot strength-reduce. Written as a call to an unknown function, the
compiler must assume the call writes memory: every global/struct field is loaded again after it, and the source needs
pointer locals that the original never had. Written as `/`, the loads are reused across the helper call and those
locals go away. Judged against the original, kept when better (old -> .prediv).

Origin: Heroes of Mana r56 list22 (2026-12-08), MoveChangeLookPos 33 -> MATCH once its func_0202d478 calls became `/`
and the `g` / `n` locals were dropped; 130 HoM agent files still called the helpers. Technique id: div-helper-operator."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

HELPERS = {'func_0202d478': 's32', '_s32_div_f': 's32', 'func_0202d684': 'u32', '_u32_div_f': 'u32'}
CALL = re.compile(r'\b(' + '|'.join(HELPERS) + r')\s*\(')


def _args(src, i):
    """Split the argument list starting right after '(' at src[i-1]; returns (args, index after ')')."""
    depth, start, out = 0, i, []
    while i < len(src):
        c = src[i]
        if c in '([{':
            depth += 1
        elif c in ')]}':
            if depth == 0:
                out.append(src[start:i].strip())
                return out, i + 1
            depth -= 1
        elif c == ',' and depth == 0:
            out.append(src[start:i].strip()); start = i + 1
        i += 1
    return None, i


def convert(src, cast=True):
    out, pos, n = [], 0, 0
    for m in CALL.finditer(src):
        if m.start() < pos:
            continue
        # skip declarations: `s32 func_0202d478(s32, s32);` (a type name right before the call name)
        line0 = src.rfind('\n', 0, m.start()) + 1
        if re.match(r'\s*(extern\s+)?[A-Za-z_][\w\s\*]*$', src[line0:m.start()]) and src[line0:m.start()].strip():
            continue
        a, end = _args(src, m.end())
        if not a or len(a) != 2:
            continue
        t = HELPERS[m.group(1)]
        # nested helper calls inside the arguments
        a = [convert(x, cast) or x for x in a]
        e = f'(({t}) ({a[0]}) / ({t}) ({a[1]}))' if cast else f'(({a[0]}) / ({a[1]}))'
        out.append(src[pos:m.start()]); out.append(e); pos = end; n += 1
    if not n:
        return None
    out.append(src[pos:])
    return ''.join(out)


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    best = None
    for cast in (True, False):
        s = convert(ctx['src'], cast)
        if s is None: return {'result': 'skip', 'note': 'no division helper call'}
        sc = score(ctx['judge'](s))
        if best is None or sc < best[0]: best = (sc, s)
    sc, s = best
    if sc == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': s, 'note': 'div-helper-operator'}
    if sc < score(ctx['base']): return {'result': 'better', 'diffs': sc - 1, 'profile': ctx['profile'], 'src': s, 'note': 'div-helper-operator'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'div-helper-operator {sc}'}


def one(name, f):
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    if convert(src) is None:
        return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    best = (a, None)
    for cast in (True, False):
        s = convert(src, cast)
        b = score(hunt._judge((name, s, prof)))
        if b < best[0]: best = (b, s)
    if best[1] is not None:
        Path(f).replace(f + '.prediv')
        open(f, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + best[1])
        return f'{name}: {"MATCH" if best[0] == 0 else "BETTER"} {a} -> {best[0]}'
    return f'{name}: {a} kept old'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    hunt._init()
    if a[0] == '--dir':
        for d in a[1:]:
            for f in sorted(list(Path(d).glob('*.c')) + list(Path(d).glob('*.cpp'))):
                if CALL.search(f.read_text(encoding='utf-8-sig', errors='replace')):
                    print(one(f.stem, str(f)), flush=True)
    else:
        print(one(a[0], a[1]))
    import os; sys.stdout.flush(); os._exit(0)
