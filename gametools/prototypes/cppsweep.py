"""cppsweep.py SRC_DIR [OUT_DIR] : m2c drafts with indirect calls -> real C++ virtual calls, judged in bulk.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/cppsweep.py build/hunt/vsdrafts            # convert + judge
    python ../../../../studio/gametools/prototypes/cppsweep.py build/hunt/cpp --judge-only    # judge .c files of a folder

Successor of cppvcall.py, which only knew M2C_FIELD(M2C_FIELD(X, void **, OFF), ...). Also: `*X`, `&spN`, a vtable held
in a local (`this` = first argument, or the pointer the local was loaded from), stack objects sized from the offsets of
their neighbours, and the casts C++ wants (assignments, returns).
Rules for every draft (--all: also those without a virtual call): helper calls -> `/`, `%`, float arithmetic; `X op= Y`;
arguments m2c left out because they were already in their register (arity = matched source, else the asm of the callee:
the best rule, 52 of 224 drafts closer). The last two are kept only when they lower the score. Exact drafts: OUT/match/NAME.c + OUT/results.json.
Origin: Harvest Moon DS, 2026-12-23.
"""
import argparse, json, re, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import versionsweep as vs  # noqa: E402
from cppvcall import balanced, split_args  # noqa: E402
am, pc = vs.am, vs.pc
CPP = '-Cpp_exceptions off'
pc.BASE_FLAGS = pc.BASE_FLAGS.replace('-lang=c', '-lang=c++')  # a second -lang is ignored
assert '-lang=c++' in pc.BASE_FLAGS
PROFS = ['', '-O4,s', '-O2,p', '-flag no-opt_common_subs', '-flag no-opt_propagation']
FN = re.compile(r'^(.*?)\s*\(\*\*\)\((.*)\)$', re.S)


def find_def(src, var, pos):
    """The pointer whose vtable `var` holds: last `var = M2C_FIELD(P, T **, OFF);` / `var = *P;` before pos."""
    for m in reversed(list(re.finditer(rf'\b{re.escape(var)} = ([^;=]+);', src[:pos]))):
        e = m[1].strip()
        if e.startswith('M2C_FIELD(') and balanced(e, 9) == len(e):
            a = split_args(e[10:-1])
            return f'(s8 *)({a[0]}) + {a[2]}' if len(a) == 3 else None
        d = re.fullmatch(r'\*(.+)', e)
        return d[1] if d else None
    return None


def this_of(src, base, args, sig, pos):
    """-> (this expression, args left)"""
    first = sig[0] if sig else ''
    if base.startswith('M2C_FIELD(') and balanced(base, 9) == len(base):
        a = split_args(base[10:-1])
        if len(a) == 3:
            t = a[0] if int(a[2], 0) == 0 else f'(s8 *)({a[0]}) + {a[2]}'
            return t, args[1:] if first.endswith('*') and len(args) else args
    if base.startswith('*'):
        return base[1:], args[1:] if first.endswith('*') and len(args) else args
    if re.fullmatch(r'sp[0-9A-F]+', base):
        return '&' + base, args[1:] if args and args[0] == '&' + base else args
    if first.endswith('**') and args:
        return args[0], args[1:]
    t = find_def(src, base, pos) if re.fullmatch(r'\w+', base) else None
    return (t, args[1:] if args and args[0] == t else args) if t else (None, args)


def vcalls(src):
    """Rewrite innermost first until nothing changes. -> source, {slot-class text}"""
    classes, n = [], 0
    while True:
        done = True
        for m in reversed(list(re.finditer(r'M2C_FIELD\(', src))):
            end = balanced(src, m.end() - 1)
            if end < 0 or src[end:end + 1] != '(':
                continue
            a = split_args(src[m.end():end - 1])
            f = FN.match(a[1]) if len(a) == 3 else None
            if not f or int(a[2], 0) % 4:
                continue
            ce = balanced(src, end)
            args = split_args(src[end + 1:ce - 1])
            this, rest = this_of(src, a[0], args, split_args(f[2]), m.start())
            if this is None:
                continue
            k = int(a[2], 0) // 4
            ret = f[1].replace('M2C_UNK', 's32')
            used = re.match(r'\s*;', src[ce:]) and re.search(r'[;{}]\s*$', src[:m.start()])
            if used and ret == 's32':
                ret = 'void'
            classes.append(f'struct VC{n} {{\n' + ''.join(f'    virtual void d{i}();\n' for i in range(k))
                           + f'    virtual {ret} v({", ".join("s32" for _ in rest)});\n}};\n')
            call = f'((VC{n} *) ({this}))->v({", ".join("(s32) (" + x + ")" for x in rest)})'
            src = src[:m.start()] + call + src[ce:]
            n += 1
            done = False
            break
        if done:
            return src, classes


