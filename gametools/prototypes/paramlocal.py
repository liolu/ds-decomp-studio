"""paramlocal.py NAME FILE.c [-p PROFILE] [--limit N] : copy a parameter into a local at an earlier statement and
use the local from there on; judged on the profile and on the profile + `-flag no-opt_propagation`.

A stack (or register) parameter tested right after a store lands in the wrong register; reading it into a local just
before the store fixes it, but only with no-opt_propagation (on the plain profile the copy is propagated away):
HoM r56 list4 SetUpUnitSymbol / SetUpUnitSymbolInShip 4 diffs -> MATCH with
  hp = ...; fl = flag; *hp |= 1 << pal; if (fl != 0) ...   on "2.0/sp1p5 -profile -flag no-opt_propagation".
Parameters that the body assigns are skipped. Positions: the start of each top-level statement up to the first
use. The best variant goes to FILE.pl.c when it beats FILE.c (its profile on the first line).
Technique id: param-local-noprop."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

NOPROP = '-flag no-opt_propagation'


def params(head):
    m = re.search(r'\((.*)\)\s*$', head.strip().rstrip('{').strip(), re.S)
    if not m: return []
    out = []
    for p in m.group(1).split(','):
        p = p.strip()
        mm = re.match(r'^(.*?)([A-Za-z_]\w*)$', p)
        if mm and mm.group(1).strip() and p != 'void' and '(' not in p:
            out.append((mm.group(1).strip(), mm.group(2)))
    return out


def variants(src, name):
    sp = hunt.body_span(src, name)
    if not sp: return []
    hs, bs, be, _ = sp
    head, body = src[hs:bs], src[bs:be - 1]
    lines = body.split('\n')
    out = []
    for ty, p in params(head):
        if re.search(rf'\b{p}\s*(?:[-+*/&|^]|<<|>>)?=(?!=)|\b{p}\s*(?:\+\+|--)|(?:\+\+|--)\s*{p}\b|&\s*{p}\b', body):
            continue
        uses = [i for i, l in enumerate(lines) if re.search(rf'\b{p}\b', l)]
        if not uses: continue
        first = uses[0]
        loc = f'{p}_l'
        # top-level statement starts before (and at) the first use
        depth, starts = 0, []
        decl_end = 0
        for i, l in enumerate(lines[:first + 1]):
            s = l.strip()
            if depth == 0 and s and not s.startswith(('}', '//', '/*', 'else', 'case', 'default')):
                if re.match(r'^(?:const\s+|volatile\s+|unsigned\s+|signed\s+|struct\s+)*[A-Za-z_]\w*[\s*]+[A-Za-z_]\w*(\s*\[[^\]]*\])?(\s*=[^;]*)?;$', s) and not re.match(r'^(return|goto)\b', s):
                    decl_end = i + 1
                else:
                    starts.append(i)
            depth += l.count('{') - l.count('}')
        # nearest the first use first, 6 positions per parameter (the copy belongs right before the use)
        for k in [k for k in reversed(starts) if k >= decl_end][:6]:
            ind = re.match(r'^\s*', lines[k]).group(0)
            new = lines[:decl_end] + [f'{ind}{ty} {loc};'] + lines[decl_end:k] + [f'{ind}{loc} = {p};'] + \
                [re.sub(rf'\b{p}\b', loc, l) for l in lines[k:]]
            out.append(src[:bs] + '\n'.join(new) + src[be - 1:])
            # the statement there is a store through a computed address `*(T *)(E) op= v;`: take the address into a
            # pointer first, then the parameter copy, then the store (SetUpUnitSymbol needed both)
            st = re.match(r'^(\s*)\*\s*\(\s*((?:volatile\s+)?[A-Za-z_]\w*\s*\*)\s*\)\s*(\(.*\))\s*([-+*/&|^]?=|<<=|>>=)\s*(.+;)\s*$', lines[k])
            if st:
                i2, t2, e2, op, v2 = st.groups()
                new = lines[:decl_end] + [f'{ind}{ty} {loc};', f'{ind}{t2} st_l;'] + lines[decl_end:k] + \
                    [f'{i2}st_l = ({t2}){e2};', f'{ind}{loc} = {p};', f'{i2}*st_l {op} {v2}'] + \
                    [re.sub(rf'\b{p}\b', loc, l) for l in lines[k + 1:]]
                out.append(src[:bs] + '\n'.join(new) + src[be - 1:])
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def profs(p):
    p = p or '2.0/sp1p5'
    return [p] if 'no-opt_propagation' in p else [p, f'{p} {NOPROP}']


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'])
    if not vs: return {'result': 'skip', 'note': 'no read-only parameter'}
    best, bsrc, bp = score(ctx['base']), None, ctx['profile']
    for v in vs[:30]:
        for pr in profs(ctx['profile']):
            s = score(ctx['judge'](v, pr) if pr != ctx['profile'] else ctx['judge'](v))
            if s < best: best, bsrc, bp = s, v, pr
            if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': pr, 'src': v, 'note': 'param-local-noprop'}
    if bsrc: return {'result': 'better', 'diffs': best - 1, 'profile': bp, 'src': bsrc, 'note': 'param-local-noprop'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'param-local {len(vs)}'}


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    name, f = a[0], a[1]
    lim = int(a[a.index('--limit') + 1]) if '--limit' in a else 40
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    if '-p' in a: prof = a[a.index('-p') + 1]
    hunt._init()
    vs = variants(src, name)
    base = score(hunt._judge((name, src, prof)))
    best, bsrc, bp = base, None, prof
    for v in vs[:lim]:
        for pr in profs(prof):
            s = score(hunt._judge((name, v, pr)))
            if s < best: best, bsrc, bp = s, v, pr
        if best == 0: break
    print(f'{name}: base {base}, {min(len(vs), lim)} variants x {len(profs(prof))} profiles, best {best}' + (' MATCH' if best == 0 else ''))
    if bsrc:
        open(f[:-2] + '.pl.c', 'w', encoding='utf-8', newline='\n').write(f'/* compiler: {bp} */\n' + bsrc)
        print('wrote', f[:-2] + '.pl.c', bp)
    import os; sys.stdout.flush(); os._exit(0)
