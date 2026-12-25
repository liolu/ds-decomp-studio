"""shapes_cpp.py - source shapes of C++ games compiled for ARM, read from the assembly of the target: variants(src, asm).

Used by beamsweep.py next to shapes.py. Where shapes.py tries every width or type, these rules read the right one in the
asm (Valkyrie Profile 2026-12-25, 1068 drafts: 185 with an untyped table read, 166 with an indirect call left in C):
- widths:   `*((M2C_UNK *)((s8 *)&data + (i * 2)))` = `((u16 *) &data)[i]`, the width of the load that uses `data`
- ret64:    r1 written before the return = the function returns 64 bits (with its variables, fields and callees)
- this_twice: `((VC0 *) p)->v(p, x)` = `->v(x)`; fewer_v: a virtual call with fewer arguments
- stack_params: the 5th and later parameters take the width of their load from the stack
- at_index: `(p + (i << 7))` in a loop = an inline or an array element (mwcc then keeps `add r0, p, i, lsl #7`)
- while_goto: `loop: if (c) { ...; goto loop; }` = `while (c) { ... }`
- (an indirect call through a vtable left in C = a C++ virtual call: beamsweep.py, through cppsweep.convert)
- typed_extern: `extern u16 data[]` (and const) instead of a cast of its address; getter: `if (i == 0) v = NULL; else v = p[i - 1];`
  = an inline getter; returned_var, param_reuse, bit_chain (bitfield stores one after the other), wide_fields
- together: the sure ones all at once
"""
import itertools
import re

from shapes import SIZES, balanced, split_args

LOAD = {'ldrsh': 's16', 'ldrh': 'u16', 'ldrsb': 's8', 'ldrb': 'u8', 'ldr': 's32'}
CC = r'(?:eq|ne|lt|gt|le|ge|hi|ls|lo|hs|cc|cs|mi|pl)?'
OP = re.compile(rf'^\s*(ldrsh|ldrh|ldrsb|ldrb|ldr){CC} (\w+), \[(\w+)(?:, (\w+))?')
UNTYPED = r'(?:M2C_UNK|s32)'


def symbol_loads(asm):
    """{data symbol: [types of the loads through it]}"""
    pool = dict(re.findall(r'^(\.L\w+): \.word (\w+)', asm, re.M))
    reg, out = {}, {}
    for line in asm.splitlines():
        m = re.match(rf'\s*ldr{CC} (\w+), (\.L\w+)', line)
        if m:
            reg[m[1]] = pool.get(m[2], '')
            continue
        if (m := OP.match(line)):
            s = reg.get(m[3]) or reg.get(m[4] or '')
            if s:
                out.setdefault(s, []).append(LOAD[m[1]])
            reg.pop(m[2], None)
            continue
        if (m := re.match(rf'\s*(?:add|mov){CC}s? (\w+), (\w+)(?:, (\w+))?', line)):
            s = reg.get(m[2]) or reg.get(m[3] or '')
            reg.pop(m[1], None)
            if s:
                reg[m[1]] = s
            continue
        if (m := re.match(r'\s*(?!str|cmp|tst|push|b)\w+ (\w+),', line)):
            reg.pop(m[1], None)
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def scaled(expr, size):
    """`i * 4`, size 2 -> `i * 2`; None when it does not divide"""
    e = expr.strip()
    while e.startswith('(') and balanced(e, 0) == len(e):
        e = e[1:-1].strip()
    m = re.fullmatch(r'(.+) \* (0x[0-9A-Fa-f]+|\d+)', e)
    if m and int(m[2], 0) % size == 0:
        k = int(m[2], 0) // size
        return m[1] if k == 1 else f'{m[1]} * {k}'
    return e if size == 1 else None


def sites(src):
    """[(start, end, base text, symbol, index)] of the reads without a type"""
    out = []
    for m in re.finditer(rf'\*\(\({UNTYPED} \*\) ?\(\(s8 \*\) ?(&?(\w+)) \+ ', src):
        e = balanced(src, m.start() + 1)
        if e > 0 and src[e - 2:e] == '))':
            out.append((m.start(), e, m[1], m[2], src[m.end():e - 2]))
    for m in re.finditer(rf'\*\(({UNTYPED}) \*\) ?(\w+)\b(?!\()', src):
        out.append((m.start(), m.end(), m[2], m[2], None))
    return sorted(out)