def stack_objects(src, frame):
    """`&spN` of a scalar -> an array that reaches the next known offset."""
    decl = {}
    for m in re.finditer(r'^    ([\w ]+?\**)\s*\b(sp([0-9A-F]+));\n', src, re.M):
        decl.setdefault(m[2], (int(m[3], 16), m[1].strip()))
    taken = {v for v in decl if re.search(rf'&{v}\b', src)}
    offs = sorted(o for o, _ in decl.values())
    # a value stored next to an address-taken object, never read alone, belongs to it
    inside = set()
    for v in taken:
        o = decl[v][0]
        for w, (ow, _) in decl.items():
            if w not in taken and o < ow:
                nxt = min([decl[t][0] for t in taken if decl[t][0] > o] + [frame])
                if ow < nxt and len(re.findall(rf'\b{w}\b', src)) <= 3:
                    inside.add((w, v, ow - o))
    gone = {w for w, _, _ in inside}
    for w, v, d in inside:
        t = decl[w][1].replace('M2C_UNK', 's32')
        src = re.sub(rf'^    [\w ]+?\**\s*\b{w};\n', '', src, flags=re.M)
        src = re.sub(rf'(?<!&)\b{w}\b', f'M2C_FIELD(&{v}, {t} *, {d})', src)
    for v in taken - gone:
        o, t = decl[v]
        nxt = min([x for w, (x, _) in decl.items() if x > o and w not in gone] + [frame])
        size = max(4, nxt - o)
        src = re.sub(rf'^    [\w ]+?\**\s*\b{v};\n', '\0', src, flags=re.M)
        src = src.replace('\0', f'    s32 {v}[{(size + 3) // 4}];\n', 1).replace('\0', '')
        src = re.sub(rf'&{v}\b', '\1', src)
        ty = t.replace('M2C_UNK', 's32')
        src = re.sub(rf'(?<![\w])({v})\b(?!\[\d+\];)', f'(*({ty} *) {v})', src).replace('\1', v)
    return src


def casts(src, name):
    """C++ has no implicit pointer conversions."""
    types = {}
    for m in re.finditer(r'^    (\w[\w ]*?) *(\**) *\b(\w+);$', src, re.M):
        if m[1].split()[0] not in ('return', 'goto', 'extern'):
            types[m[3]] = f'{m[1]} {m[2]}'.strip()
    h = re.search(rf'^([\w ]+?)\s*(\**)\s*{name}\((.*?)\) \{{', src, re.M)
    if not h:
        return src
    ret = f'{h[1]} {h[2]}'.strip()
    for p in split_args(h[3]):
        m = re.fullmatch(r'([\w ]+?)\s*(\**)\s*(\w+)', p)
        if m:
            types[m[3]] = f'{m[1]} {m[2]}'.strip()
    out = []
    for l in src.split('\n'):
        m = re.match(r'^(\s+)(\w+) = (.*);$', l)
        if m and m[2] in types:
            l = f'{m[1]}{m[2]} = ({types[m[2]]}) ({m[3]});'
        m = re.match(r'^(\s+)return (.+);$', l)
        if m and ret != 'void':
            l = f'{m[1]}return ({ret}) ({m[2]});'
        m = re.match(r'^(\s+)(M2C_FIELD\()', l)
        if m:
            e = balanced(l, m.end() - 1)
            a = split_args(l[m.end():e - 1]) if e > 0 else []
            if len(a) == 3 and l[e:e + 3] == ' = ' and a[1].endswith('*'):
                l = f'{l[:e]} = ({a[1][:-1].strip()}) ({l[e + 3:].rstrip(";")});'
        # arithmetic on void * / vtable pointers counts bytes
        out.append(l)
    src = '\n'.join(out)
    for v, t in types.items():
        if re.fullmatch(r'void \*+', t):
            src = re.sub(rf'(?<![\w&*.])({v})(?= [+-] )', r'(s8 *) \1', src)
    return src


def call_args(src, i):
    """(args, end) of the call whose `(` is at src[i]."""
    e = balanced(src, i)
    return (split_args(src[i + 1:e - 1]), e) if e > 0 else (None, i)


