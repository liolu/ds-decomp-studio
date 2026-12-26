"""autoperm.py - random source search on the near misses, no template to write (ARM games).

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/autoperm.py DRAFTS.json OUTDIR [--secs 45] [-j 6] [--max-dist 40] [--prof P] [--seed S] [--pad globals|all]

DRAFTS.json: [[name, distance, file], ...], with an optional 4th item: the profile of that function (else --prof). Every move is one that solved a function by hand: declaration order, one variable
split in two at an assignment (or two merged), local types, order of neighbouring statements, a temp written inline, operands
swapped, a parameter copied into a local (HoM CPSi_big_div, 2026-12-25). A move may break the meaning of the source: only byte-identical code is kept, so an exact result is right anyway.
Exact sources go to OUTDIR/NAME.ext, better ones to OUTDIR/tmp/NAME.ext; one line per function on stdout.
--pad: every start is also tried with its global (or all) struct types grown (draftmatrix.padded): with mwcc 2.0 a field of a
struct that is declared too short may alias anything, and no statement order repairs that.
Why: Valkyrie Profile, 2026-12-25 (func_02067514 was one reused variable, func_ov002_020c97b4 one declaration order).
"""
import argparse, json, math, random, re, struct, sys, time, difflib
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(1, str(Path(__file__).resolve().parent))
T = r'(?:s32|u32|int|s16|u16|s8|u8|s64|u64|BOOL)'
DECL = re.compile(r'^(\s+)((?:const |volatile |struct |unsigned )*[A-Za-z_]\w*(?: \w+)?)\s*(\**)\s*(\w+);\s*$')
FPTR = re.compile(r'^\s+[\w ]+\**\s*\(\*\w+\)\([^;]*\);\s*$')
KW = ('return', 'break', 'continue', 'goto', 'do', 'else', 'case', 'default')


def split_body(src, name):
    m = re.search(r'^[^\n;{}#]*\b%s\([^;{}]*\)\s*\{\n' % name, src, re.M)
    if not m:
        return None
    e = src.find('\n}', m.end())
    if e < 0:
        return None
    L = src[m.end():e + 1].splitlines()
    n = 0
    D = []
    while n < len(L) and (not L[n].strip() or (DECL.match(L[n]) and L[n].split()[0] not in KW) or FPTR.match(L[n])):
        if L[n].strip():
            D.append(L[n])
        n += 1
    return src[:m.end()], D, L[n:], src[e + 1:]


def is_stmt(l):
    s = l.strip()
    return s.endswith(';') and s.count('(') == s.count(')') and '{' not in s and s.split()[0].rstrip(';') not in KW and not s.startswith('}')


def ind(l):
    return len(l) - len(l.lstrip())


def m_decl(r, D, B):
    if len(D) < 2: return None
    D = D[:]; x = D.pop(r.randrange(len(D))); D.insert(r.randrange(len(D) + 1), x)
    return D, B


def m_type(r, D, B):
    c = [i for i, l in enumerate(D) if re.match(r'\s+' + T + r' \w+;', l)]
    if not c: return None
    D = D[:]; i = r.choice(c); m = re.match(r'(\s+)(\w+) (.*)', D[i])
    D[i] = m[1] + r.choice(['s32', 'u32', 's32', 'u32', 'u8', 'u16', 's16', 's8']) + ' ' + m[3]
    return D, B


def m_swap(r, D, B):
    c = [i for i in range(len(B) - 1) if B[i].strip() and B[i + 1].strip() and is_stmt(B[i]) and is_stmt(B[i + 1]) and ind(B[i]) == ind(B[i + 1])]
    if not c: return None
    B = B[:]; i = r.choice(c); B[i], B[i + 1] = B[i + 1], B[i]
    return D, B


def m_move(r, D, B):
    c = [i for i in range(len(B)) if B[i].strip() and is_stmt(B[i])]
    if not c: return None
    i = r.choice(c); a = i
    while a > 0 and B[a - 1].strip() and is_stmt(B[a - 1]) and ind(B[a - 1]) == ind(B[i]): a -= 1
    b = i
    while b + 1 < len(B) and B[b + 1].strip() and is_stmt(B[b + 1]) and ind(B[b + 1]) == ind(B[i]): b += 1
    if b - a < 2: return None
    B = B[:]; x = B.pop(i); B.insert(r.randrange(a, b + 1), x)
    return D, B