def widths(src, asm):
    where = sites(src)
    if not where or len(where) > 12:
        return []
    known = symbol_loads(asm)
    kinds = [t for o, t in LOAD.items() if re.search(rf'\b{o}{CC} \w+, \[', asm)]
    names = list(dict.fromkeys(w[3] for w in where))[:4]
    out = []
    for pick in itertools.islice(itertools.product(*[(known.get(n) or kinds) for n in names]), 40):
        ty = dict(zip(names, pick))
        for array in (True, False):
            s = src
            for a, b, base, n, idx in reversed(where):
                if n not in ty:
                    continue
                t = ty[n]
                i = scaled(idx, SIZES[t]) if idx is not None and array else None
                new = f'*({t} *) {base}' if idx is None else f'(({t} *) {base})[{i}]' if i is not None else f'*({t} *) ((s8 *) {base} + {idx})'
                s = s[:a] + new + s[b:]
            out.append(s)
    return [x for x in dict.fromkeys(out) if x != src]


def head(src):
    """match of the definition: (type, name, parameters)"""
    return next((m for m in re.finditer(r'^((?:struct )?\w+ \*?)(\w+)\(([^()]*)\) \{$', src, re.M)), None)


def ret64(src, asm):
    lines = [x.strip() for x in asm.splitlines() if x.strip()]
    ends = [i for i, x in enumerate(lines) if re.match(r'(pop\w* \{.*pc|bx\w* lr|ldm\w* sp!, \{.*pc)', x)]
    if not any(re.match(rf'(?:mov|ldr|mvn|adc|sbc|rsc|asr|umull|smull|umlal|smlal){CC}s? (?:\w+, )?r1,', x) for i in ends for x in lines[max(0, i - 5):i]):
        return []
    m = head(src)
    if not m or m[1].strip() not in ('s32', 'u32', 'M2C_UNK'):
        return []
    out = []
    names = set(re.findall(r'^\s+return (?:\(s32\) ?)?\(?(\w+)\)?;', src, re.M))
    for ty in ('s64', 'u64'):
        s = src[:m.start(1)] + f'{ty} ' + src[m.start(2):]
        s = re.sub(r'(\s+return )\(s32\) ?', r'\1', s)
        out.append(s)
        for _ in range(3):  # the variables the result went through
            for v in list(names):
                names |= set(re.findall(rf'^\s+{v} = (?:\([su]32\) ?)?\(?((?:var|temp)_\w+)\)?;', s, re.M))
        t = s
        for v in names:
            t = re.sub(rf'^(\s+)[su]32 {v};', rf'\1{ty} {v};', t, flags=re.M)
            t = re.sub(rf'^(\s+{v} = )\([su]32\) ?', r'\1', t, flags=re.M)
            t = re.sub(rf'^(\s+{v} = \(?M2C_FIELD\(.*, )[su]32 \*(, \w+\)\)?;)$', rf'\1{ty} *\2', t, flags=re.M)
            for f in re.findall(rf'^\s+{v} = \(?(\w+)\(', t, re.M):
                t = re.sub(rf'^(?:s32|u32|M2C_UNK) {f}\(', f'{ty} {f}(', t, flags=re.M)
            if re.search(rf'^\s+{v} = .*->v\d*\(', t, re.M):
                t = re.sub(r'virtual s32 v', f'virtual {ty} v', t)
        out.append(t)
        u = re.sub(r'(\s+return \(?M2C_FIELD\(.*, )[su]32 \*(, \w+\)\)?;)', rf'\1{ty} *\2', t)
        for f in re.findall(r'\s+return \(?(\w+)\(', u):
            u = re.sub(rf'^(?:s32|u32|M2C_UNK) {f}\(', f'{ty} {f}(', u, flags=re.M)
        out.append(u)
    return out


