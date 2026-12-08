"""sinkarms.py NAME FILE.c|.cpp | --dir DIR... : move a statement that follows an if/else into both arms.

  if (c) { A } else { B }  S;     ->     if (c) { A S; } else { B S; }

S = up to 2 simple statements right after the else block (assignment, `x += k`, `x++`, a call), not a declaration,
`return`, `break`, `continue` or `goto`. The compiler merges the two copies into the join block again, but at a
different place in the schedule. Each candidate alone is judged; the best is kept when it beats the file (old ->
.presink).

Origin: HoM r58 list2 func_ov121_020ec130 (2026-12-08): 2 diffs = `cmp` scheduled before the loop's `add dst`;
`dst += 0x20;` written at the end of both arms of the last if/else gave `add i; add dst; cmp` = MATCH (do-while,
for-header and `++i >= n` forms all stayed at 2). Technique id: store-both-branches."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

ELSE = re.compile(r'\}\s*else\s*\{')
SIMPLE = re.compile(r'\s*(?!(?:return|break|continue|goto|if|for|while|do|switch|case|default)\b)'
                    r'(?![A-Za-z_][\w\s\*]*\s[\*\s]*\w+\s*(?:=|;|\[))'  # not a declaration
                    r'[^;{}]+;')


def _close(s, i):
    d = 0
    for k in range(i, len(s)):
        if s[k] == '{': d += 1
        elif s[k] == '}':
            d -= 1
            if d == 0: return k
    return -1


def _open_of(s, close):
    d = 0
    for k in range(close, -1, -1):
        if s[k] == '}': d += 1
        elif s[k] == '{':
            d -= 1
            if d == 0: return k
    return -1


def variants(src):
    out = []
    for m in ELSE.finditer(src):
        a_close = m.start()
        b_open = m.end() - 1
        b_close = _close(src, b_open)
        if b_close < 0: continue
        # the if arm: `if (...) {` ... `}` right before `else`
        a_open = _open_of(src, a_close)
        if a_open < 0 or not re.search(r'\bif\s*\((?:[^()]|\([^()]*\))*\)\s*$', src[max(0, a_open - 300):a_open]):
            continue
        rest, stmts, pos = src[b_close + 1:], [], 0
        for _ in range(2):
            sm = SIMPLE.match(rest, pos)
            if not sm: break
            stmts.append(sm.group(0).strip()); pos = sm.end()
            # every prefix (1 statement, then 2) is a candidate
            ind = re.search(r'\n([ \t]*)[^\n]*$', src[:a_close])
            ind = (ind.group(1) if ind else '    ') + '    '
            add = ''.join(f'{ind}{x}\n' for x in stmts)
            new = (src[:a_close].rstrip() + '\n' + add + src[a_close:b_close].rstrip() + '\n' + add +
                   src[b_close:b_close + 1] + rest[pos:])
            out.append(new)
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'])
    if not vs: return {'result': 'skip', 'note': 'no if/else followed by a simple statement'}
    best = (score(ctx['base']), None)
    for v in vs:
        s = score(ctx['judge'](v))
        if s < best[0]: best = (s, v)
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': 'store-both-branches'}
    if best[1]: return {'result': 'better', 'diffs': best[0] - 1, 'profile': ctx['profile'], 'src': best[1], 'note': 'store-both-branches'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'store-both-branches {len(vs)}'}


def one(name, f):
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    vs = variants(src)
    if not vs: return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    best = (a, None)
    for v in vs:
        s = score(hunt._judge((name, v, prof)))
        if s < best[0]: best = (s, v)
        if s == 0: break
    if best[1] is not None:
        Path(f).replace(f + '.presink')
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
                if ELSE.search(f.read_text(encoding='utf-8-sig', errors='replace')):
                    print(one(f.stem, str(f)), flush=True)
    else:
        print(one(a[0], a[1]))
    import os; sys.stdout.flush(); os._exit(0)