def m_split(r, D, B):
    v = {}
    for i, l in enumerate(D):
        m = DECL.match(l)
        if m: v[m[4]] = i
    c = [(i, m[1]) for i, l in enumerate(B) for m in [re.match(r'\s+(\w+) = [^=]', l)] if m and m[1] in v and is_stmt(l)]
    c = [(i, n) for i, n in c if any(re.search(r'\b%s\b' % n, x) for x in B[:i])]
    if not c or len(D) > 14: return None
    i, n = r.choice(c); k = 2
    while any(re.search(r'\b%s_%d\b' % (n, k), x) for x in D + B): k += 1
    new = '%s_%d' % (n, k); sub = lambda s: re.sub(r'(?<![.>\w])%s\b' % n, new, s)
    B = B[:]; h = B[i].index('=')
    B[i] = sub(B[i][:h]) + B[i][h:]
    block = r.random() < .5
    for j in range(i + 1, len(B)):
        if block and B[j].strip() and ind(B[j]) < ind(B[i]): break
        B[j] = sub(B[j])
    D = D[:]; D.insert(r.randrange(len(D) + 1), sub(D[v[n]]))
    return D, B


def m_merge(r, D, B):
    g = {}
    for i, l in enumerate(D):
        m = DECL.match(l)
        if m: g.setdefault((m[2], m[3]), []).append((i, m[4]))
    g = [x for x in g.values() if len(x) > 1]
    if not g: return None
    (i, a), (j, b) = r.sample(r.choice(g), 2)
    return [l for k, l in enumerate(D) if k != j], [re.sub(r'(?<![.>\w])%s\b' % b, a, l) for l in B]


def m_inline(r, D, B):
    v = {m[4]: i for i, l in enumerate(D) for m in [DECL.match(l)] if m}
    c = []
    for i, l in enumerate(B):
        m = re.match(r'\s+(\w+) = ([^=].*);$', l)
        if m and m[1] in v and is_stmt(l):
            w = r'(?<![.>\w])%s\b' % m[1]
            u = [j for j, x in enumerate(B) if j != i and re.search(w, x)]
            if len(u) == 1 and u[0] > i and len(re.findall(w, B[u[0]])) == 1: c.append((i, u[0], m[1], m[2], w))
    if not c: return None
    i, j, n, e, w = r.choice(c); B = B[:]
    B[j] = re.sub(w, lambda _: e if re.fullmatch(r'[\w.>\-\[\]]+', e) else '(' + e + ')', B[j]); del B[i]
    return [l for k, l in enumerate(D) if k != v[n]], B


def m_temp(r, D, B):
    # a field read or a small product gets its own variable just before the statement
    c = [(i, m) for i, l in enumerate(B) if l.strip() and is_stmt(l) for m in re.finditer(r'(?<![\w&*.>])\w+(?:->|\.)\w+(?:\[\w+\])?(?!\s*(?:=[^=]|\(|\+=|-=|\.|->|\[|\+\+|--|\|=|&=))', l)
         if l.find(' = ') < m.start()]
    if not c or len(D) > 14: return None
    i, m = r.choice(c); k = 1
    while any(re.search(r'\btmp%d\b' % k, x) for x in D + B): k += 1
    B = B[:]; l = B[i]; B[i] = l[:m.start()] + 'tmp%d' % k + l[m.end():]
    B.insert(i, ' ' * ind(l) + 'tmp%d = %s;' % (k, m[0]))
    D = D[:]; D.insert(r.randrange(len(D) + 1), '    s32 tmp%d;' % k)
    return D, B


def m_comm(r, D, B):
    A = r'[\w.>\-]+(?:\[\w+\])?'
    c = [(i, m) for i, l in enumerate(B) for m in re.finditer(r'(?<![\w*&)] )(?<![\w*&.\->)])(%s) (\+|\||&|\*|==|!=|<|>|<=|>=) (%s)(?![\w(\[.\-])' % (A, A), l)]
    if not c: return None
    i, m = r.choice(c); f = {'<': '>', '>': '<', '<=': '>=', '>=': '<='}.get(m[2], m[2])
    B = B[:]; B[i] = B[i][:m.start()] + '%s %s %s' % (m[3], f, m[1]) + B[i][m.end():]
    return D, B