def virtual_calls(src):
    """[(class, object, start of the arguments, end, arguments)]"""
    out = []
    for m in re.finditer(r'\(\((VC\d+) \*\) ', src):
        e = balanced(src, m.start())
        if e > 0 and (k := re.compile(r'->v\(').match(src, e)):
            f = balanced(src, k.end() - 1)
            if f > 0:
                out.append((m[1], src[m.end():e - 1], k.end(), f - 1, split_args(src[k.end():f - 1])))
    return out


def bare(x):
    x = re.sub(r'\((?:s8|s32|u32|void|M2C_UNK)(?: \*)?\)\s*', '', x)
    return re.sub(r'[()\s]', '', x)


def with_args(src, cls, a, b, args):
    s = src[:a] + ', '.join(args) + src[b:]

    def proto(m):
        have = split_args(m[2]) if m[2].strip() not in ('', 'void') else []
        return m[1] + ', '.join((have + ['s32'] * len(args))[:len(args)]) + ')'
    i = s.find(f'struct {cls} ')
    j = s.find('};', i)
    return s[:i] + re.sub(r'(virtual [\w ]+\*? ?v\()([^()]*)\)', proto, s[i:j]) + s[j:] if i >= 0 else s


def this_twice(src):
    s, n = src, 0
    while n < 8:
        hit = next((c for c in virtual_calls(s) if c[4] and bare(c[4][0]) and bare(c[4][0]) == bare(c[1])), None)
        if not hit:
            break
        s, n = with_args(s, hit[0], hit[2], hit[3], hit[4][1:]), n + 1
    return [s] if n else []


def fewer_v(src):
    out = []
    for cls, _, a, b, args in virtual_calls(src)[:4]:
        for k in range(len(args)):
            out.append(with_args(src, cls, a, b, args[:k]))
    if not out or len(virtual_calls(src)) > 1:
        return out
    m = head(src)
    cls, _, a, b, args = virtual_calls(src)[0]
    if m and m[3] != 'void':  # the parameters the function hands on
        ps = [re.search(r'(\w+)$', p)[1] for p in m[3].split(',')]
        for k in range(1, len(ps)):
            if len(args) <= k and k < 4:
                out.append(with_args(src, cls, a, b, args + [f'(s32) {x}' for x in ps[len(args) + 1:k + 1]]))
    return out


def stack_params(src, asm):
    m = head(src)
    if not m:
        return []
    ps = split_args(m[3])
    if len(ps) < 5:
        return []
    frame = 0
    for line in asm.splitlines()[:8]:
        if (q := re.search(r'(?:push|stmdb sp!,|stmfd sp!,) ?\{(.*)\}', line)):
            frame += 4 * sum((int(b[1:]) - int(a[1:]) + 1) if b else 1 for a, b in re.findall(r'(\w+)(?:\s*-\s*(r\d+))?', q[1]))
        elif (q := re.match(r'\s*sub sp, sp, #(\w+)', line)):
            frame += int(q[1], 0)
    out, new = [], list(ps)
    for i in range(4, len(ps)):
        q = re.search(rf'\b(ldrsh|ldrh|ldrsb|ldrb|ldr){CC} \w+, \[sp, #(?:{hex(frame + 4 * (i - 4))}|{frame + 4 * (i - 4)})\]', asm)
        if q and '*' not in ps[i] and (n := re.search(r'(\w+)$', ps[i])):
            new[i] = f'{LOAD[q[1]]} {n[1]}'
    if new != ps:
        out.append(src[:m.start(3)] + ', '.join(new) + src[m.end(3):])
    return out


