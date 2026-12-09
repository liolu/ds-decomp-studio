"""declperm.py NAME FILE.c [--n 400] [-j 10] [--profile P] [--subset a,b,c] [--repeat K [--budget 100]] : random permutations of the local declaration lines that
follow the `DECL-BEGIN` / `DECL-END` comments in FILE.c (or, without markers, the leading declarations of NAME),
judged in persistent worker processes (hunt._judge). The profile defaults to the file's `/* compiler: */` line.
--subset a,b,c: instead, EVERY order of just those locals' declaration lines (others keep their slots; up to 720). Writes FILE.best.c when a permutation beats FILE.c.
Why: declaration order of locals = callee-saved register order in mwcc (TnJ func_0203d0d8: xx r4, yy r5, p r6, q r7),
but NOT for params, nor when temporaries dominate. Technique id: decl-order. Origin: TnJ build/hunt/w/fperm.py (r21)."""
import os, random, re, sys, time
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

# a trailing comment after a declaration (`s32 x; /*D*/`): HoM r56 list20 got "0 orders" on such files
CMT = r'(?:/\*.*?\*/|//.*)?\s*'


def split_decls(lines, name):
    if any('DECL-BEGIN' in l for l in lines):
        i0 = next(i for i, l in enumerate(lines) if 'DECL-BEGIN' in l) + 1
        i1 = next(i for i, l in enumerate(lines) if 'DECL-END' in l)
        return i0, i1, lines[i0:i1]
    i0 = next(i for i, l in enumerate(lines) if re.match(r'^\w[^;]*\b' + re.escape(name) + r'\(', l))
    while not lines[i0].rstrip().endswith('{'):
        i0 += 1
    i0 += 1
    # `u8 mac[6] = {0};` (brace initialiser) cannot become an assignment: leave such lines in place and permute what
    # follows (HoM r56 list20 func_ov123_020a6144: "0 orders")
    while i0 < len(lines) and re.match(r'^\s+[A-Za-z_][\w \*]*\[\w*\]\s*=\s*\{[^;]*\}\s*;\s*' + CMT + '$', lines[i0]):
        i0 += 1
    # initialised locals `T x = E;` (one declarator, no call in the type) -> `T x;` + `x = E;` after the last
    # declaration, in their original order (HoM r55 list21: declperm found "0 orders" on such functions). `lines` is
    # changed in place: every caller builds its variants from it.
    INIT = re.compile(r'^(\s+)((?:const\s+|unsigned\s+|signed\s+|struct\s+)*[A-Za-z_]\w*[\s\*]+)(\w+)\s*=\s*([^;{]+);\s*$')
    k, inits = i0, []
    while k < len(lines) and (re.match(r'^\s+[A-Za-z_][\w \*\[\]]*(,[\w \*\[\]]+)*;\s*' + CMT + '$', lines[k]) or INIT.match(lines[k])):
        m = INIT.match(lines[k])
        if m and m.group(2).strip() not in ('return', 'else', 'goto'):
            lines[k] = f'{m.group(1)}{m.group(2).rstrip()} {m.group(3)};'.replace('* ', '*').replace(' *', ' *')
            inits.append(f'{m.group(1)}{m.group(3)} = {m.group(4).strip()};')
        elif m:
            break
        k += 1
    if inits:
        lines[k:k] = inits
    j = i0
    decl = []
    while j < len(lines) and re.match(r'^\s+[A-Za-z_][\w \*\[\]]*(,[\w \*\[\]]+)*;\s*' + CMT + '$', lines[j]):
        # `double z, ax;` -> type `double`, names `z`, `ax` (the type is the head of the first part minus its name)
        parts = re.sub(CMT + '$', '', lines[j].strip()).strip().rstrip(';').split(',')
        m = re.match(r'^(.*?)([\s\*]+)(\w+(?:\[\w*\])?)$', parts[0].strip())
        ty = m.group(1).strip()
        decl.append(f'    {ty} {m.group(2).strip()}{m.group(3)};')
        for part in parts[1:]:
            decl.append(f'    {ty} {part.strip()};')
        j += 1
    return i0, j, decl


