"""paramtype.py NAME FILE.c [-p PROFILE] : every other integer type for each integer parameter, judged.

A parameter's declared width decides how mwcc tests and moves it: HoM r56 list16 PutStringByObj had one diff left,
`cmp r2, #0` where the target has `movs r2, r2`, and typing parameter a2 `u16` (the width of the field its value
comes from) matched. Tries u8 s8 u16 s16 u32 s32 on each parameter of type s8/u8/s16/u16/s32/u32/int/long/BOOL,
one parameter at a time (a prototype of NAME elsewhere in FILE is changed the same way). The best variant goes to
FILE.pt.c when it beats FILE.c. Technique id: narrow-param."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

INT = ('s8', 'u8', 's16', 'u16', 's32', 'u32', 'int', 'long', 'BOOL', 'unsigned int', 'unsigned long', 'short',
       'unsigned short', 'char', 'unsigned char', 'signed char')
TRY = ('u8', 's8', 'u16', 's16', 'u32', 's32')


def variants(src, name):
    out = []
    # every declaration / definition head of NAME: `T NAME(params)`
    heads = list(re.finditer(rf'\b{re.escape(name)}\s*\(([^()]*)\)\s*(?=[{{;])', src))
    if not heads: return out
    params = [p.strip() for p in heads[-1].group(1).split(',')]
    for i, p in enumerate(params):
        m = re.match(r'^((?:const\s+)?(?:unsigned\s+|signed\s+)?\w+)\s+(\w+)$', p)
        if not m or m.group(1).replace('const ', '') not in INT:
            continue
        for t in TRY:
            if t == m.group(1): continue
            s = src
            for h in reversed(heads):
                ps = [q.strip() for q in h.group(1).split(',')]
                if i >= len(ps): continue
                pm = re.match(r'^((?:const\s+)?(?:unsigned\s+|signed\s+)?\w+)(\s+\w+)?$', ps[i])
                if not pm: continue
                ps[i] = t + (pm.group(2) or '')
                s = s[:h.start(1)] + ', '.join(ps) + s[h.end(1):]
            out.append((f'{m.group(2)}:{t}', s))
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'])
    if not vs: return {'result': 'skip', 'note': 'no integer parameter'}
    best, bsrc, bt = score(ctx['base']), None, ''
    for t, v in vs:
        s = score(ctx['judge'](v))
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': f'narrow-param {t}'}
        if s < best: best, bsrc, bt = s, v, t
    if bsrc: return {'result': 'better', 'diffs': best - 1, 'profile': ctx['profile'], 'src': bsrc, 'note': f'narrow-param {bt}'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'narrow-param {len(vs)}'}


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    name, f = a[0], a[1]
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    if '-p' in a: prof = a[a.index('-p') + 1]
    hunt._init()
    base = score(hunt._judge((name, src, prof)))
    best, bsrc, bt = base, None, ''
    vs = variants(src, name)
    for t, v in vs:
        s = score(hunt._judge((name, v, prof)))
        if s < best: best, bsrc, bt = s, v, t
        if s == 0: break
    print(f'{name}: base {base}, {len(vs)} variants, best {best} {bt}' + (' MATCH' if best == 0 else ''))
    if bsrc:
        open(f[:f.rfind('.')] + '.pt' + f[f.rfind('.'):], 'w', encoding='utf-8', newline='\n').write(
            (f'/* compiler: {prof} */\n' if prof else '') + bsrc)
    import os; sys.stdout.flush(); os._exit(0)
