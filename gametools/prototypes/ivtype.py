"""ivtype.py NAME FILE.c [-p PROFILE] : loop counters declared unsigned, the loop test kept signed.

For every `for (V = ...; V < E; ...)` / `V <= E` whose counter V is a local declared s32/int/s16: declare V `u32`
and write the test `(s32)V < E`. The test stays a signed compare (`blt`), but the counter and its strength-reduced
partner (V*K) swap registers. One variant per counter, one with all of them, and the same with `u16`. Each is
judged; the best is printed (and written to FILE.iv.c when it beats FILE.c).

Origin: Heroes of Mana r55 list15 (2026-12-06): SetObjBitMap went 9 -> 0 diffs with `u32 row;` +
`for (row = 0; (s32)row < 40; row++)` after declperm had stalled. Technique id: unsigned-iv-signed-cmp."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

FOR = re.compile(r'for\s*\(\s*([A-Za-z_]\w*)\s*=[^;]*;\s*\1\s*(<=?)\s*([^;]+);')


def variants(src, name):
    sp = hunt.body_span(src, name)
    if not sp: return []
    bs, be = sp[1], sp[2]
    body = src[bs:be]
    vs = []
    for v in dict.fromkeys(m.group(1) for m in FOR.finditer(body)):
        if re.search(rf'^\s*(?:s32|int|s16|signed int|long)\s+(?:[\w\s,*]*,\s*)?{v}\b[^;(]*;', body, re.M):
            vs.append(v)

    def conv(s, names, ut):
        b = s[bs:be]
        for v in names:
            # the declaration: `s32 v;` alone on its line, or inside a list `s32 a, v, b;` -> own line
            m = re.search(rf'^(\s*)(s32|int|s16|signed int|long)(\s+)([^;\n]*)\b{v}\b([^;\n]*);', b, re.M)
            if not m: continue
            rest = [x.strip() for x in (m.group(4) + v + m.group(5)).split(',') if x.strip() and x.strip() != v]
            new = m.group(1) + f'{ut} {v};' + (f'\n{m.group(1)}{m.group(2)} ' + ', '.join(rest) + ';' if rest else '')
            b = b[:m.start()] + new + b[m.end():]
            b = re.sub(rf'(for\s*\(\s*{v}\s*=[^;]*;\s*){v}(\s*<=?)', rf'\1(s32){v}\2', b)
        return s[:bs] + b + s[be:]

    out = []
    for ut in ('u32', 'u16'):
        for v in vs:
            out.append((f'iv-{ut}:{v}', conv(src, [v], ut)))
        if len(vs) > 1:
            out.append((f'iv-{ut}:all', conv(src, vs, ut)))
    return [(t, s) for t, s in out if s != src]


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'])
    if not vs: return {'result': 'skip', 'note': 'no signed for-loop counter'}
    best, bsrc, btag = score(ctx['base']), None, None
    for tag, v in vs:
        s = score(ctx['judge'](v))
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': tag}
        if s < best: best, bsrc, btag = s, v, tag
    if bsrc: return {'result': 'better', 'diffs': best - 1, 'profile': ctx['profile'], 'src': bsrc, 'note': btag}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'{len(vs)} variants'}


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    prof = a[a.index('-p') + 1] if '-p' in a else None
    name, f = a[0], a[1]
    src = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/\n', src)
    if m:
        prof = prof or m.group(1); src = src[m.end():]
    vs = variants(src, name)
    print(len(vs), 'variants')
    if '--dry' in a:
        for t, v in vs: print('---', t); print(v[hunt.body_span(v, name)[1]:][:600])
        sys.exit(0)
    hunt._init()
    base = score(hunt._judge((name, src, prof)))
    res = sorted(((score(hunt._judge((name, v, prof))), t, v) for t, v in vs), key=lambda x: x[0])
    print('base', base)
    for s, t, _ in res[:10]: print(s, t)
    if res and res[0][0] < base:
        out = f[:-2] + '.iv.c'
        open(out, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + res[0][2])
        print('wrote', out)
    import os; sys.stdout.flush(); os._exit(0)
