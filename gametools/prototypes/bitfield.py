"""bitfield.py NAME FILE.c [-p PROFILE] : m2c shift pairs -> real bitfields.

m2c writes a bitfield read as `(u32) (E << A) >> B` (or `(s32) ...` for a signed field). Compiled back, mwccarm often
turns the shift pair into `rsb`/`and` with a mask (lo == 0) or keeps an extra shift, while the original read a
bitfield member and got `lsl`/`lsr` (`asr`). This rewrites each pair whose E is addressable into a read through a
bitfield struct at E's address:
    (u32) (M2C_FIELD(p, u32 *, 0xC) << 0x12) >> 0x12   ->   ((BF_u32_0_14 *) ((s8 *) (p) + (0xC)))->f
with `typedef struct { u32 f : 14; } BF_u32_0_14;` (fields are LSB first: a pad member of B-A bits comes first).
E may be M2C_FIELD(...), `*(T *) X`, a member path (`a->b`, `a.b[i]`) or a global; plain locals are skipped
(taking their address would force them to the stack). Variants: all pairs at once, then each base expression alone.
Each is judged; the best is printed (and written to FILE.bf.c when it beats FILE.c).

Origin: Heroes of Mana r48 list48 (2026-12-04), func_ov120_020ee458: declaring the fields as `u32 x:14` took the
draft from 293 diffs (size miss) to 26 with the exact size. Technique id: bitfield-u32."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

NUM = r'(0x[0-9A-Fa-f]+|\d+)'
PAIR = re.compile(r'<<\s*' + NUM + r'\s*\)\s*>>\s*' + NUM)
CAST = re.compile(r'\(\s*([us](?:8|16|32))\s*\)\s*$')
FIELD = re.compile(r'^M2C_FIELD\((.*),\s*([us](?:8|16|32))\s*\*\s*,\s*(0x[0-9A-Fa-f]+|\d+)\)$', re.S)
DEREF = re.compile(r'^\*\s*\(\s*([us](?:8|16|32))\s*\*\s*\)\s*(.+)$', re.S)
PATH = re.compile(r'^[A-Za-z_]\w*(?:\s*(?:->|\.)\s*\w+|\[[^\[\]]+\])+$')
GLOBAL = re.compile(r'^(?:data_|g_|s_)\w+$')
BITS = {'8': 8, '16': 16, '32': 32}


def _open_paren(src, p):
    """index of the '(' that opens the group ending just before position p (unmatched when walking back)."""
    depth = 0
    for i in range(p - 1, -1, -1):
        c = src[i]
        if c == ')': depth += 1
        elif c == '(':
            if depth == 0: return i
            depth -= 1
    return -1


def _address(e):
    """(address expression, container type or None) of an addressable E, else None."""
    e = e.strip()
    m = FIELD.match(e)
    if m: return f'((s8 *) ({m.group(1).strip()}) + ({m.group(3)}))', m.group(2)
    m = DEREF.match(e)
    if m: return f'({m.group(2).strip()})', m.group(1)
    if PATH.match(e) or GLOBAL.match(e): return f'&({e})', None
    return None


def pairs(src):
    """[(start, end, base_text, replacement, typedef)] for every convertible shift pair."""
    out = []
    for m in PAIR.finditer(src):
        s = _open_paren(src, m.start())
        if s < 0: continue
        e = src[s + 1:m.start()]
        w0 = max(0, s - 12)
        cm = CAST.search(src[w0:s])
        if not cm: continue
        cast = cm.group(1); start = w0 + cm.start()
        a, b = int(m.group(1), 0), int(m.group(2), 0)
        if b < a or b >= 32: continue
        ad = _address(e)
        if not ad: continue
        addr, ctype = ad
        cbits = BITS[ctype[1:]] if ctype else 32
        lo, w = b - a, 32 - b
        if lo + w > cbits: cbits = 32
        ct = ('s' if cast.startswith('s') else 'u') + str(cbits)
        tname = f'BF_{ct}_{lo}_{w}'
        body = (f'{ct} _p : {lo}; ' if lo else '') + f'{ct} f : {w};'
        out.append((start, m.end(), e.strip(), f'(({tname} *) {addr})->f', f'typedef struct {{ {body} }} {tname};'))
    return out


def apply(src, name, chosen):
    if not chosen: return None
    sp = hunt.body_span(src, name)
    for s, e, _, rep, _ in sorted(chosen, key=lambda x: -x[0]):
        src = src[:s] + rep + src[e:]
    tds = sorted({t for *_, t in chosen})
    tds = [t for t in tds if t not in src]
    sp = hunt.body_span(src, name)
    hs = sp[0] if sp else 0
    return src[:hs] + '\n'.join(tds) + ('\n\n' if tds else '') + src[hs:]


def variants(src, name):
    sp = hunt.body_span(src, name)
    if not sp: return []
    ps = [p for p in pairs(src) if sp[1] <= p[0] < sp[2]]
    if not ps: return []
    out = [('bitfield-all', apply(src, name, ps))]
    bases = []
    for p in ps:
        if p[2] not in bases: bases.append(p[2])
    if len(bases) > 1:
        for b in bases[:8]:
            out.append((f'bitfield:{b[:40]}', apply(src, name, [p for p in ps if p[2] == b])))
    return [(t, v) for t, v in out if v]


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'])
    if not vs: return {'result': 'skip', 'note': 'no addressable (cast)(E << A) >> B pair'}
    best, bsrc, btag = score(ctx['base']), None, None
    for tag, v in vs:
        s = score(ctx['judge'](v))
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': tag}
        if s < best: best, bsrc, btag = s, v, tag
    if bsrc: return {'result': 'better', 'diffs': best - 1, 'profile': ctx['profile'], 'src': bsrc, 'note': btag}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'{len(vs)} variants'}


if __name__ == '__main__':
    a = sys.argv[1:]
    prof = a[a.index('-p') + 1] if '-p' in a else None
    name, f = a[0], a[1]
    src = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/\n', src)
    if m:
        prof = prof or m.group(1); src = src[m.end():]
    vs = variants(src, name)
    print(len(vs), 'variants')
    if '--show' in a:
        for t, v in vs[:1]: print(v)
    hunt._init()
    base = score(hunt._judge((name, src, prof)))
    res = sorted(((score(hunt._judge((name, v, prof))), t, v) for t, v in vs), key=lambda x: x[0])
    print('base', base)
    for s, t, _ in res[:10]: print(s, t)
    if res and res[0][0] < base:
        out = f[:-2] + '.bf.c'
        open(out, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + res[0][2])
        print('wrote', out)
    import os; sys.stdout.flush(); os._exit(0)