def m_arg(r, D, B):
    # one more argument for a call (a parameter or a local that stays in its register), or one less
    c = [(i, m) for i, l in enumerate(B) for m in re.finditer(r'(func_\w+|\)|\w+\[[^\[\]]*\]\)|\w+)\(([^()]*(?:\([^()]*\)[^()]*)*)\)(?=\s*(?:;|[!=<>+\-&|]|\)))', l)
         if m[1] not in ('if', 'while', 'for', 'switch', 'sizeof') and not l[:m.start()].rstrip().endswith('*')]
    if not c: return None
    i, m = r.choice(c); a = m[2].strip(); n = 0 if not a else a.count(',') + 1
    if n and r.random() < .15: a = a.rpartition(',')[0]
    elif n < 4:
        v = [x[4] for l in D for x in [DECL.match(l)] if x] + PARAMS * 2
        if not v: return None
        a = a + (', ' if a else '') + r.choice(v)
    else: return None
    B = B[:]; B[i] = B[i][:m.start(2)] + a + B[i][m.end(2):]
    return D, B


def m_reread(r, D, B):
    # a stored value is read back from its field (v = f(); F = v; -> F = f(); v = F;), or a later use of the value reads the field
    c = []
    for i, l in enumerate(B):
        m = re.match(r'(\s+)(\S.*?) = ([^=].*);$', l)
        if not m or not is_stmt(l) or not re.search(r'->|\.|\[|M2C_FIELD|\*', m[2]) or re.search(r'\+\+|--', m[2]): continue
        x = re.sub(r'^\((?:s|u)\d+\) ', '', m[3])
        if re.fullmatch(r'\w+', x):
            for j in range(max(0, i - 3), i):
                d = re.match(r'(\s+)%s = ([^=].*);$' % x, B[j])
                if d and is_stmt(B[j]) and ind(B[j]) == ind(l): c.append(('def', i, j, m, d[2], x))
            for j in range(i + 1, min(len(B), i + 8)):
                if re.search(r'(?<![\w.>])%s\b(?! = )' % x, B[j]) and not re.match(r'\s*(case|default|goto)\b', B[j]): c.append(('use', i, j, m, None, x))
        elif len(x) > 3:
            for j in range(i + 1, min(len(B), i + 8)):
                if x in B[j]: c.append(('use', i, j, m, None, x))
    if not c: return None
    k, i, j, m, e, x = r.choice(c); B = B[:]
    if k == 'def':
        B[i] = '%s%s = %s;' % (m[1], x, m[2]) if r.random() < .6 else ''
        B[j] = '%s%s = %s;' % (m[1], m[2], e) if B[i] else '%s%s = %s = %s;' % (m[1], x, m[2], e)
        if B[i]: B.insert(j + 1, B.pop(i))
    else:
        w = r'(?<![\w.>])%s(?!\w)(?! = )' % re.escape(x); n = len(re.findall(w, B[j]))
        if not n: return None
        q = r.randrange(n); t = iter(range(n)); B[j] = re.sub(w, lambda z: m[2] if next(t) == q else z[0], B[j])
    return D, B


def m_set(r, D, B):
    # 2 to 4 neighbouring stores go through temps, all loaded first (often in reverse order): what an inline Set(x, y, z) gives
    S = [bool(l.strip()) and is_stmt(l) and bool(re.match(r'\s+(?!\w+ = )\S.*? = [^=].*;$', l)) for l in B]; c = []
    for i in range(len(B)):
        for n in (2, 3, 4):
            if i + n <= len(B) and all(S[i:i + n]) and len({ind(l) for l in B[i:i + n]}) == 1: c.append((i, n))
    if not c or len(D) > 14: return None
    i, n = r.choice(c); k = 1
    while any(re.search(r'\bset%d\b' % k, x) for x in D + B): k += 1
    G = []; H = []; N = []
    for l in B[i:i + n]:
        a, _, b = l.strip().partition(' = '); t = 'set%d' % k; k += 1
        G.append(' ' * ind(l) + '%s = %s' % (t, b)); H.append(' ' * ind(l) + '%s = %s;' % (a, t)); N.append('    s32 %s;' % t)
    if r.random() < .6: G.reverse()
    if r.random() < .5: N.reverse()
    B = B[:i] + G + H + B[i + n:]; q = r.randrange(len(D) + 1)
    return D[:q] + N + D[q:], B