def divisions(src, s32div, u32div):
    """Multiplications by a magic number and calls to the division helpers -> `/` and `%`."""
    i = 0
    while (m := re.compile(r'(?:\(u32\) )?MULTU_HI\(').search(src, i)):
        a, e = call_args(src, m.end() - 1)
        i = m.end()
        if a and len(a) == 2 and re.match(r'0x|\d', a[0]):
            a.reverse()
        if not a or len(a) != 2 or not re.fullmatch(r'0x\w+|\d+', a[1].rstrip('U')):
            continue
        mul = int(a[1].rstrip('U'), 0)
        # x / D == mulhi(x, mul) >> sh; m2c may have merged the shift with what follows (`/ 61440) >> 4` = >> 15 / 30)
        sh = next((s for s in range(24) if abs((q := 2 ** (32 + s) / mul) - round(q)) < 2e-6 * q), None)
        if sh is None:
            continue
        x, tail = f'(u32) ({a[0]}) / {round(2 ** (32 + sh) / mul)}U', src[e:]
        s = re.match(r' >> (\w+)', tail)
        k = re.match(r' / (\d+)U?\b', tail)
        k2 = re.match(r' / (\d+)U?\) >> (\w+)', tail)
        if s and int(s[1], 0) >= sh:
            n = int(s[1], 0) - sh
            new, cut = f'({x})' if not n else f'(({x}) >> {n})', s.end()
        elif k2 and (int(k2[1]) << int(k2[2], 0)) % (1 << sh) == 0:
            new, cut = f'({x}) / {(int(k2[1]) << int(k2[2], 0)) >> sh}U)', k2.end()
        elif k and int(k[1]) % (1 << sh) == 0:
            new, cut = f'({x}) / {int(k[1]) >> sh}U', k.end()
        elif sh == 0:
            new, cut = f'({x})', 0
        else:
            continue
        src = src[:m.start()] + new + tail[cut:]
    for f, ty in ((s32div, 's32'), (u32div, 'u32')):
        for pat, op in ((rf'SECOND_REG\({f}\(', '%'), (rf'\b{f}\(', '/')):
            i = 0
            while f and (m := re.compile(pat).search(src, i)):
                a, e = call_args(src, m.end() - 1)
                i = m.end()
                if not a or len(a) != 2 or re.match(r';\s*(/\*|\n\w)', src[e:]) and src[:m.start()].rsplit('\n', 1)[-1][:1].isalnum():
                    continue  # the prototype
                src = f'{src[:m.start()]}(({ty}) ({a[0]}) {op} ({ty}) ({a[1]})){src[e + (op == "%"):]}'
    return src


def modulo(src):
    """`q - N * (q / N)` -> `q % N`, also when m2c split q (`(x / 375 >> 2) - 24 * (x / 375 / 96)` = x / 1500 % 24)."""
    num = r'(0x[0-9A-F]+|\d+)'
    i = 0
    while (m := re.compile(rf'\((?=\()').search(src, i)):
        i = m.start() + 1
        e = balanced(src, m.start())
        s = src[m.start() + 1:e - 1] if e > 0 else ''
        if len(s) > 600:
            continue
        a = balanced(s, 0) if s.startswith('(') else -1
        k = re.match(rf' - \({num} \* ', s[a:]) if a > 0 else None
        if not k:
            continue
        n = int(k[1], 0)
        flat = lambda x: re.sub(r'\(u32\) ?|[() ]|(?<=\d)U', '', x)
        l, r = flat(s[:a]), flat(s[a + k.end():])
        x = re.match(r'^(.*?)((?:/\d+)*)((?:>>\w+)?)$', l)
        y = re.match(r'^(.*?)((?:/\d+)*)((?:>>\w+)?)$', r)
        def total(g):
            d = 1
            for v in re.findall(r'\d+', g[2]):
                d *= int(v)
            return d << (int(g[3][2:], 0) if g[3] else 0)
        if x and y and x[1] == y[1] and total(y) == n * total(x) and re.fullmatch(r'\w+', x[1]):
            d = total(x)
            q = f'(u32) {x[1]} / {d}U' if d > 1 else f'(u32) {x[1]}'
            src = f'{src[:m.start()]}({q} % {n}U){src[e:]}'
    return src


FOP = {'_fmul': '*', '_fdiv': '/', '_fadd': '+', '_fsub': '-'}