def at_index(src):
    pat = re.compile(r'\((\w+) \+ \((\w+) (<<|\*) (0x[0-9A-Fa-f]+|\d+)\)\)')
    hits = {(m[3], m[4]) for m in pat.finditer(src)}
    arr = re.compile(r'\(\(struct \{ u8 p\[(\w+)\]; (\w+) v\[1\]; \} \*\) \((\w+)\)\)->v\[\((\w+) (<<|\*) (\w+)\)\]')
    hits |= {(m[5], m[6]) for m in arr.finditer(src)}
    out = []
    for op, k in list(hits)[:3]:
        size = 1 << int(k, 0) if op == '<<' else int(k, 0)
        if size > 0x4000 or size < 2:
            continue
        for kind in range(3):
            def ref(b, i):
                return f'At{size:X}({b}, {i})' if kind == 0 else f'((s8 *) &((Item{size:X} *) {b})[{i}])' if kind == 1 else f'At{size:X}((Item{size:X} *) {b}, {i})'
            s = pat.sub(lambda m: ref(m[1], m[2]) if (m[3], m[4]) == (op, k) else m[0], src)
            s = arr.sub(lambda m: f'M2C_FIELD({ref(m[3], m[4])}, {m[2]} *, {m[1]})' if (m[5], m[6]) == (op, k) else m[0], s)
            pre = ''
            if kind:
                pre += f'typedef struct Item{size:X} {{ u8 unk_0[0x{size:X}]; }} Item{size:X};\n'
            if kind == 0:
                pre += f'static inline s8 *At{size:X}(void *base, s32 index) {{ return (s8 *) base + index * 0x{size:X}; }}\n'
            if kind == 2:
                pre += f'static inline s8 *At{size:X}(Item{size:X} *base, s32 index) {{ return (s8 *) &base[index]; }}\n'
            if s != src:
                out.append(s.replace('#include "m2c.h"\n', '#include "m2c.h"\n' + pre, 1))
    return out


def while_goto(src):
    out = []
    for m in re.finditer(r'^(\w+):\n(    if \()', src, re.M):
        lab = m[1]
        if len(re.findall(rf'goto {lab};', src)) != 1:
            continue
        a = src.index('(', m.end() - 1)
        b = balanced(src, a)
        if b < 0 or src[b:b + 2] != ' {':
            continue
        end = src.find('\n    }', b)
        body = src[b + 3:end]
        if not body.rstrip().endswith(f'goto {lab};') or src[end:end + 7] == '\n    } ':
            continue
        cond, body = src[a + 1:b - 1], body.rstrip()[:-len(f'goto {lab};')].rstrip()
        rest = src[end + 6:]
        out.append(f'{src[:m.start()]}    while ({cond}) {{\n{body}\n    }}{rest}')
        out.append(f'{src[:m.start()]}    while (1) {{\n        if (!({cond})) {{\n            break;\n        }}\n{body}\n    }}{rest}')
        last = body.rsplit('\n', 1)
        if len(last) == 2 and re.fullmatch(r'\s+\w+ = .*;', last[1]):
            out.append(f'{src[:m.start()]}    for (; {cond}; {last[1].strip()[:-1]}) {{\n{last[0]}\n    }}{rest}')
    return out


def typed_extern(src, const=False):
    """`((u16 *) &data)[i]` = `data[i]` with `extern u16 data[];`; const: `extern const ...` (a load may then be moved)"""
    s = src
    for m in dict.fromkeys(re.findall(r'\(\((\w+) \*\) ?&(\w+)\)\[', src)):
        ty, n = m
        if len({x for x in re.findall(rf'\(\((\w+) \*\) ?&{n}\)', src)}) > 1 or not re.search(rf'^extern \w+ {n};$', s, re.M):
            continue
        rest = re.sub(rf'\(\({ty} \*\) ?&{n}\)\[', f'{n}[', s)
        if len(re.findall(rf'\b{n}\b', rest)) != len(re.findall(rf'\b{n}\[', rest)) + 1:
            continue
        s = re.sub(rf'^extern \w+ {n};$', f'extern {ty} {n}[];', rest, flags=re.M)
    out = [s] if s != src else []
    c = s
    for m in re.finditer(r'^extern (?!const)([\w ]+?\*?) ?(\w+)(\[\])?;$', s, re.M):
        n = m[2]
        if re.search(rf'(?<![&\w]){n}(?:\[[^\]]*\])? = ', s) or m[1].strip() == 'M2C_UNK':
            continue
        p = m[1].strip()
        c = c.replace(m[0], f'extern {p[:-1].strip()} *const {n};' if p.endswith('*') else f'extern const {p} {n}{m[3] or ""};')
        out.append(s.replace(m[0], f'extern {p[:-1].strip()} *const {n};' if p.endswith('*') else f'extern const {p} {n}{m[3] or ""};'))
    if c != s:
        out.append(c)
    return list(dict.fromkeys(out))