def m_param(r, D, B):
    # a parameter is copied into a local, used from there on: it then gets its register like a local, not like an argument
    c = [n for n in PARAMS if n in PTYPES and any(re.search(r'(?<![.>\w])%s\b' % n, l) for l in B)]
    if not c or len(D) > 16: return None
    n = r.choice(c); k = 1
    while any(re.search(r'\b%s_c%d\b' % (n, k), x) for x in D + B): k += 1
    new = '%s_c%d' % (n, k); T0 = [i for i in range(len(B)) if B[i].strip() and is_stmt(B[i]) and ind(B[i]) == 4][:6]
    i = r.choice([0, 0] + T0) if T0 else 0
    B = B[:i] + ['    %s = %s;' % (new, n)] + [re.sub(r'(?<![.>\w])%s\b' % n, new, l) for l in B[i:]]
    D = D[:]; D.insert(r.randrange(len(D) + 1), '    %s%s;' % (PTYPES[n], new))
    return D, B


def loose(src, name):
    # C only: prototypes without parameter lists, and the function itself with 4 parameters
    src = re.sub(r'^((?:extern )?[A-Za-z_][\w ]*[ *]+\**)(\w+)\([^()]*\);', r'\1\2();', src, flags=re.M)
    src = re.sub(r'\(\*\)\((?!\))[^()]*\)', '(*)()', src)
    def f(m):
        a = [x.strip() for x in m[2].split(',') if x.strip() not in ('', 'void')]
        while len(a) < 4: a.append('s32 extra%d' % len(a))
        return m[1] + '(' + ', '.join(a) + ')' + m[3]
    return re.sub(r'^([^\n;{}#]*\b%s)\(([^;{}()]*)\)(\s*\{\n)' % name, f, src, count=1, flags=re.M)


PARAMS = []
PTYPES = {}
PAD = ''
SEED = ''  # --seed: another run, other random choices
MOVES = [(m_reread, 4), (m_set, 1), (m_arg, 5), (m_decl, 6), (m_type, 2), (m_swap, 3), (m_move, 2), (m_split, 3), (m_merge, 2), (m_inline, 2), (m_temp, 1), (m_comm, 2), (m_param, 2)]
PER = 24  # variants of one compiler call
BAG = [f for f, w in MOVES for _ in range(w)]


