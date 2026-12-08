"""fordo.py NAME FILE.c|.cpp | --dir DIR... : rewrite counted `for` loops whose first test is always true as do-while.

  for (i = 0; i < 0x18; i++) { BODY }   ->   { i = 0; do { BODY i++; } while (i < 0x18); }

Loops whose init sets the tested variable; when the first test is not known to pass (literal init and bound), the
guarded form `{ i = 0; if (i < n) { do { ... } while (i < n); } }` is written. Literal case: init and condition with a literal the init
satisfies (`<`, `<=`, `!=`, `>`, `>=`), with a braced body and no `continue` of their own. Variants: each loop alone,
then all together; judged on the file's profile, the best kept when it beats the file (old -> .prefordo).

Why: with optimisation mwcc drops the entry test of such a loop by itself, but under `-flag no-opt_propagation` it
keeps `cmp/bge` before the loop: +2 instructions per loop, a size miss. HoM r57 list1 (2026-12-08): OnStartcul2ninja
and OnStartcul4onlyWater matched on `2.0/sp1p5 -flag no-opt_propagation -profile` once their counted loops were
do-while (32 -> 0). Technique id: for-to-dowhile."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

FOR = re.compile(r'\bfor\s*\(')
OPS = {'<': lambda a, b: a < b, '<=': lambda a, b: a <= b, '!=': lambda a, b: a != b,
       '>': lambda a, b: a > b, '>=': lambda a, b: a >= b}


def _lit(s):
    s = s.strip()
    m = re.fullmatch(r'\(\s*\w+\s*\)\s*(.+)', s)  # `(s32) 0x28`
    if m: s = m.group(1).strip()
    try: return int(s.rstrip('uUlL'), 0)
    except ValueError: return None


def _match(src, i, open_c, close_c):
    d = 0
    for k in range(i, len(src)):
        if src[k] == open_c: d += 1
        elif src[k] == close_c:
            d -= 1
            if d == 0: return k
    return -1


def _split3(h):
    out, d, s = [], 0, 0
    for k, c in enumerate(h):
        if c in '([': d += 1
        elif c in ')]': d -= 1
        elif c == ';' and d == 0: out.append(h[s:k]); s = k + 1
    out.append(h[s:])
    return out if len(out) == 3 else None


def loops(src):
    """(start, end, replacement) for every convertible loop."""
    res = []
    for m in FOR.finditer(src):
        p0 = m.end() - 1
        p1 = _match(src, p0, '(', ')')
        if p1 < 0: continue
        parts = _split3(src[p0 + 1:p1])
        if not parts: continue
        init, cond, step = (x.strip() for x in parts)
        cm = re.fullmatch(r'\(?\s*(?:\(\s*\w+\s*\)\s*)?(\w+)\s*\)?\s*(<=|>=|!=|<|>)\s*(.+)', cond)
        if not cm or not step: continue
        v, op, bound = cm.group(1), cm.group(2), _lit(cm.group(3))
        start = None
        for a in init.split(','):
            am = re.fullmatch(r'\s*(\w+)\s*=\s*(.+)', a)
            if am and am.group(1) == v: start = _lit(am.group(2))
        guard = not (start is not None and bound is not None and OPS[op](start, bound))
        if start is None and not init: continue
        b0 = p1 + 1
        while b0 < len(src) and src[b0].isspace(): b0 += 1
        if b0 >= len(src) or src[b0] != '{': continue
        b1 = _match(src, b0, '{', '}')
        if b1 < 0: continue
        body = src[b0 + 1:b1]
        # a `continue` outside any inner loop would skip the step in the do-while
        inner = re.sub(r'\b(for|while)\s*\((?:[^()]|\([^()]*\))*\)\s*\{(?:[^{}]|\{[^{}]*\})*\}', '', body)
        inner = re.sub(r'\bdo\s*\{(?:[^{}]|\{[^{}]*\})*\}\s*while', '', inner)
        if re.search(r'\bcontinue\b', inner): continue
        ind = src[src.rfind('\n', 0, m.start()) + 1:m.start()]
        ind = ind if ind.strip() == '' else '    '
        steps = ''.join(f'{ind}    {s.strip()};\n' for s in step.split(',') if s.strip())
        if guard:
            # first test not known to pass: guard-then-do-while, always equivalent (HoM r57 list8
            # func_ov123_02093c84: puts the second counter's setup after the guard, 33 -> 22)
            rep = f'{{ {init}; if ({cond}) {{ do {{{body.rstrip()}\n{steps}{ind}}} while ({cond}); }} }}'
        else:
            rep = (f'{{ {init}; do {{{body.rstrip()}\n{steps}{ind}}} while ({cond}); }}' if init
                   else f'do {{{body.rstrip()}\n{steps}{ind}}} while ({cond});')
        res.append((m.start(), b1 + 1, rep))
    # keep outermost-first, no overlaps handled together: inner loops are converted in a second pass
    return res


def apply(src, picks):
    out, pos = [], 0
    for s, e, r in sorted(picks):
        if s < pos: continue
        out.append(src[pos:s]); out.append(r); pos = e
    out.append(src[pos:])
    return ''.join(out)


def variants(src):
    ls = loops(src)
    if not ls: return []
    vs = [apply(src, [l]) for l in ls]
    allv = src
    for _ in range(4):  # all loops, inner ones too (each pass converts the outermost that remain)
        nxt = apply(allv, loops(allv))
        if nxt == allv: break
        allv = nxt
    if allv not in vs: vs.append(allv)
    return vs


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'])
    if not vs: return {'result': 'skip', 'note': 'no counted for loop'}
    best = (score(ctx['base']), None)
    for v in vs:
        s = score(ctx['judge'](v))
        if s < best[0]: best = (s, v)
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': 'for-to-dowhile'}
    if best[1]: return {'result': 'better', 'diffs': best[0] - 1, 'profile': ctx['profile'], 'src': best[1], 'note': 'for-to-dowhile'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'for-to-dowhile {len(vs)}'}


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
        Path(f).replace(f + '.prefordo')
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
                if FOR.search(f.read_text(encoding='utf-8-sig', errors='replace')):
                    print(one(f.stem, str(f)), flush=True)
    else:
        print(one(a[0], a[1]))
    import os; sys.stdout.flush(); os._exit(0)