def getter(src):
    """`if (i == 0) { v = NULL; } else { v = p[i - 1]; }` = an inline getter whose index is u8 (or s32)"""
    pat = re.compile(r'^( +)if \((\w+) == 0\) \{\n +(\w+) = (?:\([^()]*\) ?)?\(?(?:NULL|0)\)?;\n +\} else \{\n +\3 = (.*);\n\1\}', re.M)
    out = []
    for order in (0, 1):
        for ty in ('u8', 's32', 'u16'):
            s, pre, seen = src, '', {}
            for m in list(pat.finditer(src))[:6]:
                i, v, e = m[2], m[3], m[4]
                names = [x for x in dict.fromkeys(re.findall(r'(?<![\w.])(?:arg\d|var_\w+|temp_\w+|data_\w+)', e)) if x != i]
                if len(names) > 1 or i not in re.findall(r'\w+', e):
                    continue
                body = re.sub(rf'\b{i}\b', 'index', e)
                if names:
                    body = re.sub(rf'\b{names[0]}\b', 'base', body)
                if body not in seen:
                    seen[body] = f'Get{len(seen)}'
                    a = ('void *base, ' if names else '') + f'{ty} index'
                    pre += (f'static inline void *{seen[body]}({a}) {{\n    if (index == 0) {{\n        return NULL;\n    }}\n    return (void *) ({body});\n}}\n' if not order
                            else f'static inline void *{seen[body]}({a}) {{\n    return index == 0 ? NULL : (void *) ({body});\n}}\n')
                s = s.replace(m[0], f'{m[1]}{v} = {seen[body]}({(names[0] + ", ") if names else ""}{i});', 1)
            if pre:
                h = head(s)
                if h:
                    a = s.rfind('extern "C" {', 0, h.start())
                    a = a if a >= 0 else h.start()
                    out.append(s[:a] + pre + '\n' + s[a:])
    return out


def returned_var(src):
    """a void function whose last statement sets a variable: it returns it"""
    m = head(src)
    if not m or m[1].strip() != 'void':
        return []
    end = src.find('\n}', m.end())
    last = src[m.end():end].rstrip().rsplit('\n', 1)[-1]
    q = re.match(r'    (\w+) = ', last)
    out = []
    names = [q[1]] if q else list(dict.fromkeys(re.findall(r'^    \w+ \*?(var_r0\w*|temp_r0\w*);', src, re.M)))[:2]
    for v in names:
        d = re.search(rf'^    (\w+ \*?){v};', src, re.M)
        if d:
            body = re.sub(r'\breturn;', f'return {v};', src[m.end():end])
            out.append(src[:m.start()] + d[1] + src[m.start(2):m.end()] + body + f'\n    return {v};' + src[end:])
    return out


def param_reuse(src):
    """a variable set from a parameter that is not read afterwards = the parameter itself"""
    m = head(src)
    if not m or m[3] == 'void':
        return []
    out = []
    ps = {re.search(r'(\w+)$', p)[1] for p in m[3].split(',') if re.search(r'(\w+)$', p)}
    body = src[m.end():]
    for v in re.findall(r'^    \w[\w ]* \**(\w+);', body, re.M)[:10]:
        for p in sorted(ps):
            first = re.search(rf'\b{v} = [^;]*\b{p}\b', body)
            if not first:
                continue
            rest = body[body.index(';', first.end() - 1):]
            if re.search(rf'\b{p}\b', rest):
                continue
            b = re.sub(rf'^    \w[\w ]* \**{v};\n', '', body, count=1, flags=re.M)
            b = re.sub(rf'^    \s*{p} = (?:\(\w+(?: \*)?\) ?)?\(?{p}\)?;\n', '', re.sub(rf'\b{v}\b', p, b), flags=re.M)
            out.append(src[:m.end()] + b)
    return out[:8]


