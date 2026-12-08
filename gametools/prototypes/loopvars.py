"""loopvars.py NAME FILE.c [-p PROFILE] [--limit N] [-j J] [--budget SECONDS=100] : which local counts each loop, judged for every choice.

mwcc 2.0 colours registers per variable, not per loop: whether two loops share a counter, or a loop gets its own
fresh one, changes the registers of everything around it, where declaration order does not. HoM r56 (2026-12-07)
matched 6 functions by enumerating this by hand (func_ov111_020e57a0 `j, j, k` 20 -> 0, func_ov117_020e30d8 all
three loops on `i` 18 -> 0, func_ov119_020ea11c, PutStringByObj, func_ov118_020e28cc then declperm, ...).

Loops: `for (V = ...; ...; ...)` and m2c's `V = E; do { ... } while (...);`. For each loop the counter V is renamed,
inside the loop only, to every integer local of the function or to a fresh local `lvN`; a choice is skipped when
the value would be needed after the loop (the next use of V or of the new name after the loop is not an
assignment) or the new name is already used inside the loop. Single-loop changes first, then combinations (random
past --limit, default 300). Judged in J workers (default 6); the best goes to FILE.lv.c when it beats FILE.c.
Run declperm on the result: the right counters often only make the declaration order reachable.
Technique id: loop-var-reuse."""
import itertools, os, random, re, sys
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

INTT = r'(?:s8|u8|s16|u16|s32|u32|int|long|short|unsigned int|unsigned long|unsigned short|char|unsigned char)'


def _close(s, i, o='{', c='}'):
    """index after the bracket that closes s[i] == o"""
    d = 0
    for k in range(i, len(s)):
        if s[k] == o: d += 1
        elif s[k] == c:
            d -= 1
            if d == 0: return k + 1
    return len(s)


def loops(body):
    """[(start, end, V)] in source order"""
    out = []
    for m in re.finditer(r'\bfor\s*\(\s*([A-Za-z_]\w*)\s*=', body):
        hp = body.index('(', m.start())
        he = _close(body, hp, '(', ')')
        k = he
        while k < len(body) and body[k].isspace(): k += 1
        end = _close(body, k) if k < len(body) and body[k] == '{' else body.find(';', k) + 1
        out.append((m.start(), end, m.group(1)))
    for m in re.finditer(r'(?m)^([ \t]*)([A-Za-z_]\w*)\s*=\s*[^;=]+;\s*\n\s*do\s*\{', body):
        b = body.index('{', m.end() - 1)
        e = _close(body, b)
        w = re.match(r'\s*while\s*\([^;]*\)\s*;', body[e:])
        if w:
            out.append((m.start() + len(m.group(1)), e + w.end(), m.group(2)))
    return sorted(out)


def _next_is_assign(body, name, pos):
    m = re.search(rf'\b{re.escape(name)}\b', body[pos:])
    if not m: return True
    rest = body[pos + m.start():]
    if re.match(rf'{re.escape(name)}\s*=(?!=)', rest): return True
    before = body[max(0, pos + m.start() - 12):pos + m.start()]
    return bool(re.search(r'for\s*\(\s*$', before)) and bool(re.match(rf'{re.escape(name)}\s*=(?!=)', rest))


def int_locals(src, name):
    sp = hunt.body_span(src, name)
    if not sp: return [], {}
    body = src[sp[1]:sp[2]]
    names, types = [], {}
    for m in re.finditer(rf'(?m)^\s*((?:unsigned\s+|signed\s+)?{INTT})\s+([^;()=]+);', body):
        for part in m.group(2).split(','):
            v = part.strip().lstrip('*')
            if re.fullmatch(r'[A-Za-z_]\w*', v) and '*' not in part:
                names.append(v); types[v] = m.group(1)
    return names, types