def init_decls(lines, name):
    """the leading declaration lines as written, initialisers kept on their line (`s32 cnt = 0xa0;`): the order of
    the initialisers sets the register order too, which split_decls (inits moved below, in source order) cannot reach
    (HoM r56 list13 SituationbarMake: `s32 cnt = 0xa0;` moved after `s32 fill;` = MATCH, declperm 0/50)"""
    try:
        i0 = next(i for i, l in enumerate(lines) if re.match(r'^\w[^;]*\b' + re.escape(name) + r'\(', l))
    except StopIteration:
        return None
    while i0 < len(lines) and not lines[i0].rstrip().endswith('{'):
        i0 += 1
    i0 += 1
    D = re.compile(r'^\s+(?:const\s+|unsigned\s+|signed\s+|struct\s+|volatile\s+)*[A-Za-z_]\w*[\s\*]+\w+(\[\w*\])?\s*(=\s*[^;{]+)?;\s*' + CMT + '$')
    j = i0
    while j < len(lines) and D.match(lines[j]) and not re.match(r'^\s+(return|goto)\b', lines[j]):
        j += 1
    decl = lines[i0:j]
    if len(decl) < 2 or not any('=' in l for l in decl):
        return None
    return i0, j, decl


def variants(src, name, n, seed=1):
    lines = src.split('\n')
    orig = lines[:]
    try: i0, i1, decl = split_decls(lines, name)
    except StopIteration: return []
    rnd = random.Random(seed)
    seen, out = set(), []
    groups = []
    if len(decl) >= 2: groups.append((lines, i0, i1, decl))
    raw = init_decls(orig, name)
    if raw: groups.append((orig, raw[0], raw[1], raw[2]))
    for g, (ls, a, b, d) in enumerate(groups):
        want = n if len(groups) == 1 else (n // 2 if g == 0 else n - len(out))
        got = 0
        if g == len(groups) - 1 and raw:  # with initialisers: every single-line move first (the usual fix), then random
            for x in range(len(d)):
                for y in range(len(d)):
                    order = d[:]; order.insert(y, order.pop(x))
                    t = (g, tuple(order))
                    if t in seen or order == d or got >= want: continue
                    seen.add(t); out.append('\n'.join(ls[:a] + order + ls[b:])); got += 1
        for _ in range(want * 3):
            if got >= want: break
            order = d[:]; rnd.shuffle(order)
            t = (g, tuple(order))
            if t in seen or order == d: continue
            seen.add(t); out.append('\n'.join(ls[:a] + order + ls[b:])); got += 1
            if got >= want: break
    return out


def subset_variants(src, name, names):
    """every order of the declaration lines of `names` only, the other declarations keep their slots (HoM r56
    list20 setOneMojiChr: declperm's random 40 stopped at 11, the 24 orders of the 4 inner-loop locals gave 4 MATCH).
    Searches the leading declarations of NAME and every block-scope declaration line in the function."""
    from itertools import permutations
    lines = src.split('\n')
    D = re.compile(r'^\s+(?:const\s+|unsigned\s+|signed\s+|struct\s+|volatile\s+)*[A-Za-z_]\w*[\s\*]+(\w+)(\[\w*\])?\s*(=\s*[^;{]+)?;\s*' + CMT + '$')
    # only inside NAME's body: struct fields of the same name (indented too) made 3 names "712 orders"
    # (HoM r59 b21/b13)
    lo, hi = 0, len(lines)
    head = re.compile(r'^[A-Za-z_].*\b' + re.escape(name) + r'\s*\([^;]*$')
    start = next((i for i, l in enumerate(lines) if head.match(l)), None)
    if start is not None:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('}')), len(lines))
        lo, hi = start, end
    idx = [i for i, l in enumerate(lines) if lo <= i < hi and D.match(l) and D.match(l).group(1) in names
           and not re.match(r'^\s+(return|goto)\b', l)]
    if len(idx) < 2:
        return []
    out = []
    for p in permutations([lines[i] for i in idx]):
        if list(p) == [lines[i] for i in idx]:
            continue
        ls = lines[:]
        for i, l in zip(idx, p):
            ls[i] = l
        out.append('\n'.join(ls))
        if len(out) >= 720:
            break
    return out


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def job(args):
    name, text, prof = args
    return score(hunt._judge((name, text, prof))), text