def bit_chain(src):
    """`F = (u8) ((u8) ((F & ~1) | 1) & ~2)` = one bitfield store after the other"""
    out, s = [], src
    pat = re.compile(r'^( +)(M2C_FIELD\((.+), (u8|u16|s32|u32) \*, (\w+)\)) = (.*);$', re.M)
    for m in list(pat.finditer(src)):
        lhs, ty, e = m[2], m[4], m[6]
        if lhs not in e or not re.search(r'& ~', e):
            continue
        x = re.sub(r'\((?:u8|s8|u16|s32|u32)\) ?', '', e).replace(lhs, 'F')
        ops = []
        while True:
            x = x.strip()
            while x.startswith('(') and balanced(x, 0) == len(x):
                x = x[1:-1].strip()
            if x == 'F':
                break
            q = re.fullmatch(r'(.*) ([&|]) (~?)(\w+)', x)
            if not q or not re.fullmatch(r'0x[0-9A-Fa-f]+|\d+', q[4]):
                ops = None
                break
            ops.append((q[2], bool(q[3]), int(q[4], 0)))
            x = q[1]
        if not ops:
            continue
        ops.reverse()
        bits = {'u8': 8, 'u16': 16}.get(ty, 32)
        todo, i = [], 0
        while i < len(ops):
            o, neg, k = ops[i]
            mask = k if neg else ~k & ((1 << bits) - 1)
            if o == '|':
                todo.append((k, k))
            elif i + 1 < len(ops) and ops[i + 1][0] == '|' and not ops[i + 1][2] & ~mask:
                todo.append((mask, ops[i + 1][2]))
                i += 1
            else:
                todo.append((mask, 0))
            i += 1
        lines, decl = '', []
        for mask, val in todo:
            lo = (mask & -mask).bit_length() - 1
            w = bin(mask).count('1')
            if mask != ((1 << w) - 1) << lo:
                lines = None
                break
            decl.append((lo, w))
            lines += f'{m[1]}((Bits{ty}_{lo}_{w} *) &{lhs})->f = {val >> lo};\n'
        if lines:
            s = s.replace(m[0] + '\n', lines, 1)
            for lo, w in dict.fromkeys(decl):
                d = f'typedef struct {{ {ty} {f"p : {lo}; {ty} " if lo else ""}f : {w}; }} Bits{ty}_{lo}_{w};\n'
                if d not in s:
                    s = s.replace('#include "m2c.h"\n', '#include "m2c.h"\n' + d, 1)
    return [s] if s != src else []


def wide_fields(src):
    """the function returns 64 bits: every field of the returned expression is 64 bits too"""
    m = head(src)
    if not m or m[1].strip() not in ('s64', 'u64'):
        return []
    s = re.sub(r'^(\s+return .*;)$', lambda x: re.sub(r'\b[su]32 \*', 's64 *', x[1]), src, flags=re.M)
    return [s] if s != src else []


SURE = (lambda s, a: widths(s, a), lambda s, a: stack_params(s, a), lambda s, a: this_twice(s), lambda s, a: ret64(s, a),
        lambda s, a: at_index(s), lambda s, a: while_goto(s), lambda s, a: bit_chain(s), lambda s, a: typed_extern(s)[:1])


def together(src, asm):
    out = [src]
    for f in SURE:
        new = []
        for s in out:
            new += f(s, asm)[:6]
        out = list(dict.fromkeys(new + out))[:48]
    return out


RULES = {'widths': widths, 'ret64': ret64, 'this_twice': lambda s, a: this_twice(s), 'fewer_v': lambda s, a: fewer_v(s),
         'stack_params': stack_params, 'at_index': lambda s, a: at_index(s), 'while_goto': lambda s, a: while_goto(s), 'typed_extern': lambda s, a: typed_extern(s), 'getter': lambda s, a: getter(s),
         'returned_var': lambda s, a: returned_var(s), 'param_reuse': lambda s, a: param_reuse(s), 'bit_chain': lambda s, a: bit_chain(s),
         'wide_fields': lambda s, a: [y for x in [s, *ret64(s, a)] for y in wide_fields(x)], 'together': together}


def variants(src, asm):
    out = []
    for n, f in RULES.items():
        try:
            out += f(src, asm)
        except Exception as e:  # noqa: BLE001 - a rule that trips on an odd draft gives nothing
            print('shapes_cpp', n, repr(e)[:120], flush=True)
    return [x for x in dict.fromkeys(out) if x != src]
