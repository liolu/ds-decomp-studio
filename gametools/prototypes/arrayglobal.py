"""arrayglobal.py NAME FILE.c [-p PROFILE] : declare a global object as an array (`extern s32 X[];`) instead of a
struct / scalar, keeping every access the same.

  extern T data_X;   (T a struct, M2C_UNK or a scalar)  ->  extern s32 data_X[];
  M2C_FIELD(&data_X, s32 *, 0xC)                         ->  data_X[3]          (word-aligned s32/u32 fields)
  &data_X                                                 ->  ((T *) data_X)
  data_X (any other use)                                  ->  (*(T *) data_X)
One variant per global (and one with all of them). Each is judged; the best is printed (and written to
FILE.ag.c when it beats FILE.c).

Why: mwccarm materialises an array symbol differently from a struct object (its address is a value, not an lvalue
of the object): register allocation and the order of literal-pool constants change. Origin: Heroes of Mana r48
list48 (2026-12-04), func_ov120_020ee458: `extern s32 data_ov120_020f46dc[]; data_ov120_020f46dc[3] = 0x5C8;` took
it from 26 to 8 diffs where `extern struct {...} data; data.fC = ...` did not. Technique id: array-global."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

# any global, not only data_*: SDK-named objects (OSi_*, mbi_*, ...) too (HoM r55 list13: func_0201eb28 got 0 variants)
DECL = re.compile(r'^extern\s+(?:const\s+)?((?:struct\s+)?[A-Za-z_][\w ]*?\**)\s+([A-Za-z_]\w*)\s*;[^\n]*$', re.M)
SCALAR_OK = re.compile(r'^(?:M2C_UNK|[us](?:8|16|32)|int|long|short|char|void \*|\w+_t|[A-Z]\w*|struct \w+)$')


def variants(src, name):
    sp = hunt.body_span(src, name)
    if not sp: return []
    body = src[sp[1]:sp[2]]
    cands = [(m, m.group(1).strip(), m.group(2)) for m in DECL.finditer(src)
             if re.search(rf'\b{m.group(2)}\b', body) and '[' not in m.group(0)]
    cands = [c for c in cands if SCALAR_OK.match(c[1])]
    out = []

    def conv(s, ty, g):
        decl = f'extern s32 {g}[];'
        s = re.sub(rf'^extern\s+(?:const\s+)?[A-Za-z_][\w ]*?\**\s+{g}\s*;[^\n]*$', decl, s, count=1, flags=re.M)
        # word fields of the m2c macro -> index, other m2c fields: the array decays to the address
        s = re.sub(rf'M2C_FIELD\(\s*&\s*{g}\s*,\s*[us]32\s*\*\s*,\s*(0x[0-9A-Fa-f]+|\d+)\s*\)',
                   lambda m: f'{g}[{int(m.group(1), 0) // 4}]' if int(m.group(1), 0) % 4 == 0 else m.group(0), s)
        s = re.sub(rf'&\s*{g}\b(?!\s*\[)', g, s) if ty in ('M2C_UNK', 'void') else s
        if ty in ('M2C_UNK', 'void'):
            return s
        # typed object: every other use reads the array through the old type
        head, _, tail = s.partition(decl)
        tail = re.sub(rf'\b{g}\b(?!\s*\[)', f'(*({ty} *) {g})', tail)
        return head + decl + tail

    def conv_struct(s, ty, g):
        # keep the struct type, declare an unsized array of it: `extern T g[];`, `g.f` -> `g->f`, `&g` -> `g`
        # (HoM r55 list18 SND_RecvCommandReply: MATCH this way, the s32-array form gave 17 diffs)
        decl = f'extern {ty} {g}[];'
        s = re.sub(rf'^extern\s+(?:const\s+)?[A-Za-z_][\w ]*?\**\s+{g}\s*;[^\n]*$', decl, s, count=1, flags=re.M)
        head, _, tail = s.partition(decl)
        tail = re.sub(rf'\b{g}\s*\.', f'{g}->', tail)
        tail = re.sub(rf'&\s*{g}\b(?!\s*\[)', g, tail)
        return head + decl + tail

    for _, ty, g in cands:
        out.append((f'array-global:{g}', conv(src, ty, g)))
        if ty not in ('M2C_UNK', 'void') and not re.match(r'^(?:[us](?:8|16|32)|int|long|short|char)$', ty):
            out.append((f'struct-array-global:{g}', conv_struct(src, ty, g)))
    # const-table: `const` on an extern the body only reads lets 2.0 move its loads past pointer stores
    # (HoM r55 list20 mtx_RotateX: `extern const s16 data_02030644[]` -> MATCH). A write to it fails to compile,
    # which only scores worse.
    for m in re.finditer(r'^extern\s+(?!const\b)([^;()\n]*?)\b([A-Za-z_]\w*)\s*(\[[^\]]*\])?\s*;[^\n]*$', src, re.M):
        g = m.group(2)
        if not re.search(rf'\b{g}\b', body):
            continue
        out.append((f'const-global:{g}', src[:m.start()] + 'extern const ' + src[m.start() + 7:]))
    if len(cands) > 1:
        s = src
        for _, ty, g in cands: s = conv(s, ty, g)
        out.append(('array-global-all', s))
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'])
    if not vs: return {'result': 'skip', 'note': 'no extern data_ global used in the body'}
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
    hunt._init()
    base = score(hunt._judge((name, src, prof)))
    res = sorted(((score(hunt._judge((name, v, prof))), t, v) for t, v in vs), key=lambda x: x[0])
    print('base', base)
    for s, t, _ in res[:10]: print(s, t)
    if res and res[0][0] < base:
        out = f[:-2] + '.ag.c'
        open(out, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + res[0][2])
        print('wrote', out)
    import os; sys.stdout.flush(); os._exit(0)