def floats(src, name):
    """Calls of the soft-float helpers -> float arithmetic."""
    import struct
    def val(x):
        x = x.strip()
        if re.fullmatch(r'0x[0-9A-F]{7,8}|0', x):
            return repr(struct.unpack('<f', struct.pack('<I', int(x, 0)))[0]) + 'f'
        return x
    proto = r'^(?:extern )?[\w ]+\**\s*_f\w+\([^\n]*;[^\n]*\n'
    if not re.search(r'\b_f(?:mul|div|add|sub|flt|fltu|fix|fixu)\(', src):
        return src
    src = re.sub(proto, '', src, flags=re.M)
    n = 0
    while (m := re.search(r'\b_f(mul|div|add|sub|flt|fltu|fix|fixu)\(', src)) and n < 200:
        n += 1
        a, e = call_args(src, m.end() - 1)
        f = '_f' + m[1]
        if f in FOP and a and len(a) == 2:
            new = f'(f32) ({val(a[0])} {FOP[f]} {val(a[1])})'
        elif a and len(a) == 1:
            new = {'_fflt': '(f32) (s32) ', '_ffltu': '(f32) (u32) ', '_ffix': '(s32) ', '_ffixu': '(u32) '}[f] + f'({a[0]})'
        else:
            return src
        src = src[:m.start()] + f'({new})' + src[e:]
    for v in set(re.findall(r'^\s+(\w+) = \(\(f32\)', src, re.M)):
        src = re.sub(rf'^    [su]32 {v};$', f'    f32 {v};', src, flags=re.M)
    return src


def helpers():
    """The division helpers, when symbols.txt names them. Under another name `/` and `%` cannot link."""
    text = (am.ROOT / 'config').glob('*/arm9/symbols.txt')
    have = {l.split(' ', 1)[0] for f in text for l in f.read_text(encoding='utf-8').split('\n')}
    names = ['_s32_div_f', '_u32_div_f']
    if missing := [n for n in names if n not in have]:
        print(f'not named in symbols.txt: {missing}: divisions stay calls; name them first', flush=True)
    return names


DIV = None
ALL = False


def compound(src):
    """`X = (T) (X op Y);` -> `X op= Y;` (mwcc evaluates the two sides in another order)."""
    out = []
    for l in src.split('\n'):
        m = re.match(r'^(\s+)(.+?) = (.*);$', l)
        if m:
            e = m[3]
            while (c := re.match(r'(?:\((?:[su]\d+|s8 \*+|M2C_UNK \*)\) ?)?\(', e)) and balanced(e, c.end() - 1) == len(e):
                e = e[c.end():-1]  # (T) (...) around the whole right side
            r = re.match(re.escape(m[2]) + r' ([-+*|&^]|<<|>>) (.*)$', e)
            if r:
                l = f'{m[1]}{m[2]} {r[1]}= {r[2]};'
        out.append(l)
    return '\n'.join(out)


def strides(src):
    """`s8 **v; ... v += 0xCC` counts bytes in m2c."""
    for v in set(re.findall(r'^    s8 \*\*+(\w+);$', src, re.M)):
        if re.search(rf'\b{v} [-+]= ', src) and not re.search(rf'(?<!\*)\*{v}\b', src):
            src = re.sub(rf'^    s8 \*\*+{v};$', f'    s8 *{v};', src, flags=re.M)
            src = re.sub(rf'\b{v} = \(s8 \*\*+\)', f'{v} = (s8 *)', src)
    return re.sub(r'^(\s+)\*\(s32 \*\) (.*) = M2C_FIELD\((\w+), (s16|u16|s8|u8) \*, (\w+)\);$',
                  r'\1*(\4 *) \2 = M2C_FIELD(\3, \4 *, \5);', src, flags=re.M)


ARITY = {}


