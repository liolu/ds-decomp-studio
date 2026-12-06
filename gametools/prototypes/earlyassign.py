"""earlyassign.py NAME FILE.c [-p PROFILE] : move a plain assignment `local = <field or global read>;` to every
earlier statement position of the same block, and judge each variant.

mwccarm colours registers in the order values become live: reading a field or a global into a local earlier in the
source than where the target uses it changes which callee-saved register it gets (and the order of the `mov`s),
where permuting the declarations does not. Only side-effect-free right-hand sides are moved (no call, no ++/--,
no assignment): identifiers, `->`, `.`, `[...]`, casts, + - * & | << >> and constants. Positions: the start of
each earlier statement of the same block (after the declarations). Variants are capped at 60; the best is printed
(and written to FILE.ea.c when it beats FILE.c).

Origin: Heroes of Mana r55 list4 (2026-12-06): ChgShisetuKido (`pal = o->pal` before two global loads: mov r5,r0
first) and func_ov123_020caaac (`p = data_ov123_020e4734` before the volatile key-register reads: p in r5, not r2),
both MATCH, after declaration-order permutation found nothing. Technique id: early-assign."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

ASSIGN = re.compile(r'^(\s*)([A-Za-z_]\w*)\s*=\s*([^;=]+);\s*(//.*)?$')
PURE = re.compile(r'^[\w\s\->.\[\]()*&|+<>~x]+$')
DECL = re.compile(r'^\s*(?:const\s+|volatile\s+|register\s+|unsigned\s+|signed\s+|struct\s+)*[A-Za-z_]\w*[\s*]+[A-Za-z_]\w*(\s*\[[^\]]*\])?(\s*=.*)?;\s*$')
MAX = 60


def _pure(rhs):
    if not PURE.match(rhs) or '++' in rhs or '--' in rhs: return False
    # a call is an identifier followed by '(' (a cast `(T *) x` has no identifier before its parenthesis)
    return not re.search(r'[A-Za-z_]\w*\s*\(', rhs)


def variants(src, name):
    sp = hunt.body_span(src, name)
    if not sp: return []
    hs, bs, be, _ = sp
    pre, body, post = src[:bs], src[bs:be - 1], src[be - 1:]
    lines = body.split('\n')
    depth, info = 1, []  # (line index, depth at line start, is statement start)
    for i, l in enumerate(lines):
        info.append((i, depth))
        depth += l.count('{') - l.count('}')
    # top of the statements: first line after the leading declarations
    first = 0
    for i, l in enumerate(lines):
        if not l.strip() or DECL.match(l) and '(' not in l.split('=')[0]:
            first = i + 1; continue
        break
    out = []
    for i, d in info:
        m = ASSIGN.match(lines[i])
        if not m or i < first or not _pure(m.group(3).strip()): continue
        # earlier statement starts in the same block: same depth, back to the block opening
        targets = []
        for j in range(i - 1, first - 1, -1):
            dj = info[j][1]
            if dj < d: break
            if dj == d and lines[j].strip() and not lines[j].strip().startswith(('}', '//', '/*', 'else', 'case', 'default')):
                targets.append(j)
        for j in targets:
            ls = lines[:i] + lines[i + 1:]
            ls.insert(j, re.match(r'\s*', lines[j]).group(0) + lines[i].strip())
            out.append((f'early-assign:{m.group(2)}@{j - first}', pre + '\n'.join(ls) + post))
            if len(out) >= MAX: return out
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'])
    if not vs: return {'result': 'skip', 'note': 'no movable plain assignment'}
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
        out = f[:-2] + '.ea.c'
        open(out, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + res[0][2])
        print('wrote', out)
    import os; sys.stdout.flush(); os._exit(0)