def proto_run(ctx):
    vs = variants(ctx['src'], ctx['name'], 60)
    if not vs: return {'result': 'skip', 'note': 'fewer than 2 local declarations'}
    best, bsrc = score(ctx['base']), None
    for v in vs:  # sequential: parallel agents each run protorun, no pool per agent
        r = ctx['judge'](v)
        s = score(r)
        if s < best: best, bsrc = s, v
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': 'declaration order'}
    if bsrc: return {'result': 'better', 'diffs': best - 1, 'profile': ctx['profile'], 'src': bsrc, 'note': f'{len(vs)} orders'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'{len(vs)} orders, none better'}


def main():
    a = sys.argv[1:]
    def opt(k, d):
        return a[a.index(k) + 1] if k in a else d
    if len(a) < 2 or a[0].startswith('-'):
        print(__doc__); return
    name, f = a[0], a[1]
    n, j, prof = int(opt('--n', 400)), int(opt('-j', 10)), opt('--profile', None)
    raw = open(f, encoding='utf-8-sig').read()
    # the file's `/* compiler: P */` header is its profile (HoM r56 list20: without it declperm judged 1.2/sp3 files on
    # the default profile, "base 28207")
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    head, src = (raw[:m.end()], raw[m.end():]) if m else ('', raw)
    if prof is None and m:
        prof = m.group(1)
    sub = opt('--subset', None)
    # --repeat K: start each pass again from the best order so far, until a pass gains nothing, K passes or --budget
    # seconds (HoM r59 list7 func_ov112_020e6940: three passes by hand 88 -> 56 -> 43 -> 32). Technique id: decl-order.
    rep, budget, t0 = int(opt('--repeat', 1)), float(opt('--budget', 100)), time.time()
    base, best, cur = None, None, src
    # a sandboxed/background Windows shell refuses the worker processes (PermissionError WinError 5, HoM r59 d9c and
    # s1): judge in this process instead, slower but the same results
    # -j 1 or DECLPERM_INPROC=1: no worker process at all (the agents' sandboxed Bash refuses them with
    # PermissionError / BrokenPipe even at -j 1, HoM r59 b16/b17)
    pool = None
    if j > 1 and not os.environ.get('DECLPERM_INPROC'):
        try:
            pool = Pool(j, initializer=hunt._init, initargs=(True,))
        except Exception as e:
            print(f'no worker processes ({type(e).__name__} {e}): judging in this process', flush=True)
            pool = None
    elif j <= 1:
        print('-j 1: judging in this process', flush=True)
    state = {'inproc': pool is None}

    def pmap(jobs):
        if not state['inproc']:
            try:
                # a worker refused when the pool respawns it (WinError 5) makes pool.map wait forever (HoM r59 b2,
                # -j 8): wait with a deadline instead (30 s a job per worker, at least 120 s)
                return pool.map_async(job, jobs, chunksize=4).get(max(120, 30 * len(jobs) / max(1, j)))
            except Exception as e:  # OSError at start (HoM r59 s4) or the deadline
                print(f'worker processes failed ({type(e).__name__} {e}): judging in this process', flush=True)
                state['inproc'] = True
                pool.terminate()
        if not state.get('init'):
            hunt._init(True)
            state['init'] = True
        return [job(x) for x in jobs]
    try:
        for p in range(rep):
            texts = [cur] + (subset_variants(cur, name, sub.split(',')) if sub else variants(cur, name, n))
            print(len(texts) - 1, 'orders', flush=True)
            res = pmap([(name, t, prof) for t in texts])
            if base is None:
                base, best = res[0][0], res[0]
            pb = min(res, key=lambda r: r[0])
            print(f'pass {p + 1}: start {res[0][0]} best {pb[0]} ({len(res)} tried)', flush=True)
            if pb[0] >= best[0]:
                break
            best, cur = pb, pb[1]
            if best[0] == 0 or time.time() - t0 > budget:
                break
    finally:
        if pool is not None:
            pool.terminate()
    print(f'base {base} best {best[0]}', flush=True)
    if best[0] < base:
        stem, ext = os.path.splitext(f)  # NAME.cpp -> NAME.best.cpp (was NAME.c.best.c, HoM r56 list7)
        open(stem + '.best' + ext, 'w', encoding='utf-8').write(head + best[1])
        print('wrote', stem + '.best' + ext, flush=True)


if __name__ == '__main__':
    main()
    sys.stdout.flush()
    os._exit(0)