def arity(name):
    """How many of r0-r3 the function takes: its matched source, else the registers its asm reads before writing them."""
    if not ARITY:
        for f in [*am.ROOT.glob('src/**/*.c'), *am.ROOT.glob('src/**/*.cpp')]:
            m = re.search(rf'^[\w ]+[ *]{f.stem}\(([^)]*)\)\s*\{{', f.read_text(encoding='utf-8', errors='replace'), re.M)
            if m:
                ARITY[f.stem] = 0 if m[1].strip() in ('', 'void') else m[1].count(',') + 1
    if name not in ARITY:
        seen, need = set(), 0
        for l in (am.function_asm(name) or '').split('\n')[1:]:
            w = l.strip().split(' ', 1)
            if len(w) < 2:
                continue
            if w[0].startswith('push'):
                continue
            store = w[0].startswith(('str', 'cmp', 'cmn', 'tst', 'teq', 'stm'))
            ops = w[1].split(',', 1)
            read = w[1] if store else ops[1] if len(ops) > 1 else ''
            for r in map(int, re.findall(r'\br([0-3])\b', read)):
                if r not in seen:
                    need = max(need, r + 1)
            if w[0].startswith(('b', 'pop')) and not w[0].startswith('bic'):
                break
            d = re.fullmatch(r'r([0-3])', ops[0].strip())
            if d and not store:
                seen.add(int(d[1]))
        ARITY[name] = need
    return ARITY[name]


def passthrough(name, src):
    """m2c leaves out an argument that is already in its register: `f()` -> `f(arg0, arg1)`, up to the callee's arity."""
    h = re.search(rf'^([\w ]+\**\s*{name})\((.*?)\) \{{', src, re.M)
    if not h:
        return src
    par = [] if h[2].strip() in ('', 'void') else split_args(h[2])
    if any(not re.search(rf'\barg{i}$', x) for i, x in enumerate(par)):
        return src
    top, i = len(par), h.end()
    while (m := re.compile(r'\b(func_\w+|_\w+)\(').search(src, i)):
        i = m.end()
        a, e = call_args(src, m.end() - 1)
        n = min(arity(m[1]), 4)
        if a is None or len(a) >= n:
            continue
        a += [f'arg{k}' for k in range(len(a), n)]
        top = max(top, n)
        src = f'{src[:m.end()]}{", ".join(a)}{src[e - 1:]}'
    par += [f's32 arg{k}' for k in range(len(par), top)]
    return src[:h.start()] + f'{h[1]}({", ".join(par)}) {{' + src[h.end():]


def convert(name, src, frame):
    global DIV
    DIV = DIV or helpers()
    before = src
    src = floats(modulo(divisions(src, *DIV)), name)
    src, classes = vcalls(src)
    if not classes and src == before and not ALL:
        return None
    # one slot declared twice (`M2C_UNK sp4; void *sp4;`): keep the typed one
    for v in set(re.findall(r'^    M2C_UNK (sp[0-9A-F]+);$', src, re.M)):
        if len(re.findall(rf'^    [\w ]+?\**\s*\b{v};$', src, re.M)) > 1:
            src = src.replace(f'    M2C_UNK {v};\n', '', 1)
    src = src.replace('void *', 's8 *')
    src = casts(stack_objects(src, frame), name)
    src = strides(src)
    src = re.sub(r'/\* .*? \*/', '', src)
    src = re.sub(r'(?<=[=(,!&|+-] )\*\((?=\w+ \+ \()|(?<=[(\t])\*\((?=\w+ \+ \()|^(\s+)\*\((?=\(|\w+ \+ \()', lambda m: (m[1] or '') + '*(s32 *) (', src, flags=re.M)
    head, rest = src.split('\n', 1)
    # prototypes: `f()` means no argument in C++
    rest = re.sub(r'^((?:extern )?(?=\w)[\w ]+?\**\s*\w+)\([^;{\n]*\)\s*;', r'\1(...);', rest, flags=re.M)
    rest = re.sub(r'^extern ([\w ]+?)(\**)\s*(\w+);', r'extern \1\2 \3;', rest, flags=re.M)
    return f'{head}\n{"".join(classes)}extern "C" {{\n{rest.strip()}\n}}\n'  # C++ also without a virtual call: one flag set


def frame_size(name):
    m = re.search(r'^\s+sub sp, sp, #(\w+)', am.function_asm(name) or '', re.M)
    return int(m[1], 0) if m else 0


def compile_one(it, prof):
    """(diffs, errors) of one draft: one call per file, a draft that does not compile must not cost the others."""
    name, size, addr, src = it
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / 'f.cpp').write_text(src, encoding='utf-8')
        r = am.run_limited(f'"{am.MWCC_ROOT / prof[0] / "mwccarm.exe"}" -O4,p {pc.BASE_FLAGS} {prof[1]} '
                           f'-i "{am.ROOT / "include"}" -c f.cpp -o f.o', cwd=Path(t), shell=True, timeout=12)
        o = Path(t) / 'f.o'
        c = pc.compiled_function(o, name) if o.exists() else None
        if c is None:
            return 99999, (r.stdout or '') + (r.stderr or '')
        if len(c) != size:
            return 1000 + abs(len(c) - size), ''
        return pc.compare(pc.target_bytes(addr, size), c, pc.branch_relocs(o, name))[0], ''


