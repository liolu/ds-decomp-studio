"""callsplit.py NAME FILE.c|.cpp | --dir DIR... : pull a call out of another call's argument list into a local.

  f(a, g(b), n);    ->    q0 = g(b);  f(a, q0, n);

The local's type comes from g's prototype in FILE (`T g(...)`); calls without one are skipped. Each nested call alone
is a variant (statement-level calls only), judged, the best kept when it beats the file (old -> .presplit).

Why: mwcc cuts a long straight block into scheduling blocks at calls; splitting an earlier statement moves the cut.
HoM r58 list3 func_ov112_020ea638 (2026-12-08): 3 diffs, `add r2` scheduled before `mov r1, r0` after a
G2_GetBG2ScrPtr copy; pr.py showed a scheduler pass starting between that call and its result's use; splitting any of
the 4 earlier `MIi_CpuCopy16(raw + K, func_0200a840(), 0x800);` = MATCH. Technique id: block-cut-split."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

KW = {'if', 'while', 'for', 'switch', 'return', 'sizeof'}


def _close(s, i):
    d = 0
    for k in range(i, len(s)):
        if s[k] == '(':
            d += 1
        elif s[k] == ')':
            d -= 1
            if d == 0:
                return k
    return -1


def rettypes(src):
    out = {}
    for m in re.finditer(r'^[ \t]*(?:extern\s+)?((?:const\s+|unsigned\s+|signed\s+|struct\s+)*[A-Za-z_]\w*[\s\*]*?)\s*\**\s*'
                         r'\b([A-Za-z_]\w*)\s*\([^;{)]*\)\s*;', src, re.M):
        full = src[m.start():m.end()]
        name = m.group(2)
        head = full[:full.index(name)].strip()
        head = re.sub(r'^extern\s+', '', head)
        if head and head != 'void' and not head.startswith(('return', 'typedef')):
            out[name] = head
    return out


def variants(src, name):
    sp = hunt.body_span(src, name)
    if not sp:
        return []
    hs, bs, be, _ = sp
    body = src[bs:be - 1]
    types = rettypes(src)
    out, k = [], 0
    lines = body.split('\n')
    for i, l in enumerate(lines):
        m = re.match(r'^([ \t]*)([A-Za-z_]\w*)\s*\(', l)
        if not m or m.group(2) in KW or not l.rstrip().endswith(';'):
            continue
        p0 = l.index('(', m.end() - 1)
        p1 = _close(l, p0)
        if p1 < 0:
            continue
        args = l[p0 + 1:p1]
        for c in re.finditer(r'\b([A-Za-z_]\w*)\s*\(', args):
            g = c.group(1)
            if g in KW or g not in types:
                continue
            a0 = p0 + 1 + c.end() - 1
            a1 = _close(l, a0)
            if a1 < 0:
                continue
            call = l[p0 + 1 + c.start():a1 + 1]
            var = f'q{k}'; k += 1
            ind = m.group(1)
            new = lines[:i] + [f'{ind}{var} = {call};', l[:p0 + 1 + c.start()] + var + l[a1 + 1:]] + lines[i + 1:]
            nb = '\n'.join(new)
            base = re.match(r'\s*\n?([ \t]*)', body).group(1) or '    '
            nb = re.sub(r'^(\s*\n)?', lambda mm: (mm.group(0) or '') + f'{base}{types[g]} {var};\n', nb, count=1)
            out.append(src[:bs] + nb + src[be - 1:])
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'])
    if not vs: return {'result': 'skip', 'note': 'no call inside a call argument'}
    best = (score(ctx['base']), None)
    for v in vs:
        s = score(ctx['judge'](v))
        if s < best[0]: best = (s, v)
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': 'block-cut-split'}
    if best[1]: return {'result': 'better', 'diffs': best[0] - 1, 'profile': ctx['profile'], 'src': best[1], 'note': 'block-cut-split'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'block-cut-split {len(vs)}'}


def one(name, f):
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    vs = variants(src, name)
    if not vs: return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    best = (a, None)
    for v in vs:
        s = score(hunt._judge((name, v, prof)))
        if s < best[0]: best = (s, v)
        if s == 0: break
    if best[1] is not None:
        Path(f).replace(f + '.presplit')
        open(f, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + best[1])
        return f'{name}: {"MATCH" if best[0] == 0 else "BETTER"} {a} -> {best[0]} ({len(vs)} variants)'
    return f'{name}: {a} kept old ({len(vs)} variants)'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    hunt._init()
    if a[0] == '--dir':
        for d in a[1:]:
            for f in sorted(list(Path(d).glob('*.c')) + list(Path(d).glob('*.cpp'))):
                if '.' in f.stem: continue
                print(one(f.stem, str(f)), flush=True)
    else:
        print(one(a[0], a[1]))
    import os; sys.stdout.flush(); os._exit(0)