def apply(src, name, choice):
    """choice: per loop index, None (keep) or the new counter name. Returns the source or None (not allowed)."""
    sp = hunt.body_span(src, name)
    hs, bs, be, _ = sp
    body = src[bs:be - 1]
    fresh = []
    for k, c in enumerate(choice):
        if c is None: continue
        L = loops(body)
        if k >= len(L): return None
        a, b, v = L[k]
        if c == v: continue
        span = body[a:b]
        if re.search(rf'\b{re.escape(c)}\b', span): return None
        if not _next_is_assign(body, v, b) or not _next_is_assign(body, c, b): return None
        body = body[:a] + re.sub(rf'\b{re.escape(v)}\b', c, span) + body[b:]
        if c.startswith('lv') and c not in fresh: fresh.append(c)
    if fresh:
        _, types = int_locals(src, name)
        ind = re.match(r'\n?([ \t]*)', body).group(1) or '    '
        body = '\n' + ''.join(f'{ind}s32 {f};\n' for f in fresh) + body.lstrip('\n')
    return src[:bs] + body + src[be - 1:]


def variants(src, name, limit=150, seed=1):
    sp = hunt.body_span(src, name)
    if not sp: return []
    body = src[sp[1]:sp[2] - 1]
    L = loops(body)
    if not L: return []
    locs, _ = int_locals(src, name)
    cands = [[None] + [x for x in locs if x != v] + [f'lv{k}'] for k, (_, _, v) in enumerate(L)]
    out, seen = [], set()

    def add(ch):
        t = tuple(ch)
        if t in seen or all(c is None for c in ch): return
        seen.add(t)
        s = apply(src, name, ch)
        if s and s != src and s not in out: out.append(s)

    # by number of loops changed: every single change, then every pair, then every triple... (the HoM fixes changed
    # 1-3 loops), random past that
    # capped by attempts and time: when most choices are refused (apply -> None) the output never reaches `limit` and
    # the pairs/triples of 8 loops x 15 locals are millions (HoM r57 list3 GetBoxSize4fly hung here)
    import time
    t0, tries = time.time(), 0
    for n in range(1, len(L) + 1):
        for ks in itertools.combinations(range(len(L)), n):
            for picks in itertools.product(*[cands[k][1:] for k in ks]):
                tries += 1
                if len(out) >= limit or tries > 40 * limit or time.time() - t0 > 20: return out
                ch = [None] * len(L)
                for k, c in zip(ks, picks): ch[k] = c
                add(ch)
    return out[:limit]


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def job(a):
    name, text, prof = a
    return score(hunt._judge((name, text, prof))), text


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'], 40)
    if not vs: return {'result': 'skip', 'note': 'no loop counter to change'}
    best, bsrc = score(ctx['base']), None
    for v in vs:
        s = score(ctx['judge'](v))
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': 'loop-var-reuse'}
        if s < best: best, bsrc = s, v
    if bsrc: return {'result': 'better', 'diffs': best - 1, 'profile': ctx['profile'], 'src': bsrc, 'note': 'loop-var-reuse'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'loop-var-reuse {len(vs)}'}


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    name, f = a[0], a[1]
    def opt(k, d): return a[a.index(k) + 1] if k in a else d
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    prof = opt('-p', prof)
    vs = variants(src, name, int(opt('--limit', 300)))
    sp = hunt.body_span(src, name)
    print(f'{name}: {len(loops(src[sp[1]:sp[2] - 1])) if sp else 0} loops, {len(vs)} variants', flush=True)
    if not vs:
        sys.exit(0)
    # --budget S (default 100): stop judging after S seconds and keep what was judged, so agents stay under their
    # 2-minute command limit (HoM r57 list3 GetBoxSize4fly: 12+ loops, killed with no output)
    import time
    t0, budget, res = time.time(), float(opt('--budget', 100)), []
    with Pool(int(opt('-j', 6)), initializer=hunt._init, initargs=(True,)) as pool:
        for r in pool.imap(job, [(name, t, prof) for t in [src] + vs], chunksize=2):
            res.append(r)
            if r[0] == 0 or time.time() - t0 > budget:
                break
        pool.terminate()
    base, best = res[0][0], min(res, key=lambda r: r[0])
    print(f'base {base} best {best[0]} ({len(res) - 1}/{len(vs)} judged)' + (' MATCH' if best[0] == 0 else ''), flush=True)
    if best[0] < base:
        stem, ext = os.path.splitext(f)
        open(stem + '.lv' + ext, 'w', encoding='utf-8', newline='\n').write(
            (f'/* compiler: {prof} */\n' if prof else '') + best[1])
        print('wrote', stem + '.lv' + ext, flush=True)
    sys.stdout.flush(); os._exit(0)