def judge(items, jobs=10):
    from concurrent.futures import ThreadPoolExecutor
    profs = [(am.COMPILERS[0][0], f'{p} {CPP}'.strip()) for p in PROFS]
    best, errs = {}, {}
    with ThreadPoolExecutor(jobs) as ex:
        for it, (d, e) in zip(items, ex.map(lambda x: compile_one(x, profs[0]), items)):
            best[it[0]] = (d, 0)
            if d == 99999:
                errs[it[0]] = e
        jobl = [(it, k) for it in items if 0 < best[it[0]][0] < 99999 for k in range(1, len(profs))]
        for (it, k), (d, _) in zip(jobl, ex.map(lambda x: compile_one(x[0], profs[x[1]]), jobl)):
            best[it[0]] = min(best[it[0]], (d, k))
    return best, profs, errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src'); ap.add_argument('out', nargs='?', default='build/hunt/cpp')
    ap.add_argument('--judge-only', action='store_true')
    ap.add_argument('--all', action='store_true', help='every draft, also without a virtual call or a division'); ap.add_argument('--errors', type=int, default=0)
    a = ap.parse_args()
    global ALL
    ALL = a.all
    out = Path(a.out); (out / 'match').mkdir(parents=True, exist_ok=True)
    cand = {f[0]: f for f in am.candidates()}
    items = []
    for f in sorted(Path(a.src).glob('*.c')):
        if f.stem not in cand:
            continue
        t = f.read_text(encoding='utf-8')
        if not a.judge_only:
            t = convert(f.stem, t, frame_size(f.stem))
            if not t:
                continue
            (out / f.name).write_text(t, encoding='utf-8', newline='\n')
        items.append((*cand[f.stem], t))
    best, profs, errs = judge(items)
    for label, f in (('compound assignment', lambda n, s: compound(s)), ('pass-through arguments', passthrough)):
        second = [(*it[:3], c) for it in items if 0 < best[it[0]][0] < 99999 and (c := f(it[0], it[3])) != it[3]]
        b2, _, _ = judge(second)
        won = {it[0]: it for it in second if b2[it[0]] < best[it[0]]}
        print(f'{label}: {len(second)} tried, {len(won)} closer, {sum(b2[n][0] == 0 for n in won)} exact', flush=True)
        for n, it in won.items():
            best[n] = b2[n]
            (out / f'{n}.c').write_text(it[3], encoding='utf-8', newline='\n')
        items = [won.get(it[0], it) for it in items]
    res = {}
    for n, size, addr, t in items:
        d, k = best[n]
        prof = f'{profs[k][0]} {PROFS[k]}'.strip()
        res[n] = {'size': size, 'diffs': d, 'profile': prof}
        if d == 0:
            mark = '' if not PROFS[k] else f'{am.MARKER}{prof} */\n'
            (out / 'match' / f'{n}.c').write_text(mark + t, encoding='utf-8', newline='\n')
    (out / 'results.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    nc = [n for n, r in res.items() if r['diffs'] == 99999]
    print(f"{len(items)} drafts, {len(nc)} do not compile, {sum(1000 <= r['diffs'] < 99999 for r in res.values())} other size, "
          f"{sum(0 < r['diffs'] < 1000 for r in res.values())} near, {sum(r['diffs'] == 0 for r in res.values())} EXACT")
    for n, r in sorted(res.items(), key=lambda x: x[1]['diffs'])[:40]:
        print(' ', n, r)
    if a.errors:
        import collections
        c, ex = collections.Counter(), {}
        for n in nc[:a.errors]:
            e = errs[n]
            ls = [x.strip('# \t') for x in e.split('\n')]
            key = next((x for x in ls if re.search(r'illegal|undefined|expected|cannot|not |redefin|declar', x)), e[-200:])
            key = re.sub(r"\b\w*_?0?2\w{6}\b", 'X', key); c[key] += 1; ex.setdefault(key, (n, e[:500]))
        for k, x in c.most_common(12):
            print(x, k, '\n     ', ex[k][0], ex[k][1].replace('\n', '\n      '))


if __name__ == '__main__':
    main()