def work(a):
    global SEED, PAD
    name, files, secs, prof, out, SEED, PAD = a
    import workbench as wb
    pc = wb.pc
    try:
        wb.select_module(name); fn = wb.function(name); size = fn['size']; target = pc.target_bytes(fn['addr'], size)
    except BaseException as e:
        return name, None, None, 0, repr(e)[:80]

    sig = re.compile(r'\b%s(?=\([^;{}]*\)\s*\{\n)' % name)

    def one(obj, nm):
        c = pc.compiled_function(obj, nm)
        if c is None: return 9999
        br = pc.branch_relocs(obj, nm); bad, n = pc.compare(target, c, br)
        if bad and len(c) == size:
            c = wb.resolve_same_module_abs32(obj, nm, c); bad, n = pc.compare(target, c, br)
        if len(c) == size: return bad
        t = struct.unpack('<%dI' % (size // 4), target); d = struct.unpack('<%dI' % (len(c) // 4), c)
        return 40 + len(t) + len(d) - 2 * sum(b.size for b in difflib.SequenceMatcher(None, t, d, False).get_matching_blocks())

    def bulk(L):
        # all variants in one file, one compiler call; a variant that does not compile is found by halves
        if not L: return []
        pre, _, _ = split_head(L[0]); x = []
        for k, q in enumerate(L):
            a, f, t = split_head(q); x.append(sig.sub('%s__%d' % (name, k), f, count=1))
        ob, msg, obj, tmp = wb.compile_one(pre + '\n'.join(x) + t, prof)
        try:
            if ob is not None:
                R = []
                for k in range(len(L)):
                    try: R.append(one(obj, '%s__%d' % (name, k)))
                    except BaseException: R.append(9999)
                return R
        finally:
            tmp.cleanup()
        if len(L) == 1: return [9999]
        return bulk(L[:len(L) // 2]) + bulk(L[len(L) // 2:])

    def split_head(q):
        m = re.search(r'^[^\n;{}#]*\b%s\([^;{}]*\)\s*\{\n' % name, q, re.M); e = q.find('\n}', m.end()) + 3
        return q[:m.start()], q[m.start():e], q[e:]
    score = lambda q: bulk([q])[0]
    r = random.Random(name + SEED); S = []
    X = []
    for f in files:
        q = re.sub(r'/\* thunkobj:.*?\*/\n', '', Path(f).read_text(encoding='utf-8', errors='replace')); X.append((q, f))
        if PAD:
            import draftmatrix
            g = draftmatrix.padded(q, PAD)
            if g != q: X[-1] = (g, f)
        if f.endswith('.c') and not PAD: X.append((loose(q, name), f))
    for q, f in X:
        p = split_body(q, name)
        if p:
            h, D, B, t = p; J = lambda D, B, h=h, t=t: h + '\n'.join(D) + ('\n\n' if D else '') + '\n'.join(B) + '\n' + t
            sg = h[h.rindex(name):].split('(', 1)[1].rsplit(')', 1)[0]
            S.append([score(J(D, B)), D, B, J, Path(f).suffix, re.findall(r'(\w+)\s*(?=,|$)', sg), {m[2]: m[1] for q1 in sg.split(',') for m in [re.fullmatch(r'\s*([\w ]+?[ *]+)(\w+)\s*', q1)] if m}])
    S = [x for x in S if x[0] < 9999]
    if not S: return name, None, None, 0, 'no usable draft'
    first = min(x[0] for x in S); best = min(S, key=lambda x: x[0])[:]; tries = 0; seen = set(); t0 = time.time(); share = secs / len(S)
    for s in S:
        cur = s[:]; t1 = time.time(); stale = 0; PARAMS[:] = [x for x in s[5] if x != 'void']; PTYPES.clear(); PTYPES.update(s[6])
        while time.time() - t1 < share and best[0]:
            G = []; Q = []
            for _ in range(PER * 4):
                if len(Q) >= PER: break
                D, B = cur[1], cur[2]
                for _ in range(r.choice((1, 1, 1, 2, 2, 3, 4))):
                    x = r.choice(BAG)(r, D, B)
                    if x: D, B = x
                src = cur[3](D, B); k = hash(src)
                if k not in seen: seen.add(k); G.append((D, B)); Q.append(src)
            if not Q:
                cur = s[:]; stale = 0
                continue
            R = bulk(Q); tries += len(Q); i = min(range(len(R)), key=lambda i: (R[i], r.random())); d = R[i]; stale += 1
            if d < best[0]: best = [d, *G[i], cur[3], cur[4]]; stale = 0
            if d <= cur[0] or (d < 9999 and r.random() < math.exp((cur[0] - d) / 1.5) * .5): cur = [d, *G[i], cur[3], cur[4]]
            if stale > 12: cur = (best if best[3] is cur[3] and r.random() < .7 else s)[:]; stale = 0
    O = Path(out)
    if best[0] < first:
        (O / 'tmp').mkdir(parents=True, exist_ok=True)
        (O / ('' if best[0] == 0 else 'tmp') / (name + best[4])).write_text(best[3](best[1], best[2]), encoding='utf-8', newline='\n')
    return name, first, best[0], tries, ''


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('drafts'); ap.add_argument('out'); ap.add_argument('--secs', type=float, default=45)
    ap.add_argument('-j', type=int, default=6); ap.add_argument('--max-dist', type=int, default=40); ap.add_argument('--prof', default='2.0/sp2p2'); ap.add_argument('--only', default=''); ap.add_argument('--seed', default=''); ap.add_argument('--pad', default='', choices=['', 'globals', 'all'])
    a = ap.parse_args(); F = {}; pf = {}
    import hunt
    done = hunt.matched_names(); only = set(a.only.split(',')) - {''}
    for n, d, f, *p in sorted(json.load(open(a.drafts)), key=lambda x: x[1]):
        if p and p[0] and n not in pf: pf[n] = p[0]
        if n not in done and d <= a.max_dist and (not only or n in only) and Path(f).exists() and len(F.setdefault(n, [])) < 3: F[n].append(f)
    J = [(n, f, a.secs, pf.get(n, a.prof), a.out, a.seed, a.pad) for n, f in F.items()]; ex = 0; bt = 0
    print(len(J), 'functions', flush=True)
    with Pool(a.j, maxtasksperchild=4) as P:
        for n, s, b, t, e in P.imap_unordered(work, J):
            ex += b == 0; bt += b is not None and b < s
            print(n, e or f'{s} -> {b} ({t} tries)' + (' EXACT' if b == 0 else ''), flush=True)
    print('exact', ex, 'better', bt)
