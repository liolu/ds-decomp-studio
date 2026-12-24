"""shapes.py - source shapes that m2c writes one way and the games another, as text rules on a draft: variants(src, asm).

Used by armsweep.py `rules` (every open draft, best variant kept, several rounds). Each rule is one habit of the original
C++ seen on near misses of Hotel Dusk (2026-12-24):
- member:   `F(a, T, 0x178) = &vtable; F((a + 0x178), U, 4) = 0` = one pointer to the member object, used twice
- result:   the value of the last call (or arg0: a constructor) stays in r0 to the end = the function returns it
- chained:  `F(a, s16, 4) = f(); if (F(a, s16, 4) >= 0)` = the assignment is the tested expression
- flag:     `if (c) v = 1; else v = 0; x = v;` = `x = c ? 1 : 0;`
- both:     the same with the store (or call, return) in each branch: `if (c) x = 1; else x = 0;`
- returned: `v = 0; ... return 0;` = `return v;`
- walk:     `if (p == 0) return r; loop: ...; p = next; if (p == 0) return r; goto loop;` = `for (; p; p = next)`
- index:    `*(s32 *)(a + (i * 4))` = `((s32 *) a)[i]`
- fewer:    one argument less
- floats:   constants that are floats in the literal pool = float arguments (mwcc orders their loads differently)
- narrow:   `and rX, rY, #0xff` before a call = a u8 argument
- narrow_proto: the same through the callee's prototype (casts are computed once, converted arguments at each call)
- element:  `t = a + (i << 5); F(t, T, 0x478)` = an array of structures in the object
- stack_this: `f()` with r0 = a stack object = its constructor / destructor
- switches: `break` instead of `return`, no empty `default:` / `case:`
- guards:   `if (a) return x; ...` = `if (!a) { ... }`; two_tests: `a && b` = nested ifs; inline_temp: a value used once
- order:    `x += k` one statement later / earlier, `t = *p; p += 1` = `t = *p++`
- table_width: `*(&data_X + i)` = a table of u16 / s16 / u8... read with a byte offset (Dr Kawashima, 2026-12-24, split_sum too)
- split_sum: `v = a + b;` = `v = a; v += b;`
- typed_index, ptr_scale, list_walk, no_args, compound, swap_lines: Cooking Mama (2026-12-24), see each one
- plain_c:  a C++ draft without a class goes back to C
"""
import itertools
import re
import struct

HEAD = re.compile(r'^(?P<ret>\w[\w ]*?[ *]+)(?P<name>\w+)\((?P<args>[^;\n]*)\) \{$', re.M)
F = r'M2C_FIELD\('


def balanced(s, i):
    """i at '(' -> place after the matching ')', or -1"""
    d = 0
    for k in range(i, len(s)):
        d += (s[k] == '(') - (s[k] == ')')
        if not d:
            return k + 1
    return -1


def split_args(s):
    out, d, last = [], 0, 0
    for i, c in enumerate(s):
        d += (c in '([{') - (c in ')]}')
        if c == ',' and not d:
            out.append(s[last:i].strip())
            last = i + 1
    return out + [s[last:].strip()] if s.strip() else []


def declare(src, line):
    h = HEAD.search(src)
    return f'{src[:h.end()]}\n    {line}{src[h.end():]}' if h else src


def member(src):
    """One object pointer for `a + K` when a field of a at K and fields of (a + K) are used in neighbouring lines."""
    out = src
    n = 0
    for m in list(re.finditer(rf'^( *){F}(\w+), (M2C_UNK \*\*|s32 \*|void \*\*), (0x\w+)\) = ([^\n]*);\n((?:[^\n]*\n){{0,3}}?) *{F}\(\2 \+ \4\), ', src, re.M)):
        ind, a, t, k, v, mid = m.groups()
        whole = m[0]
        if whole not in out:
            continue
        p = f'obj{n}'
        n += 1
        i = out.index(whole)
        rest = out[i:]
        new = f'{ind}{p} = (s8 *) {a} + {k};\n{ind}M2C_FIELD({p}, {t}, 0) = {v};\n' + rest[len(f'{ind}M2C_FIELD({a}, {t}, {k}) = {v};\n'):]
        new = new.replace(f'M2C_FIELD(({a} + {k}), ', f'M2C_FIELD({p}, ')
        out = declare(out[:i] + new, f's8 *{p};')
    return [out] if n else []


def last_statement(src):
    """-> (start, end) of the last top-level statement"""
    m = list(re.finditer(r'^    (?! )[^\n{}]*;\n(?=\}\s*(?:\}\s*)?$)', src, re.M))
    return m[-1] if m else None


def result(src, asm):
    h = HEAD.search(src)
    if not h:
        return []
    out = []
    void = h['ret'].strip() == 'void'
    to = lambda s, t: s[:h.start()] + t + ' ' + s[h.start('name'):]  # noqa: E731
    proto = lambda s: re.sub(rf'^(?:extern )?void {h["name"]}\([^)]*\);\n', '', s, flags=re.M)  # noqa: E731
    if void:
        args = [re.search(r'(\w+)$', a) for a in split_args(h['args'])]
        end = re.search(r'\n\}\s*(?:\}\s*)?$', src)
        body = src[h.end():end.start()] if end else ''
        if end and args and args[0] and args[0][1] not in ('void',) and re.search(r'mov r0, (?:r\d+|ip|lr)\s*\n(?:\s+add sp[^\n]*\n)?(?:[^\n]*\n)?\s*(?:pop|bx)', asm):
            s = src[:end.start()] + f'\n    return {"(s32) " if "*" in h["args"].split(",")[0] else ""}{args[0][1]};' + src[end.start():]
            if 'return;' not in body:
                out.append(proto(to(s, 's32')))
            else:
                out.append(proto(to(s.replace('return;', f'return (s32) {args[0][1]};'), 's32')))
        # the value of the last call of the top level
        calls = list(re.finditer(r'^    (func_\w+\([^\n]*\));$', body, re.M))
        if calls and 'return;' not in body:
            c = calls[-1]
            s = src[:h.end()] + body[:c.start()] + f'    result = {c[1]};' + body[c.end():] + '\n    return result;' + src[end.start():]
            s = proto(to(s, 's32'))
            s = re.sub(rf'^(?:extern )?(?:void|M2C_UNK) ({re.match(r"\w+", c[1])[0]}\([^)]*\);)', r's32 \1', s, flags=re.M)
            h2 = HEAD.search(s)
            out.append(f'{s[:h2.end()]}\n    s32 result;{s[h2.end():]}')
            if not body[c.end():].strip():
                s = src[:h.end()] + body[:c.start()] + f'    return {c[1]};' + body[c.end():] + src[end.start():]
                s = proto(to(s, 's32'))
                out.append(re.sub(rf'^(?:extern )?(?:void|M2C_UNK) ({re.match(r"\w+", c[1])[0]}\([^)]*\);)', r's32 \1', s, flags=re.M))
    else:
        m = re.search(r'\n    return [^\n;]*;(?=\n\}\s*(?:\}\s*)?$)', src)
        if m and src.count('return ') == 1:
            out.append(proto(to(src[:m.start()] + src[m.end():], 'void')))
    return out


def chained(src):
    out = []
    for m in re.finditer(rf'^( *)({F}[^\n]*?\)) = ([^\n]*);\n((?: *)(?:if|while) \([^\n]*\{{)\n', src, re.M):
        for lhs in (f'(s32) {m[2]}', m[2]):
            if lhs in m[4]:
                out.append(src[:m.start()] + m[4].replace(lhs, f'({m[2]} = {m[3]})', 1) + '\n' + src[m.end():])
                break
    for m in re.finditer(r'^( *)(\w+) = ([^\n]*);\n((?: *)(?:if|while) \([^\n]*\{)\n', src, re.M):
        if re.search(rf'\b{m[2]}\b', m[4]) and re.search(r'\w\(', m[3]):
            out.append(src[:m.start()] + re.sub(rf'\b{m[2]}\b', lambda _: f'({m[2]} = {m[3]})', m[4], count=1) + '\n' + src[m.end():])
    return out


NEG = {'==': '!=', '!=': '==', '<': '>=', '>=': '<', '>': '<=', '<=': '>'}


def negate(c):
    m = re.fullmatch(r'(.*) (==|!=|<=|>=|<|>) ([^()]*)', c)
    return f'{m[1]} {NEG[m[2]]} {m[3]}' if m and '&&' not in c and '||' not in c else f'!({c})'


def flag(src):
    out = []
    num = r'(?:\(\w+\) )?\(?(-?\w+)\)?'
    for m in re.finditer(rf'^( *)if \(([^\n]*)\) \{{\n *(\w+) = {num};\n *\}} else \{{\n *\3 = {num};\n *\}}\n([^\n]*)\n', src, re.M):
        ind, c, v, a, b, nxt = m.groups()
        forms = [f'({c}) ? {a} : {b}', f'({negate(c)}) ? {b} : {a}']
        if {a, b} == {'0', '1'}:
            forms += [f'({c if a == "1" else negate(c)})', f'!({c if a == "0" else negate(c)})']
        use = len(re.findall(rf'\b{v}\b', src[m.end(5):])) == 1 and re.search(rf'\b{v}\b', nxt)
        for f in forms:
            if use:
                n2 = re.sub(rf'(?:\(\w+\) )?\(?\b{v}\b\)?' if re.search(rf'\(\w+\) \({v}\)', nxt) else rf'\b{v}\b', lambda _: f'({f})', nxt, count=1)
                out.append(f'{src[:m.start()]}{n2}\n{src[m.end():]}')
                if 's8' in n2:
                    out.append(f'{src[:m.start()]}{n2.replace("s8", "u8")}\n{src[m.end():]}')
            out.append(f'{src[:m.start()]}{ind}{v} = {f};\n{nxt}\n{src[m.end():]}')
        inv = f'{src[:m.start()]}{ind}if ({negate(c)}) {{\n{ind}    {v} = {b};\n{ind}}} else {{\n{ind}    {v} = {a};\n{ind}}}\n{nxt}\n{src[m.end():]}'
        out.append(inv)
        for t in ('s32', 'u8'):
            s = re.sub(rf'^    s8 {v};$', f'    {t} {v};', src, flags=re.M)
            if s != src:
                out.append(s)
    for m in re.finditer(rf'^( *)if \(([^\n]*)\) \{{\n *return {num};\n *\}}\n *return {num};\n', src, re.M):
        ind, c, a, b = m.groups()
        for f in (f'({c}) ? {a} : {b}', f'({negate(c)}) ? {b} : {a}', *([f'({c})' if a == '1' else f'({negate(c)})'] if {a, b} == {'0', '1'} else [])):
            out.append(f'{src[:m.start()]}{ind}return {f};\n{src[m.end():]}')
    return out


def indent(s, by='    '):
    return ''.join(by + l if l.strip() and not re.match(r'\w+:', l) else l for l in s.splitlines(True))


def walk(src):
    out = []
    # if (p == 0) { return R; } loop: BODY p = NEXT; if (p == 0) { return R; } goto loop;
    for m in re.finditer(r'^( *)if \((\w+) == (?:0|NULL)\) \{\n *return([^\n]*);\n *\}\n(loop_\w+):\n(.*?)^ *\2 = ([^\n]*);\n *if \(\2 == (?:0|NULL)\) \{\n *return\3;\n *\}\n *goto \4;\n', src, re.M | re.S):
        ind, p, r, _, body, nxt = m.groups()
        if 'goto ' + m[4] in body:
            continue
        s = f'{src[:m.start()]}{ind}for (; {p} != 0; {p} = {nxt}) {{\n{indent(body)}{ind}}}\n{ind}return{r};\n{src[m.end():]}'
        out.append(s)
        out.append(f'{src[:m.start()]}{ind}while ({p} != 0) {{\n{indent(body)}{ind}    {p} = {nxt};\n{ind}}}\n{ind}return{r};\n{src[m.end():]}')
        k = re.search(rf'^( *)(\w+) = (0|NULL);\n(?=(?: *\w+ = [^\n]*;\n)* *for \(; {p} )', s, re.M)
        if k:  # `r = 0` used only inside: `return cond`
            out.append(re.sub(rf'^( *)if \(([^\n]*)\) \{{\n *{k[2]} = 1;\n *\}}\n *return {k[2]};\n', rf'\1return (\2) ? 1 : 0;\n', s[:k.start()] + s[k.end():], flags=re.M))
            out.append(re.sub(rf'^( *)if \(([^\n]*)\) \{{\n *{k[2]} = 1;\n *\}}\n *return {k[2]};\n', rf'\1return (\2);\n', s[:k.start()] + s[k.end():], flags=re.M))
    # if (T != F(p)) { do { p = *p; if (p == 0) return R; } while (T != F(p)); } return X;
    for m in re.finditer(r'^( *)if \(([^\n]*)\) \{\n *do \{\n *(\w+) = ([^\n]*);\n *if \(\3 == (?:0|NULL)\) \{\n *return([^\n]*);\n *\}\n *\} while \(\2\);\n *\}\n *return ([^\n]*);\n', src, re.M):
        ind, c, p, nxt, r, x = m.groups()
        out.append(f'{src[:m.start()]}{ind}for (; {p} != 0; {p} = {nxt}) {{\n{ind}    if ({negate(c)}) {{\n{ind}        return {x};\n{ind}    }}\n{ind}}}\n{ind}return{r};\n{src[m.end():]}')
        out.append(f'{src[:m.start()]}{ind}while ({c}) {{\n{ind}    {p} = {nxt};\n{ind}    if ({p} == 0) {{\n{ind}        return{r};\n{ind}    }}\n{ind}}}\n{ind}return {x};\n{src[m.end():]}')
    # if (n > i) { loop: if (stop) { X } else { BODY i += 1; if (i < n) goto loop; } } = for with break
    for m in re.finditer(r'^( *)if \(([^\n]*)\) \{\n(loop_\w+):\n *if \(([^\n]*)\) \{\n(.*?) *\} else \{\n(.*?) *if \(([^\n]*)\) \{\n *goto \3;\n *\}\n *\}\n *\}\n', src, re.M | re.S):
        ind, c0, lab, stop, x, body, c1 = m.groups()
        if 'goto' in body or 'goto' in x:
            continue
        i = re.match(r'(\w+)', c1)
        inc = re.search(rf'^ *{i[1]} \+= [^\n]*;\n(?=\s*$)', body, re.M) if i else None
        b2 = body[:inc.start()] if inc else body
        step = inc[0].strip().rstrip(';') if inc else ''
        out.append(f'{src[:m.start()]}{ind}for (; {c1}; {step}) {{\n{ind}    if ({stop}) {{\n{x}{ind}        break;\n{ind}    }}\n{b2}{ind}}}\n{src[m.end():]}')
        out.append(f'{src[:m.start()]}{ind}while ({c1}) {{\n{ind}    if ({stop}) {{\n{x}{ind}        break;\n{ind}    }}\n{body}{ind}}}\n{src[m.end():]}')
    # if (c) { loop: BODY if (c) goto loop; } -> while / for / do
    for m in re.finditer(r'^( *)if \(([^\n]*)\) \{\n(loop_\w+):\n(.*?) *if \(([^\n]*)\) \{\n *goto \3;\n *\}\n *\}\n', src, re.M | re.S):
        ind, c0, lab, body, c1 = m.groups()
        if f'goto {lab}' in body:
            continue
        out.append(f'{src[:m.start()]}{ind}while ({c1}) {{\n{body}{ind}}}\n{src[m.end():]}')
        out.append(f'{src[:m.start()]}{ind}if ({c0}) {{\n{ind}    do {{\n{body}{ind}    }} while ({c1});\n{ind}}}\n{src[m.end():]}')
    # if (c) { do { BODY } while (c); } -> while (c) { BODY }
    for m in re.finditer(r'^( *)if \(([^\n]*)\) \{\n( *)do \{\n(.*?)^\3\} while \(([^\n]*)\);\n\1\}\n', src, re.M | re.S):
        ind, c0, _, body, c1 = m.groups()
        out.append(f'{src[:m.start()]}{ind}while ({c1}) {{\n{body}{ind}}}\n{src[m.end():]}')
    # do { BODY i += 1; } while (i < n) with i = 0 before -> for
    for m in re.finditer(r'^( *)do \{\n((?:(?!^\1\}).*\n)*?)^ *(\w+) \+= (\w+);\n((?: *\w+ \+= \w+;\n)*)\1\} while \(((?:\(s32\) )?\3 [^\n]*)\);\n', src, re.M):
        ind, body, i, k, more, c = m.groups()
        z = re.search(rf'^ *{i} = ([^\n]*);\n', src[:m.start()], re.M)
        c = c.replace('(s32) ', '', 1)
        out.append(f'{src[:m.start()]}{ind}for (; {c}; {i} += {k}) {{\n{body}{more}{ind}}}\n{src[m.end():]}')
        if z:
            last = [q for q in re.finditer(rf'^ *{i} = ([^\n]*);\n', src[:m.start()], re.M)][-1]
            pre = src[:last.start()] + src[last.end():m.start()]
            out.append(f'{pre}{ind}for ({i} = {last[1]}; {c}; {i} += {k}) {{\n{body}{more}{ind}}}\n{src[m.end():]}')
    return out


def floats(src):
    def val(h):
        x = int(h, 16)
        e = (x >> 23) & 0xFF
        return repr(struct.unpack('<f', struct.pack('<I', x))[0]) + 'f' if 0x6C <= e <= 0x92 else None
    out = []
    names = set()
    s = src
    for m in reversed(list(re.finditer(r'(?<=[ (])0x([34BC][0-9A-F]{7})(?:U)?(?=[,);])', src))):
        v = val(m[1])
        if v:
            s = s[:m.start()] + v + s[m.end():]
    if s == src:
        return []
    for c in re.finditer(r'\b(func_\w+)\(', s):
        e = balanced(s, c.end() - 1)
        if e > 0 and re.search(r'\df\b', s[c.end():e]):
            names.add(c[1])
    for n in names:
        kinds = {}
        ok = True
        for c in re.finditer(rf'(?<!\w ){n}\(', s):
            a = split_args(s[c.end():balanced(s, c.end() - 1) - 1])
            for i, x in enumerate(a):
                if re.fullmatch(r'-?[\d.e+-]+f', x):
                    kinds[i] = 'f32'
                kinds.setdefault(i, 's32')
            ok = ok and len(a) == len(kinds)
        if not ok:
            return []
        args = ', '.join(kinds[i] for i in sorted(kinds))
        s = re.sub(rf'^((?:extern )?\w+ \**{n})\([^)]*\);', rf'\1({args});', s, count=1, flags=re.M)
        for c in reversed(list(re.finditer(rf'(?<!\w ){n}\((?!s32|f32)', s))):  # the prototype wants numbers
            e = balanced(s, c.end() - 1)
            a = [x if re.fullmatch(r'-?[\d.e+-]+f|-?\w+', x) and not x.startswith('sp') else f'(s32) ({x})' for x in split_args(s[c.end():e - 1])]
            s = s[:c.end()] + ', '.join(a) + s[e - 1:]
    return [s]


def narrow(src, asm):
    kinds = [k for k, r in (('u8', r'\band r\d+, r\d+, #0xff\b'), ('u16', r'lsr #0x10|lsr r\d+, r\d+, #0x10'), ('s16', r'asr #0x10|asr r\d+, r\d+, #0x10')) if re.search(r, asm)]
    out = []
    h = HEAD.search(src)
    if not h or not kinds:
        return out
    spots = []
    for c in re.finditer(r'\bfunc_\w+\(', src[h.end():]):
        i = h.end() + c.end()
        e = balanced(src, i - 1)
        p = i
        for a in split_args(src[i:e - 1]) if e > 0 else []:
            k = src.index(a, p)
            p = k + len(a)
            if re.fullmatch(r'(?:var|temp|arg)_?\w+', a):
                spots.append((k, a))
    for k in kinds:
        for i, a in spots[:24]:
            out.append(f'{src[:i]}({k}) {src[i:]}')
        for a in {a for _, a in spots}:  # everywhere at once
            s = src
            for i, b in reversed(spots):
                if a == b:
                    s = f'{s[:i]}({k}) {s[i:]}'
            out.append(s)
    return out


def calls_of(src, name, a):
    """[(start of the arguments, end, [arguments])] of the calls of a function after the place a"""
    out = []
    for c in re.finditer(rf'\b{name}\(', src[a:]):
        i = a + c.end()
        e = balanced(src, i - 1)
        if e > 0:
            out.append((i, e - 1, split_args(src[i:e - 1])))
    return out


def narrow_proto(src, asm):
    """The callee takes a u8 / s16 / u16: the conversion comes from its prototype. Two casts `(u8) i` in one statement are
    computed once, two converted arguments twice."""
    kinds = [k for k, r in (('u8', r'\band r\d+, (?:r\d+|ip|lr), #0xff\b'), ('s8', r'asr #0x18|asr r\d+, \w+, #0x18'), ('u16', r'lsr #0x10|lsr r\d+, \w+, #0x10'), ('s16', r'asr #0x10|asr r\d+, \w+, #0x10')) if re.search(r, asm)]
    h = HEAD.search(src)
    if not h or not kinds:
        return []
    out = []
    one = {}
    for name in list(dict.fromkeys(re.findall(r'\bfunc_\w+(?=\()', src[h.end():])))[:14]:
        cs = calls_of(src, name, h.end())
        n = {len(c[2]) for c in cs}
        d = re.search(rf'^(?:extern )?([\w ]+?[ *]+){name}\([^)]*\);', src, re.M)
        if len(n) != 1 or not d or not (n := n.pop()):
            continue
        for k in kinds:
            at = [i for i in range(n) if any(re.fullmatch(rf'(?:\({k}\) )?\(?(?:\(s32\) )?(?:var|temp|arg|fwd|result)_?\w*\)?|\({k}\) .*', c[2][i]) for c in cs)]
            for sel in [[i] for i in at] + ([at] if len(at) > 1 else []):
                types = []
                for i in range(n):
                    t = [c[2][i] for c in cs]
                    types.append(k if i in sel else 'void *' if all(re.match(r'&|\((?:s8|void|M2C_UNK) \*\)|NULL$', x) for x in t) else 's32')
                s = src
                for i, e, a in reversed(cs):
                    b = [re.sub(rf'^\({k}\) ', '', x) if q in sel else x if types[q] != 's32' or re.fullmatch(r'-?\w+', x) and not re.match(r'sp', x) or 's32' in x[:6] else f'(s32) ({x})' for q, x in enumerate(a)]
                    s = s[:i] + ', '.join(b) + s[e:]
                s = s[:d.start()] + f'{d[1]}{name}({", ".join(types)});' + s[d.end():]
                out.append(s)
                one.setdefault((name, k), (sel, s))
    return out[:40]


def element(src):
    """`t = a + (i * 0x20); F(t, T, 0x478)` = `((struct { u8 p[0x478]; struct { T v; u8 q[0x1C]; } e[1]; } *) a)->e[i].v`:
    an array of structures in the object. The increment of i that m2c puts before the last use goes after it."""
    size = {'s8': 1, 'u8': 1, 's16': 2, 'u16': 2, 's32': 4, 'u32': 4, 'f32': 4, 'M2C_UNK': 4}

    def ref(a, i, k, t, off):
        w = 4 if t.endswith('*') else size.get(t.strip(), 0)
        if not w or k < w:
            return None
        pad = f'u8 p[{off}]; ' if int(off, 0) else ''
        body = f'{t} e[1]; ' if k == w else f'struct {{ {t} v; u8 q[{k - w}]; }} e[1]; '
        return f'((struct {{ {pad}{body}}} *) ({a}))->e[{i}]' + ('' if k == w else '.v')
    out = []
    mul = r'\(?(?P<i>\w+) (?P<op>\*|<<) (?P<k>\w+)\)?'
    s = src
    for m in reversed(list(re.finditer(rf'^( *)(?P<t>temp_\w+) = (?:\(void \*\) )?\(?(?:(?P<a>\w+) \+ {mul}|{mul.replace("?P<i>", "?P<i2>").replace("?P<op>", "?P<op2>").replace("?P<k>", "?P<k2>")} \+ (?:\(s32\) )?(?P<a2>\w+))\)?;\n', src, re.M))):
        a, i, op, k = (m['a'], m['i'], m['op'], m['k']) if m['a'] else (m['a2'], m['i2'], m['op2'], m['k2'])
        try:
            k = 1 << int(k, 0) if op == '<<' else int(k, 0)
        except ValueError:
            continue
        t, rest = m['t'], s[m.end():]
        uses = len(re.findall(rf'\b{t}\b', rest))
        got = [0]

        def sub(x):
            r = ref(a, i, k, x[1], x[2])
            got[0] += bool(r)
            return r or x[0]
        rest = re.sub(rf'M2C_FIELD\({t}, ([\w ]+?\**) ?\*, (\w+)\)', sub, rest)
        if not got[0] or got[0] != uses:
            continue
        inc = re.match(rf'((?: *[^\n{{}}]*;\n)*?)( *{i} \+= \w+;\n)((?: *[^\n{{}}]*;\n)*? *[^\n]*e\[{i}\][^\n]*;\n)', rest)
        if inc:
            rest = inc[1] + inc[3] + inc[2] + rest[inc.end():]
        s = s[:m.start()] + rest
        out.append(s)

    def direct(m):
        g = m.groupdict()
        try:
            k = 1 << int(g['k'], 0) if g['op'] == '<<' else int(g['k'], 0)
        except ValueError:
            return m[0]
        return ref(g['a'], g['i'], k, g['t'], g['o']) or m[0]
    base = r'(?P<i>\w+|M2C_FIELD\(\w+, \w+ \*, \w+\)) (?P<op>\*|<<) (?P<k>\w+)'
    for x in [src, *out[-1:]]:
        y = re.sub(rf'M2C_FIELD\(\((?P<a>\w+) \+ \({base}\)\), (?P<t>[\w ]+?\**) ?\*, (?P<o>\w+)\)', direct, x)
        y = re.sub(rf'M2C_FIELD\(\(\({base}\) \+ (?:\(s32\) )?(?P<a>\w+)\), (?P<t>[\w ]+?\**) ?\*, (?P<o>\w+)\)', direct, y)
        if y != x:
            out.append(y)
    return out


STEP = re.compile(r'^( *)(\w+) (\+=|-=) ([^\n;]*);\n', re.M)


def order(src):
    out = []
    h = HEAD.search(src)
    a = h.end() if h else 0
    for m in STEP.finditer(src, a):
        # later / earlier by 1..3 simple statements that do not touch it
        rest, at, n = src[m.end():], 0, 0
        while n < 3 and (q := re.match(r'( *)[^\n{}]*;\n', rest[at:])) and q[1] == m[1] and not re.search(rf'\b{m[2]}\b', q[0]) and 'return' not in q[0] and 'goto' not in q[0]:
            at += len(q[0])
            n += 1
            out.append(src[:m.start()] + rest[:at] + m[0] + rest[at:])
        pre = src[a:m.start()].splitlines(True)
        got = ''
        for l in reversed(pre[-3:]):
            if not re.fullmatch(rf'{m[1]}\S[^\n{{}}]*;\n', l) or re.search(rf'\b{m[2]}\b', l):
                break
            got = l + got
            out.append(src[:m.start() - len(got)] + m[0] + got + src[m.end():])
    for m in re.finditer(r'^( *)(\w+) = ((?:\(\w+\) )?)\(?\*(\w+)\)?;\n *\4 \+= 1;\n', src, re.M):
        s = f'{src[:m.start()]}{m[1]}{m[2]} = {m[3]}*{m[4]}++;\n{src[m.end():]}'
        out.append(s)
        tail = s[m.start():]
        uses = list(re.finditer(rf'\b{m[2]}\b', tail))
        if len(uses) == 2:
            l = tail.index('\n') + 1
            out.append(s[:m.start()] + tail[l:uses[1].start()] + f'{m[3]}*{m[4]}++' + tail[uses[1].end():])
    return out


def plain_c(src):
    if 'extern "C"' not in src or re.search(r'\bstruct \w+ \{|\bclass ', src):
        return []
    s = src.replace('extern "C" {\n', '', 1)
    s = re.sub(r'\n\}\s*\}\s*$', '\n}\n', s)
    s = s.replace('(...)', '()')
    s = re.sub(r'(?<== )\((?:s32|void \*|s8 \*|M2C_UNK \*)\) \((.*)\);$', r'\1;', s, flags=re.M)
    return [s]


def signs(src):
    out = []
    for m in re.finditer(r'\b([us])(8|16) (?=v\[|\w+\[\w+\];)', src):
        out.append(f'{src[:m.start()]}{"u" if m[1] == "s" else "s"}{m[2]} {src[m.end():]}')
    return out


def both(src):
    """`if (c) { ..v = A; } else { ..v = B; } USE(v);` -> USE(A) / USE(B) at the end of each branch: mwcc merges the two
    stores itself (movne / moveq around the address), one variable gives another order. Line by line: a regular
    expression for the two blocks takes minutes on some drafts."""
    out, l = [], src.split('\n')
    width = [len(x) - len(x.lstrip(' ')) for x in l]

    def put(use, v, e):
        e = re.sub(r'^\(\w+\) (?=\(?-?\w+\)?$)', '', e)
        return re.sub(rf'(?:\(s8\) \({v}\)|\b{v}\b)', lambda _: e if re.fullmatch(r'-?\w+', e) else f'({e})', use)

    def end(i):  # the line that closes the block opened at i
        for k in range(i + 1, len(l)):
            if l[k].strip() and width[k] <= width[i]:
                return k
        return -1

    def emit(i, k, c, x, ua, y, ub, tail):
        ind = ' ' * width[i]
        out.append('\n'.join(l[:i] + [f'{ind}if ({c}) {{', *x, '    ' + ua, ind + '} else {', *y, '    ' + ub, ind + '}'] + tail))
        out.append('\n'.join(l[:i] + [f'{ind}if ({negate(c)}) {{', *y, '    ' + ub, ind + '} else {', *x, '    ' + ua, ind + '}'] + tail))
        if ua.lstrip().startswith('return'):
            out.append('\n'.join(l[:i] + [f'{ind}if ({c}) {{', *x, '    ' + ua, ind + '}', *(z[4:] for z in y), ub] + tail))
            out.append('\n'.join(l[:i] + [f'{ind}if ({negate(c)}) {{', *y, '    ' + ub, ind + '}', *(z[4:] for z in x), ua] + tail))

    for i in range(len(l)):
        m = re.fullmatch(r' *if \((.*)\) \{', l[i])
        if not m or (j := end(i)) < 0:
            continue
        two = l[j].strip() == '} else {'
        k = end(j) if two else j
        if k < 0 or l[k].strip() != '}' or k + 1 >= len(l):
            continue
        use = l[k + 1]
        va = re.fullmatch(r' *(\w+) = (.*);', l[j - 1])
        if not va or width[j - 1] != width[i] + 4 or width[k + 1] != width[i] or not re.fullmatch(r'[^{}]*;', use):
            continue
        v = va[1]
        rest = '\n'.join(l[k + 1:])
        if len(re.findall(rf'\b{v}\b', rest)) != 1 or not re.search(rf'\b{v}\b', use) or re.match(r' *(goto|break|continue)\b', use):
            continue
        if two:
            vb = re.fullmatch(rf' *{v} = (.*);', l[k - 1])
            if not vb or width[k - 1] != width[i] + 4:
                continue
            first, x, y = i, l[i + 1:j - 1], l[j + 1:k - 1]
            b = vb[1]
        else:  # `v = B; if (c) { v = A; } USE(v);`
            vb = re.fullmatch(rf' *{v} = ([^(]*);', l[i - 1])
            if not vb or width[i - 1] != width[i] or re.search(rf'\b{v}\b', m[1]):
                continue
            first, x, y, b = i, l[i + 1:j - 1], [], vb[1]
        keep = l[:]
        if not two:
            del l[i - 1]
            del width[i - 1]
            first = i - 1
        tail = keep[k + 2:]
        for u in (use, use.replace('s8 *', 'u8 *', 1)) if re.search(r'(?<!u)s8 \*', use) else (use,):
            emit(first, k, m[1], x, put(u, v, va[2]), y, put(u, v, b), tail)
        if not two:
            l[:] = keep
            width.insert(i - 1, width[i - 1] if i - 1 < len(width) else 0)
    return out


def fewer(src):
    """A call that gets one argument too many (r1 only happened to hold something)."""
    out, h = [], HEAD.search(src)
    for c in itertools.islice(re.finditer(r'\bfunc_\w+\(', src[h.end():] if h else ''), 40):
        i = h.end() + c.end()
        e = balanced(src, i - 1)
        a = split_args(src[i:e - 1]) if e > 0 else []
        if a and re.fullmatch(r'\w+', a[-1]):
            out.append(src[:i] + ', '.join(a[:-1]) + src[e - 1:])
    return out


def returned(src):
    """`v = 0; ... return 0;` = `return v;`, and `return v;` inside the loop before the last `return v;` = `break;`"""
    out = []
    for m in re.finditer(r'^    (\w+) = (-?\w+);$', src, re.M):
        s = re.sub(rf'return {m[2]};', f'return {m[1]};', src[m.end():])
        if s != src[m.end():]:
            out.append(src[:m.end()] + s)
            k = list(re.finditer(rf'return {m[2]};', src[m.end():]))
            if len(k) > 1:
                out += [src[:m.end() + q.start()] + f'return {m[1]};' + src[m.end() + q.end():] for q in k[:6]]
    for s in [src, *out]:
        m = re.search(r'\n    \}\n    return (\w+);\n\}\s*$', s)
        if m:
            i = max(s.rfind('\n    for (', 0, m.start()), s.rfind('\n    while (', 0, m.start()), s.rfind('\n    do {', 0, m.start()))
            if i > 0 and f'return {m[1]};' in s[i:m.start()] and 'switch' not in s[i:m.start()]:
                out.append(s[:i] + s[i:m.start()].replace(f'return {m[1]};', 'break;') + s[m.start():])
    return out


def ptr_bytes(src):
    """`M2C_UNK *p; p + 8`: m2c means bytes."""
    s = src
    for v in re.findall(r'^    (?:M2C_UNK|s32|void \*) ?\*(\w+);$', src, re.M):
        s = re.sub(rf'(?:(?<=return )|(?<![\w)*] )(?<![\w*&(])){v} \+ (?=0x|\d)|(?<=\(){v} \+ (?=0x|\d)', f'(s8 *) {v} + ', s)
    return [s] if s != src else []


def index(src):
    """`*(s32 *)(a + (i * 4))` = `((s32 *) a)[i]`: with the sum mwcc steps a pointer in a loop, with the array it does not."""
    size = {'s8': 1, 'u8': 1, 's16': 2, 'u16': 2, 's32': 4, 'u32': 4, 'f32': 4, 'M2C_UNK': 4}

    def one(m):
        k = int(m[4], 0) if m[4] else 1
        return f'(({m[1]} *) {m[2]})[{m[3]}]' if k == size.get(m[1]) else m[0]
    s = re.sub(r'\*\((\w+) \*\) ?\((?:\(s8 \*\) )?(\w+) \+ \(?(\w+)(?: \* (\w+))?\)?\)', one, src)
    s = re.sub(r'M2C_FIELD\(\((\w+) \+ \((\w+) \* (\w+)\)\), (\w+) \*, 0\)', lambda m: f'(({m[4]} *) {m[1]})[{m[2]}]' if int(m[3], 0) == size.get(m[4]) else m[0], s)
    out = [s] if s != src else []
    # M2C_FIELD((a + (i * 4)), T *, 8) = ((T *) (a + 8))[i]
    t = re.sub(r'M2C_FIELD\(\((\w+) \+ \((\w+) \* (\w+)\)\), ([\w ]+?\**) ?\*, (\w+)\)',
               lambda m: f'(({m[4]} *) ((s8 *) {m[1]} + {m[5]}))[{m[2]}]' if int(m[3], 0) == size.get(m[4], 4 if m[4].endswith('*') else 0) else m[0], src)
    return out + ([t] if t != src else [])


def stack_this(src, asm):
    """`func_X()` whose asm has `add r0, sp, #N` before the bl: a constructor / destructor of a stack object that does not
    read its argument (m2c leaves out what the callee does not read)."""
    h = HEAD.search(src)
    if not h:
        return []
    s, changed = src, False
    sites = {}
    lines = [l.split(';')[0].strip() for l in asm.split('\n')]
    for k, l in enumerate(lines):
        m = re.match(r'bl (\w+)$', l)
        if not m:
            continue
        off = None
        for q in reversed(lines[max(0, k - 8):k]):
            if q.startswith(('bl ', 'blx ')) or q.endswith(':'):
                break
            if (r := re.match(r'add r0, sp, #(\w+)$', q)):
                off = int(r[1], 0)
                break
            if re.match(r'\w+ r0,', q):
                break
        sites.setdefault(m[1], []).append(off)
    for name, offs in sites.items():
        cs = calls_of(s, name, HEAD.search(s).end())
        if not any(o is not None for o in offs) or len(cs) != len(offs):
            continue
        for (i, e, a), o in reversed(list(zip(cs, offs))):
            if a or o is None:
                continue
            v = f'sp{o:X}'
            d = re.search(rf'^    [\w ]+?[ *]+{v}(\[\w+\])?;', s, re.M)
            if not d:
                s = declare(s[:i] + v + s[e:], f's32 {v}[1];')
            else:
                s = s[:i] + (v if d[1] else '&' + v) + s[e:]
            changed = True
    return [s] if changed else []


def switches(src):
    """The end of a function in a switch: m2c writes `return;` in each case, `default: return;` first and the empty cases
    last; the games had `break;` and no such case."""
    s = src
    s1 = re.sub(r'^( *)default:\n *return;\n', '', s, flags=re.M)
    s1 = re.sub(r'^( *)default:\n *break;\n', '', s1, flags=re.M)
    s2 = re.sub(r'(?:^ *case [^\n]*:[^\n]*\n)+ *(?:return|break);\n(?= *\}\n)', '', s1, flags=re.M)
    s2 = re.sub(r'^ */\* fallthrough \*/\n(?= *\}\n)', '', s2, flags=re.M)
    out = [s1, s2]
    for x in (s, s1, s2):
        m = re.search(r'^    switch \([^\n]*\{', x, re.M)
        if m and re.search(r'\n    \}\n\}\s*$', x):  # the last statement of a void function
            y = x[m.end():].replace('return;', 'break;')
            out.append(x[:m.end()] + y)
            out.append(re.sub(r'^( *)(break;)\n( *)break;\n', r'\1\2\n', x[:m.end()] + y, flags=re.M))
    # `switch` of one or two cases = if / else if
    return [x for x in dict.fromkeys(out) if x != src]


def lost_case(src, asm):
    """`cmp r0, #8` followed by no branch: a last `case 8:` that does nothing (m2c leaves it out)"""
    L = [l.split(';')[0].strip() for l in asm.split('\n')]
    L = [l for l in L if l and not re.match(r'\.L\w+:$', l)]
    lost = [int(m[1], 0) for a, b in zip(L, L[1:]) if (m := re.match(r'cmp r\d+, #(-?\w+)$', a))
            and not re.match(r'(?:b|mov|mvn|ldr\w*?|str\w*?|add|sub|rsb|cmp|cmn|pop|bx|bl|and|orr|bic|ldm|stm)(?:eq|ne|hs|lo|mi|pl|hi|ls|ge|lt|gt|le)\b', b)]
    out = []
    for m in re.finditer(r'^( *)switch \([^\n]*\{[^\n]*\n', src, re.M):
        end = src.find(f'\n{m[1]}}}', m.end())
        body = src[m.end():end]
        for n in dict.fromkeys(lost):
            if end > 0 and not re.search(rf'case (?:{n}|0x{n:X}):', body):
                out.append(f'{src[:end]}\n{m[1]}case {n}:\n{m[1]}    break;{src[end:]}')
    return out


def float_temp(src):
    """`x += c; if (x > d)` = `t = x + c`-less forms: `t = (x += c)` and `(x += c) > d`"""
    out = []
    for m in re.finditer(rf'^( *)({F}[^\n=]*?, f32 \*, \w+\)) ([-+*/])= ([^\n]*);\n( *(?:if|while) \([^\n]*)', src, re.M):
        if m[2] in m[5]:
            out.append(src[:m.start()] + m[5].replace(m[2], f'({m[2]} {m[3]}= {m[4]})', 1) + src[m.end():])
    return out


def float_split(src):
    """`t = x + 0.5f` calls _fadd(0.5f, x): for _fadd(x, 0.5f) it was `t = x; t += 0.5f` (one place, then all)"""
    rx = re.compile(r'^( *)(var_\w+|temp_\w+) = ([^\n;]*?) ([-+*/]) (-?\d[\w.+-]*f);\n', re.M)
    ok = lambda m: re.search(rf'^    f32 {m[2]};', src, re.M) and m[3].count('(') == m[3].count(')') and m[3] != m[2]  # noqa: E731
    at = [m for m in rx.finditer(src) if ok(m) and m[4] in '+*']
    new = lambda m: f'{m[1]}{m[2]} = {m[3]};\n{m[1]}{m[2]} {m[4]}= {m[5]};\n' if ok(m) and m[4] in '+*' else m[0]  # noqa: E731
    out = [rx.sub(new, src)] if at else []
    # `v = t; ... v = t + 0.5f` = `v += 0.5f`
    for m in at:
        if re.search(rf'^ *{m[2]} = {re.escape(m[3])};', src[:m.start()], re.M):
            out.append(f'{src[:m.start()]}{m[1]}{m[2]} {m[4]}= {m[5]};\n{src[m.end():]}')
    if len(at) > 1:
        out += [src[:m.start()] + new(m) + src[m.end():] for m in at[:6]]
    return out


def field_temp(src):
    """`t = E; x = t; ... t` = `x = E; ... x` (m2c keeps in a variable what the compiler remembers), then `x = x * c` = `x *= c`"""
    out = []
    for m in itertools.islice(re.finditer(rf'^( *)(temp_\w+) = ([^\n]*);\n((?: *[^\n{{}}]*;\n){{0,2}}?) *({F}[^\n=]*\)) = (?:\(\w+\) )?\2;\n', src, re.M), 8):
        rest = src[m.end():]
        stop = re.search(rf'^ *{m[2]} = ', rest, re.M)
        k = stop.start() if stop else len(rest)
        s = f'{src[:m.start()]}{m[4]}{m[1]}{m[5]} = {m[3]};\n' + re.sub(rf'\b{m[2]}\b', lambda _: m[5], rest[:k]) + rest[k:]
        out.append(s)
        t = re.sub(rf'^( *)(temp_\w+) = {re.escape(m[5])} ([-+*/]) ([^\n;]*);\n *{re.escape(m[5])} = (?:\(f32\) )?\2;\n', lambda q: f'{q[1]}{m[5]} {q[3]}= {q[4]};\n', s, flags=re.M)
        if t != s:
            for v in set(re.findall(r'^    f32 (temp_\w+);', t, re.M)):
                if not re.search(rf'^ *{v} = ', t, re.M):
                    t = re.sub(rf'\b{v}\b(?!;)', lambda _: m[5], t)
            out.append(t)
    return out


def for_loops(src, once=False):
    """`v = 0; if (v < n) { do { ... v += 1; } while (v < n); }`, and the same with an early `return` = a `for`"""
    out = []
    cast = r'(?:\([su]\d+\) )?'
    for m in re.finditer(r'^( *)do \{\n((?:[^\n]*\n)*?)\1\} while \(([^\n]*)\);\n', src, re.M):
        c = re.match(rf'{cast}(\w+) (<|<=|>|>=|!=) ([^\n]*)$', m[3]) or re.match(rf'{cast}\((\w+)\) (<|<=|>|>=|!=) ([^\n]*)$', m[3])
        if not c:
            continue
        v, op, end = c.groups()
        step = re.search(rf'^ *({v} (?:\+=|-=) \w+);\n', m[2], re.M)
        init = list(re.finditer(rf'^( *){v} = ([^\n;]*);\n', src[:m.start()], re.M))
        if not step or not init:
            continue
        ini = init[-1]
        body = m[2][:step.start()] + m[2][step.end():]
        between = src[ini.end():m.start()]
        ind = m[1]
        loop = f'for ({v} = {ini[2]}; {v} {op} {end}; {step[1]})'
        g = re.search(r'^( *)if \([^\n]*\) \{\n( *return[^\n]*;\n)\1\}\n$', between, re.M)
        w = re.search(rf'^( *)if \([^\n]*\) \{{\n((?:[^\n{{}}]*;\n)*)$', between, re.M)
        if g:  # `if (n <= 0) return;` before it, the loop is the end of the function
            b = between[:g.start()]
            out.append(f'{src[:ini.start()]}{b}{ind}{loop} {{\n{body}{ind}}}\n{src[m.end():]}')
        elif w and src[m.end():].startswith(f'{w[1]}}}\n'):
            lines = body.splitlines(True)
            less = ''.join(l[4:] if l.startswith('    ') else l for l in lines)
            b = between[:w.start()] + w[2]
            out.append(f'{src[:ini.start()]}{b}{w[1]}{loop} {{\n{less}{w[1]}}}\n{src[m.end() + len(w[1]) + 2:]}')
        elif '{' not in between and '}' not in between:
            out.append(f'{src[:ini.start()]}{between}{ind}{loop} {{\n{body}{ind}}}\n{src[m.end():]}')
    if once:
        return out
    s = src  # all of them
    for _ in range(6):
        if not (r := for_loops(s, True)):
            break
        s = r[0]
    return [*out, s] if out else []


def float_loops(src):
    """`if (x < 0) { do { ... } while (x < 0); }` = `while (x < 0) { ... }`"""
    s = src
    for _ in range(8):
        m = re.search(r'^( *)if \(([^\n]*)\) \{\n\1    do \{\n((?:[^\n]*\n)*?)\1    \} while \(\2\);\n\1\}\n', s, re.M)
        if not m:
            break
        body = ''.join(l[4:] if l.startswith('    ') else l for l in m[3].splitlines(True))
        s = f'{s[:m.start()]}{m[1]}while ({m[2]}) {{\n{body}{m[1]}}}\n{s[m.end():]}'
    return [s] if s != src else []


def guards(src):
    """`if (a) { return X; } BODY return Y; }` = `if (!a) { BODY return Y; } return X; }` and the other way round"""
    out = []
    for m in re.finditer(r'^    if \(([^\n]*)\) \{\n        return([^\n;]*);\n    \}\n', src, re.M):
        end = re.search(r'\n\}\s*$', src)
        body = src[m.end():end.start() + 1]
        if not body.strip():
            continue
        last = body.rstrip().splitlines()[-1]
        if m[2] and not re.match(r'    return ', last):
            continue
        out.append(f'{src[:m.start()]}    if ({negate(m[1])}) {{\n{indent(body)}    }}\n' + (f'    return{m[2]};\n' if m[2] else '') + '}\n')
        if m[2] and (y := re.match(r'    return ([^;]*);$', last)):
            b = body.rstrip().rsplit('\n', 1)[0] + '\n' if '\n' in body.rstrip() else ''
            out.append(f'{src[:m.start()]}    if ({negate(m[1])}) {{\n{indent(b)}        return {y[1]};\n    }} else {{\n        return{m[2]};\n    }}\n}}\n')
            v = declare(f'{src[:m.start()]}    if ({m[1]}) {{\n        ret0 ={m[2]};\n    }} else {{\n{indent(b)}        ret0 = {y[1]};\n    }}\n    return ret0;\n}}\n', 's32 ret0;')
            out.append(v)
    m = re.search(r'^    if \(([^\n]*)\) \{\n((?:(?:     [^\n]*)?\n)*?)    \}\n(    return[^\n;]*;\n)?\}\s*$', src, re.M)
    if m:
        body = ''.join(l[4:] if l.startswith('    ') else l for l in m[2].splitlines(True))
        r = m[3] or '    return;\n'
        out.append(f'{src[:m.start()]}    if ({negate(m[1])}) {{\n    {r}    }}\n{body}' + (m[3] if m[3] and not re.search(r'^    return[^\n]*;\s*$', body.rstrip().splitlines()[-1] if body.strip() else '') else '') + '}\n')
    return out


def two_tests(src):
    """`if (a && b)` = two nested ifs, and back"""
    out = []
    for m in re.finditer(r'^( *)if \(\(([^\n]*?)\) && \(([^\n]*)\)\) \{\n((?:(?:\1 [^\n]*)?\n)*?)\1\}\n(?!\1else)', src, re.M):
        if m[2].count('(') == m[2].count(')'):
            out.append(f'{src[:m.start()]}{m[1]}if ({m[2]}) {{\n{m[1]}    if ({m[3]}) {{\n{indent(m[4])}{m[1]}    }}\n{m[1]}}}\n{src[m.end():]}')
    for m in re.finditer(r'^( *)if \(([^\n]*)\) \{\n\1    if \(([^\n]*)\) \{\n((?:(?:\1     [^\n]*)?\n)*?)\1    \}\n\1\}\n', src, re.M):
        body = ''.join(l[4:] if l.startswith('    ') else l for l in m[4].splitlines(True))
        out.append(f'{src[:m.start()]}{m[1]}if (({m[2]}) && ({m[3]})) {{\n{body}{m[1]}}}\n{src[m.end():]}')
    return out


def inline_temp(src):
    """`t = E; ... t` used once in the next statements: written in place (and one temp at a time)"""
    out = []
    for m in itertools.islice(re.finditer(r'^( *)(temp_\w+) = ([^\n]*);\n', src, re.M), 24):
        rest = src[m.end():]
        n = len(re.findall(rf'\b{m[2]}\b', src))
        u = re.search(rf'\b{m[2]}\b', rest)
        if n == 3 and u and rest[:u.start()].count('\n') <= 3 and '{' not in rest[:u.start()]:  # declaration, value, one use
            e = m[3] if re.fullmatch(r'\w+|\w+\([^()]*\)|M2C_FIELD\([^()]*\)', m[3]) else f'({m[3]})'
            out.append(src[:m.start()] + rest[:u.start()] + e + rest[u.end():])
    return out


def table_width(src):
    out = []
    for t in ('u16', 's16', 'u8', 's8', 's32'):
        new = re.sub(r'(?<![\w)])\*\((&data_\w+) \+ (\w+)\)', rf'*({t} *) ((s8 *) \1 + \2)', src)
        if new == src:
            break
        out.append(new)
    return out


def split_sum(src):
    out = []
    for m in re.finditer(r'^( +)(\w+) = ([^\n=]*);$', src, re.M):
        i, v, e = m.groups()
        d = 0
        for k, c in enumerate(e):
            d += (c in '([') - (c in ')]')
            if not d and e[k:k + 3] in (' + ', ' - ', ' | ', ' & '):
                a, op, b = e[:k], e[k + 1], e[k + 3:]
                out.append(src.replace(m[0], f'{i}{v} = {a};\n{i}{v} = {v} {op} ({b});', 1))
                if op != '-':
                    out.append(src.replace(m[0], f'{i}{v} = {b};\n{i}{v} = {v} {op} ({a});', 1))
                break
        if len(out) > 24:
            break
    return out


SIZES = {'s8': 1, 'u8': 1, 's16': 2, 'u16': 2, 's32': 4, 'u32': 4}


def typed_index(src):
    """`*(s16 *) ((s8 *) &X + (i * 2))` = `((s16 *) &X)[i]`: mwcc turns the byte form into a pointer that steps through the
    loop and keeps the index of the typed one (Cooking Mama, 2026-12-24: looked like another -O level)."""
    def one(s):
        s = re.sub(r'^( *)(\w+) = \(s32\) \((\w+ \* \w+)\);$', r'\1\2 = \3;', s, flags=re.M)
        # the offset kept in a temporary, the index perhaps already stepped
        rx, at = re.compile(r'^( *)(\w+) = (\w+) \* (\w+);\n(?:( *)\3 \+= 1;\n)?', re.M), 0
        while (m := rx.search(s, at)):
            at = m.start() + 1
            ind, t, v, k = m[1], m[2], m[3], m[4]
            rest = s[m.end():]
            if len(re.findall(rf'^ *{t} = ', s, re.M)) != 1 or not re.search(rf'\+ \(?{t}\)', rest):
                continue
            if m[5] is None and re.search(rf'^ *{v} (?:=|\+=|-=) [\s\S]*\b{t}\b', rest, re.M):
                continue
            lines = rest.splitlines(True)
            use = [i for i, l in enumerate(lines) if re.search(rf'\b{t}\b', l)]
            if m[5] is not None:
                if any(re.search(rf'\b{v}\b', l) or l.strip() == '}' and len(l) - len(l.lstrip()) < len(ind) for l in lines[:use[-1] + 1]):
                    continue
                n = use[-1] + 1
                while n < len(lines) and len(lines[n]) - len(lines[n].lstrip()) > len(ind):
                    n += 1
                lines.insert(n, f'{ind}{v} += 1;\n')
            s = s[:m.start()] + re.sub(rf'\b{t}\b', f'({v} * {k})', ''.join(lines))
        s = re.sub(r'\*\(\((M2C_UNK|[su](?:8|16|32)) \*\) ?(\(\([su]8 \*\) ?&?\w+ \+ \([^()]*\)\))\)',
                   lambda m: f"*({'s32' if m[1] == 'M2C_UNK' else m[1]} *) {m[2]}", s)
        at = 0
        while (m := re.compile(r'\*\(([su](?:8|16|32)) \*\) ?\(').search(s, at)):
            at, d, e = m.end(), 1, m.end()
            while d and e < len(s):
                d += (s[e] == '(') - (s[e] == ')')
                e += 1
            z = SIZES[m[1]]
            g = re.fullmatch(r'\([su]8 \*\) ?(&?\w+) \+ (.+)', s[m.end():e - 1])
            if not g:
                continue
            x = g[2]
            while x[0] == '(' and balanced(x, 0) == len(x):
                x = x[1:-1]
            q = re.fullmatch(r'(.+) \* (0x\w+|\d+)', x)
            if q and not int(q[2], 0) % z and (re.fullmatch(r'\w+', q[1]) or re.fullmatch(ATOM, q[1])):
                k = int(q[2], 0) // z
                s = f'{s[:m.start()]}(({m[1]} *) {g[1]})[{q[1]}{"" if k == 1 else f" * {k}"}]{s[e:]}'
        return s
    out = [one(src)]
    out += [y for x in for_loops(src)[-1:] for y in [one(x)]]
    return out + [y for x in out[:1] for y in for_loops(x)[-1:]]


def ptr_scale(src):
    """m2c counts in bytes, C in elements: `s32 *p; p += 4; p + (i * 0x10)`"""
    ptr = {m[2]: SIZES.get(m[1], 4) for m in re.finditer(r'\b(M2C_UNK|[su](?:8|16|32)) \*(\w+)(?:;|\)|,| =)', src)}
    ptr.update({m[2]: 4 for m in re.finditer(r'\b(\w+) \*\*+(\w+)(?:;|\)|,)', src)})
    s = src
    for v, z in ptr.items():
        if z < 2:
            continue

        def div(m):
            k = int(m[3], 0)
            return f'{m[1]}{m[2]}{k // z}' if k and not k % z else m[0]
        s = re.sub(rf'^( *{v})( [+-]= )(\w+)(?=;)', lambda m: div(m) if m[3][0].isdigit() else m[0], s, flags=re.M)
        s = re.sub(rf'(\b{v} \+ \(?\w+)( \* )(0x\w+|\d+)\b', div, s)
    return [s]


def list_walk(src):
    """`loop_3: if (c) { p = next; goto loop_3; } REST` = `for (;;) { if (!c) { REST; break; } p = next; }` or `while (c)`"""
    out = []
    for m in re.finditer(r'^(loop_\w+):\n( *)if \(([^\n]*)\) \{\n((?:[^\n]*\n)*?) *goto \1;\n\2\}\n', src, re.M):
        ind, c, body, rest = m[2], m[3], m[4], src[m.end():]
        n = negate(c)
        out.append(f'{src[:m.start()]}{ind}while ({c}) {{\n{body}{ind}}}\n{rest}')
        end = re.search(r'^( *return[^\n]*;\n)?\}\n', rest, re.M)
        if end:
            k = rest[:end.start()]
            if '{' in k:
                cut = k.rfind('\n', 0, k.index('{')) + 1
            else:
                cut = len(k)
            ends = [e.end() for e in re.finditer(rf'^{ind}[^ \n][^\n]*;\n', k, re.M)][-6:]
            for q in dict.fromkeys((len(k), cut, *ends)):
                out.append(f'{src[:m.start()]}{ind}for (;;) {{\n{ind}    if ({n}) {{\n{indent(indent(k[:q]))}{ind}        break;\n{ind}    }}\n{body}{ind}}}\n{k[q:]}{rest[end.start():]}')
            out.append(f'{src[:m.start()]}{ind}for (;;) {{\n{ind}    if ({n}) {{\n{indent(indent(rest[:end.start()] + (end[1] or ind + "return;" + chr(10))))}{ind}    }}\n{body}{ind}}}\n}}\n{rest[end.end():]}')
    return out


def no_args(src):
    """every argument less: registers that only happened to be alive"""
    out = []
    for m in re.finditer(r'(?<=[ (=])(func_\w+)\(([^()\n]+)\)(?=[;) ])', src):
        if ' ' in m[2] and re.match(r'(?:void|[su]\d+|M2C_UNK) ', m[2]):
            continue
        out.append(src[:m.start()] + f'{m[1]}()' + src[m.end():])
    return out[:12]


def unsigned_shift(src):
    """`lsr` on a u16 field: `(u16) x >> 1` = `(u32) x >> 1`"""
    out = [src[:m.start()] + '(u32) ' + src[m.start() + 6:] for m in re.finditer(r'\(u16\) (?=M2C_FIELD\([^;]*?\) >> )', src)]
    return out[:8]


def compound(src):
    """`t = F(a); if (t > K) F(a) = (u16) (t - N);` = `F(a) -= N;`"""
    out, s = [], src
    for m in re.finditer(r'^( *)(M2C_FIELD\([^;\n]*\)|\*\w+) = (?:\([su]\d+\) )?\(?(\w+) ([-+|&^]) ([^;\n]*?)\)?;$', src, re.M):
        lhs, t = m[2], m[3]
        if not re.search(rf'^ *{t} = (?:\(\w+\) )?{re.escape(lhs)};', src, re.M) or m[5].count('(') != m[5].count(')'):
            continue
        new = f'{m[1]}{lhs} {m[4]}= {m[5]};'
        out.append(src.replace(m[0], new, 1))
        s = s.replace(m[0], new, 1)
        d = re.search(rf'^ *{t} = (?:\(\w+\) )?{re.escape(lhs)};\n', s, re.M)
        out.append(re.sub(rf'\b{t}\b(?!;$)', lhs, s[:d.start()] + s[d.end():]).replace(f' {lhs};\n', f' {t};\n', 1))
    return [*out, s] if out else []


def swap_lines(src):
    """two plain assignments next to each other, the other way round (the first one computed takes the first register)"""
    out, l = [], src.splitlines(True)
    a = re.compile(r'^ *(\w+) = [^\n]*;\n$')
    for i in range(len(l) - 1):
        x, y = a.match(l[i]), a.match(l[i + 1])
        if x and y and not re.search(rf'\b{x[1]}\b', l[i + 1]) and not re.search(rf'\b{y[1]}\b', l[i]):
            out.append(''.join(l[:i] + [l[i + 1], l[i]] + l[i + 2:]))
    return out[:16]


PAREN = r'\([^()]*\)'
for _i in range(7):
    PAREN = rf'\((?:[^()]|{PAREN})*\)' if _i == 0 else PAREN.replace(r'\([^()]*\)', r'\((?:[^()]|\([^()]*\))*\)', 1)
ATOM = rf'(?:M2C_FIELD{PAREN}|\w+(?:{PAREN})?|{PAREN})'


def arith(src):
    """Signed divisions and remainders that m2c leaves as the instructions: magic numbers with the `add` of a negative
    multiplier, the sign bit added twice, `x % 2^n` (rsb / ror), `x / 2^n`."""
    def num(x):
        return int(x, 0)

    def magic(m):
        k, x, n = num(m['k']), m['x'], num(m['n'])
        d = round(2 ** (32 + n) / k)
        return f'({x} / {d})' if d > 1 and abs(d * k - 2 ** (32 + n)) < 2 ** (n + 2) else m[0]
    s = src
    s = re.sub(rf'\((?:\(u32\) )?{ATOM} >> 0x1F\) \+ \(\(s32\) \((?:{ATOM} \+ MULT_HI\((?P<k>0x\w+), (?P<x>{ATOM})\)|MULT_HI\((?P<k2>0x\w+), (?P<x2>{ATOM})\) \+ {ATOM})\) >> (?P<n>\w+)\)',
               lambda m: magic({'k': m['k'] or m['k2'], 'x': m['x'] or m['x2'], 'n': m['n'], 0: m[0]}), s)
    s = re.sub(rf'(\({ATOM} / \d+\)) \+ \((?:\(u32\) )?{ATOM} >> 0x1F\)', r'\1', s)
    s = re.sub(rf'\(({ATOM} / \d+)\)(?= [*+)-])', r'(\1)', s)
    for _ in range(3):  # x - (d * (x / d)), the parentheses doubled or not
        s = re.sub(r'\(\(([^()]*(?:\([^()]*\))?[^()]*)\)\)', lambda m: f'({m[1]})' if ' / ' in m[1] else m[0], s)
        s = re.sub(rf'({ATOM}) - \((0x\w+|\d+) \* \(({ATOM}) / (\d+)\)\)', lambda m: f'({m[1]} % {m[4]})' if num(m[2]) == int(m[4]) else m[0], s)
    s = re.sub(rf'{ATOM} \+ ROTATE_RIGHT\(\(({ATOM}) << (0x\w+)\) - {ATOM}, \2\)', lambda m: f'({m[1]} % {1 << (32 - num(m[2]))})', s)

    def half(m):
        n, d = num(m['n']), 32 - num(m['r'])  # `x / 32 >> 4` is one shift by 9
        ok = 0 < d <= n and (num(m['q']) == d - 1 if m['q'] else d == 1)
        v = f"((s32) {m['x']} / {1 << d})"
        return (v if n == d else f'({v} >> {n - d})') if ok else m[0]
    s = re.sub(rf'\(s32\) \((?P<x>{ATOM}) \+ \((?:\(u32\) )?(?:\({ATOM} >> (?P<q>\w+)\)|{ATOM}) >> (?P<r>0x\w+)\)\) >> (?P<n>\w+)', half, s)
    if s == src:
        return []
    out = [s]
    # `q = x / 30; t = x - 30 * q` in two lines: the sign temporaries are unused now
    sg = re.sub(r'\bu32 (temp_\w+|var_\w+);', r's32 \1;', s)
    if sg != s:
        out.append(sg)
    return out


def table(src):
    """`*(&data_X + (i * 4))`: bytes again, in elements of the declared type"""
    ext = {m[2]: SIZES.get(m[1], 4) for m in re.finditer(r'^extern (\w+) (\w+)(?:\[\w*\])?;', src, re.M)}

    def one(m):
        z, k = ext.get(m[1]), int(m[3], 0)
        return f'(&{m[1]})[{m[2]}{"" if k == z else f" * {k // z}"}]' if z and not k % z else m[0]
    s = re.sub(rf'\*\(&(\w+) \+ \(({ATOM}) \* (0x\w+|\d+)\)\)', one, src)
    return [s] if s != src else []


def words_copy(src):
    """word after word from the same place to the same place = one struct copy (ldm / stm)"""
    line = re.compile(r'^( *)M2C_FIELD\((&?\w+), s32 \*, (\w+)\) = (?:\(s32\) )?M2C_FIELD\((&?\w+), s32 \*, (\w+)\);\n')
    l, out, i, sizes = src.splitlines(True), [], 0, set()
    while i < len(l):
        n, m = 0, line.match(l[i])
        if m:
            a, b = int(m[3], 0), int(m[5], 0)
            while i + n < len(l) and (g := line.match(l[i + n])) and (g[2], g[4]) == (m[2], m[4]) and (int(g[3], 0), int(g[5], 0)) == (a + 4 * n, b + 4 * n):
                n += 1
        if n >= 3:
            sizes.add(n)
            out.append(f'{m[1]}*(Words{n} *) ((s8 *) {m[2]} + {a}) = *(Words{n} *) ((s8 *) {m[4]} + {b});\n')
            i += n
        else:
            out.append(l[i])
            i += 1
    if not sizes:
        return []
    k = next(j for j, x in enumerate(out) if x.startswith('#include'))
    out.insert(k + 1, ''.join(f'typedef struct {{ s32 w[{n}]; }} Words{n};\n' for n in sorted(sizes)))
    return [''.join(out)]


def call_consts(asm):
    """{function: [constants given to r0-r3 / the stack at each call, in order]}, None = not a constant"""
    out, regs, stack = {}, {}, {}
    pool = dict(re.findall(r'^(\.L_\w+): \.word (\S+)$', asm, re.M))
    for line in asm.splitlines():
        line = line.split(';')[0].strip()
        if line.endswith(':') or line.startswith('.L'):
            regs, stack = {}, {}
            continue
        if m := re.match(r'(?:bl|blx) (\w+)', line):
            args = []
            for r in ('r0', 'r1', 'r2', 'r3'):
                if r not in regs:
                    break
                args.append(regs[r])
            if len(args) == 4:
                k = 0
                while k in stack:
                    args.append(stack[k])
                    k += 4
            out.setdefault(m[1], []).append(args)
            regs, stack = {}, {}
        elif m := re.match(r'mov (\w+), #(-?\w+)$', line):
            regs[m[1]] = int(m[2], 0)
        elif m := re.match(r'mvn (\w+), #(\w+)$', line):
            regs[m[1]] = ~int(m[2], 0)
        elif (m := re.match(r'ldr (\w+), (\.L_\w+)$', line)) and m[2] in pool:
            w = pool[m[2]]
            regs[m[1]] = int(w, 0) if re.match(r'-?\d', w) else f'&{w}' if re.fullmatch(r'\w+', w) else None
        elif m := re.match(r'str (\w+), \[sp(?:, #(\w+))?\]', line):
            stack[int(m[2] or '0', 0)] = regs.get(m[1])
        elif m := re.match(r'(?:b|bx|pop)\w* ', line):
            pass
        elif (m := re.match(r'\w+ (\w+),', line)) and not line.startswith(('cmp', 'tst', 'cmn', 'str')):
            regs[m[1]] = None
    return out


def set_regs(asm):
    """{function: [how many of r0-r3 are written after the call before, at each call]}, None when there is no call before"""
    out, regs, first = {}, set(), True
    for line in asm.splitlines():
        line = line.split(';')[0].strip()
        if m := re.match(r'(?:bl|blx) (\w+)', line):
            n = next((i for i in range(4) if f'r{i}' not in regs), 4)
            out.setdefault(m[1], []).append(None if first else n)
            regs, first = {'r0'}, False  # r0: the result of this call may go straight to the next
        elif m := re.match(r'(?!cmp|tst|cmn|str|b|pop|push|stm)\w+ (r[0-3]),', line):
            regs.add(m[1])
        elif line.startswith('ldm'):
            regs |= set(re.findall(r'r[0-3]', line.split('{')[-1]))
    return out


def phantom(src, asm):
    """arguments nobody loads: r1-r3 after another call hold nothing, `f(x, arg1)` was `f(x)`"""
    out, s = [], src
    for name, sites in set_regs(asm).items():
        found = [m for m in re.finditer(rf'(?<![\w&]){name}(?=\()', src) if not re.match(r'(?:extern )?(?:void|[su]\d+|M2C_UNK)[ *]', src[src.rfind('\n', 0, m.start()) + 1:m.start()])]
        if len(found) != len(sites):
            continue
        for m, n in zip(found, sites):
            e = balanced(src, m.end())
            have = [a.strip() for a in split_args(src[m.end() + 1:e - 1]) if a.strip()]
            if n is not None and len(have) > n:
                out.append((m.end(), e, f"({', '.join(have[:n])})"))
    for a, e, new in sorted(out, reverse=True):
        s = s[:a] + new + s[e:]
    return [s] if out else []


def const_args(src, asm):
    """The constants the code loads right before a call are arguments: a draft that lost them gets them back."""
    calls = call_consts(asm)
    out, s, shift = [], src, 0
    for name, sites in calls.items():
        found = [m for m in re.finditer(rf'(?<![\w&]){name}(?=\()', src) if not re.match(r'(?:extern )?(?:void|[su]\d+|M2C_UNK)[ *]', src[src.rfind('\n', 0, m.start()) + 1:m.start()])]
        if len(found) != len(sites):
            most = [max(sites, key=len)] * len(found) if len({tuple(x) for x in sites}) == 1 else None
            if not most:
                continue
            sites = most
        for m, want in reversed(list(zip(found, sites))):
            e = balanced(src, m.end())
            have = [a for a in split_args(src[m.end() + 1:e - 1]) if a.strip()]
            want = want[:next((i for i in range(len(have), len(want)) if want[i] is None), len(want))]
            if len(have) >= len(want):
                continue
            new = f"({', '.join([a.strip() for a in have] + [str(w) for w in want[len(have):]])})"
            out.append((m.end(), e, new))
    if not out:
        return []
    known = set(re.findall(r'\b(?:data|func)_\w+', src))
    more = sorted({n for _, _, new in out for n in re.findall(r'&(\w+)', new)} - known)
    head = src.rfind('#include')
    head = src.index('\n', head) + 1
    ext = ''.join(f'extern M2C_UNK {n};\n' if n.startswith('data') else f'void {n}();\n' for n in more)
    for a, e, new in sorted(out, reverse=True):
        s = s[:a] + new + s[e:]
    return [x[:head] + ext + x[head:] for x in [s] + [src[:a] + new + src[e:] for a, e, new in out[:6]]]


def wide_temps(src):
    """a temporary that m2c made narrow: the register holds the whole word"""
    decl = [m for m in re.finditer(r'^    [su](?:8|16) ((?:temp|var)_\w+);$', src, re.M)]
    if not decl:
        return []
    full = re.sub(r'^    [su](?:8|16) ((?:temp|var)_\w+);$', r'    s32 \1;', src, flags=re.M)
    return [full] + [src[:m.start()] + f'    s32 {m[1]};' + src[m.end():] for m in decl[:10]]


def deref_type(src):
    """`*(a + ((s8 *) &X + b))` reads a byte: the word of the table"""
    s = re.sub(rf'(?<![\w)])\*(\({ATOM} \+ \(\([su]8 \*\) ?&?\w+ \+ {ATOM}\)\))', r'*(s32 *) \1', src)
    s2 = re.sub(rf'(?<![\w)])\*(\({ATOM} \+ \(\([su]8 \*\) ?&?\w+ \+ {ATOM}\)\))', r'*(s16 *) \1', src)
    return [x for x in (s, s2) if x != src]


def stack_half(src):
    return [re.sub(r'(?<![\w)] )\((sp\w+)\)\[', rf'(({t} *) \1)[', src) for t in ('s16', 'u16', 's8', 'u8') if re.search(r'\(sp\w+\)\[', src)]


def goto_do(src):
    """`loop_2: BODY  v += 1; if (v >= K) { REST } goto loop_2;` = `do { BODY v += 1; } while (v < K); REST`, inside out"""
    s = src
    for _ in range(6):
        hit = False
        for lab in list(re.finditer(r'^(loop_\w+):\n', s, re.M))[::-1]:
            if len(re.findall(rf'\bgoto {lab[1]};', s)) != 1:
                continue
            m = re.search(rf'^( *)if \(([^\n]*)\) \{{\n((?:(?!\1\}})[^\n]*\n)*)\1\}}\n\1goto {lab[1]};\n', s[lab.end():], re.M)
            if m:
                body, rest = s[lab.end():lab.end() + m.start()], re.sub(r'^    ', '', m[3], flags=re.M)
                cond, ind = negate(m[2]), m[1]
            else:
                m = re.search(rf'^( *)if \(([^\n]*)\) \{{\n\1    goto {lab[1]};\n\1\}}\n', s[lab.end():], re.M)
                if not m:
                    continue
                body, rest, cond, ind = s[lab.end():lab.end() + m.start()], '', m[2], m[1]
            if re.search(rf'^ {{0,{max(len(ind) - 1, 0)}}}\S', body, re.M) or body.count('{') != body.count('}'):
                continue
            s = f'{s[:lab.start()]}{ind}do {{\n{indent(body)}{ind}}} while ({cond});\n{rest}{s[lab.end() + m.end():]}'
            hit = True
            break
        if not hit:
            break
    return [s, *for_loops(s)[-1:]] if s != src else []


def zero_first(src, asm):
    """a state machine: `if (x == 1) { } else if (x == 3) { } else { A }` where the code tests 0 first =
    `if (x != 0) { if (x == 1) { return; } ... return; } A`"""
    out = []
    if not re.search(r'cmp (\w+), #0x0\n\s+b(?:eq|le) \S+\n\s+cmp \1, #', asm):
        return []
    for m in re.finditer(r'^( *)if \((?:\([su]\d+\) )?(\w+) == \w+\) \{\n', src, re.M):
        ind, v = m[1], m[2]
        pos, arms = m.end(), []
        while True:
            e = re.compile(rf'^{ind}\}}( else if \([^\n]*\) \{{| else \{{|)\n', re.M).search(src, pos)
            if not e or not e[1]:
                break
            arms.append(e)
            pos = e.end()
            if e[1] == ' else {':
                e = re.compile(rf'^{ind}\}}\n', re.M).search(src, pos)
                break
        if not e or not arms or arms[-1][1] != ' else {':
            continue
        head, last = src[m.start():arms[-1].start()] + f'{ind}}}\n', src[arms[-1].end():e.start()]
        tail = src[e.end():]
        for op in ('!=', '>'):
            for ret in ((f'{ind}    return;\n'), ''):
                out.append(f'{src[:m.start()]}{ind}if ({v} {op} 0) {{\n{indent(head)}{ret}{ind}}} else {{\n{last}{ind}}}\n{tail}')
            less = re.sub(r'^    ', '', last, flags=re.M)
            out.append(f'{src[:m.start()]}{ind}if ({v} {op} 0) {{\n{indent(head)}{ind}    return;\n{ind}}}\n{less}{tail}')
        # the arms in their order, zero as the first one
        out.append(f'{src[:m.start()]}{ind}if ({v} == 0) {{\n{last}{ind}}} else {head.lstrip()}{tail}')
        cases = [(m, m.end())] + [(a, a.end()) for a in arms]
        parts = []
        for (a, st), (b, _) in zip(cases, cases[1:]):
            c = re.search(rf'{v} == (\w+)', a[0])
            if not c:
                parts = []
                break
            parts.append(f'{ind}case {c[1]}:\n{src[st:b.start()]}{ind}    break;\n')
        if parts:
            for zero in ('case 0', 'default'):
                z = f'{ind}{zero}:\n{last}{ind}    break;\n'
                out += [f'{src[:m.start()]}{ind}switch ({v}) {{\n{x}{ind}}}\n{tail}' for x in (z + ''.join(parts), ''.join(parts) + z)]
    return out


def array_decl(src):
    """`((s16 *) &X)[i]` with `extern M2C_UNK X;` = `X[i]` with `extern s16 X[];`: the address of a declared array is loaded
    earlier than that of a cast object (every use of the sine table of Cooking Mama)"""
    out, s = [], src
    for x in dict.fromkeys(re.findall(r'\(\([su]\d+ \*\) &(\w+)\)\[', src)):
        ty = re.findall(rf'\(\(([su]\d+) \*\) &{x}\)\[', s)
        d = re.search(rf'^extern [^;\n]*\b{x}(?:\[\w*\])?;', s, re.M)
        if not ty or not d:
            continue
        ty = max(set(ty), key=ty.count)
        s = s[:d.start()] + f'extern {ty} {x}[];' + s[d.end():]
        s = s.replace(f'(({ty} *) &{x})[', f'{x}[')
        s = re.sub(rf'&{x}\b(?!\[)', x, s)
        out.append(s)
    return out[::-1]


RAND = """typedef struct { u32 x; u32 mul; u32 add; } RandCtx;
static inline u16 rand_max(RandCtx *c, u32 max) {
    u16 r;
    c->x = c->mul * c->x + c->add;
    if (max == 0) {
        r = (u16) (c->x >> 0x10);
    } else {
        r = (u16) (((c->x >> 0x10) * max) >> 0x10);
    }
    return r;
}
"""


def rand_inline(src):
    """`t = f(); *t = t[1] * *t + t[2]; (u16) (((*t >> 0x10) * K) >> 0x10)` = the linear congruential generator, an inline
    function: its own locals change the registers around it (Cooking Mama: 100 open functions)"""
    s, at, head = src, 0, None
    s = re.sub(r'(M2C_FIELD\(\w+, u32 \*, 0\) >> 0x10\)) << (0x\w+|\d+)\)', lambda m: f'{m[1]} * {1 << int(m[2], 0)})', s)
    step = re.compile(r'^( *)M2C_FIELD\((\w+), [su]32 \*, 0\) = (?:\([su]32\) )?\(\(M2C_FIELD\(\2, [su]32 \*, 4\) \* M2C_FIELD\(\2, [su]32 \*, 0\)\) \+ M2C_FIELD\(\2, [su]32 \*, 8\)\);\n', re.M)
    n = 0
    while (m := step.search(s, at)):
        at, v = m.end(), m[2]
        x = rf'(?:\(u32\) )?M2C_FIELD\({v}, [su]32 \*, 0\)'
        two = re.compile(rf'^( *)if \((\w+) == 0\) \{{\n *(\w+) = (?:\(\w+\) )*\(?{x} >> 0x10\)?;\n\1\}} else \{{\n *\3 = \(u16\) \(\(u32\) \(\({x} >> 0x10\) \* \2\) >> 0x10\);\n\1\}}\n', re.M).match(s, at)
        if two:
            s = f'{s[:m.start()]}{two[1]}{two[3]} = rand_max((RandCtx *) {v}, {two[2]});\n{s[two.end():]}'
            n += 1
            at = m.start()
            continue
        use = re.compile(rf'(?:\(u16\) )?\((?:\(u32\) )?\(\({x} >> 0x10\) \* ({ATOM})\) >> 0x10\)').search(s, at)
        other = re.compile(rf'^ *{v} = ', re.M).search(s, at)
        case = re.compile(rf'^( *)switch \((\w+)\) \{{\n\1default:\n *(\w+) = \(u16\) \(\(u32\) \(\({x} >> 0x10\) \* \2\) >> 0x10\);\n *break;\n\1case 0:\n *\3 = [^\n]*{v}[^\n]*;\n(?: *break;\n)?\1\}}\n', re.M).search(s, at)
        if case and (not other or case.start() < other.start()) and (not use or case.start() <= use.start()):
            s = f'{s[:m.start()]}{s[m.end():case.start()]}{case[1]}{case[3]} = rand_max((RandCtx *) {v}, {case[2]});\n{s[case.end():]}'
            n += 1
            at = m.start()
            continue
        if not use or other and other.start() < use.start():
            continue
        s = s[:m.start()] + s[m.end():use.start()] + f'rand_max((RandCtx *) {v}, {use[1]})' + s[use.end():]
        n += 1
        at = m.start()
    if not n:
        return []
    # the context straight in the argument when it is used once
    t = s
    for m in list(re.finditer(r'^ *(\w+) = ((?:\(void \*\) )?func_\w+\(\));\n', s, re.M)):
        d = re.compile(rf'^ *{m[1]} = |\b{m[1]}\b', re.M)
        nxt = d.search(s, m.end())
        if nxt and s[:nxt.start()].endswith('rand_max((RandCtx *) '):
            again = d.search(s, nxt.end())
            if not again or again[0].endswith(' = '):
                t = t.replace(m[0] + s[m.end():nxt.end()], s[m.end():nxt.start()] + m[2].replace('(void *) ', ''), 1)
    k = src.index('\n', src.rfind('#include')) + 1
    return [x[:k] + RAND + x[k:] for x in dict.fromkeys((t, s))]


def index_inline(src):
    """`t = i + 0x3A; X[t] ... X[t]` = `X[(u32) (i + 0x3A)] ... X[(u32) (i + 0x3A)]`: mwcc makes the common value itself and
    gives it another register than a variable; signed, it would fold the constant into the address (Cooking Mama)"""
    out, s = [], src
    for m in list(re.finditer(r'^ *(\w+) = (?:\(s32\) )?\(?(\w+ \+ (?:0x\w+|\d+))\)?;\n', src, re.M)):
        v, e = m[1], m[2]
        if len(re.findall(rf'^ *{v} (?:=|[-+]=) ', src, re.M)) != 1:
            continue
        uses = len(re.findall(rf'\b{v}\b', src)) - 2  # the declaration, this line
        idx = len(re.findall(rf'\[{v}\]', src))
        off = len(re.findall(rf'\({v} \* (?:0x\w+|\d+)\)', src))
        if uses < 1 or idx + off == 0:
            continue
        for cast in ('(u32) ', ''):
            new = re.sub(rf'\b{v}\b', f'({cast}({e}))' if cast else f'({e})', s.replace(m[0], '', 1))
            new = re.sub(rf'^    \w+ \({re.escape(cast) if cast else ""}\({re.escape(e)}\)\)?;\n' if cast else rf'^    \w+ \({re.escape(e)}\);\n', '', new, flags=re.M)
            new = new.replace(f'[({cast}({e}))]', f'[{cast}({e})]')
            out.append(new)
            if cast:
                s = new
    return [s, *out] if out else []


def struct_table(src):
    """`(s8 *) &X + i * 0x2C` = `&((Rec2C *) &X)[i]`: a table of structures (the address is computed or stepped as an element)"""
    sizes = set()

    def one(m):
        k = int(m['k'], 0)
        if k < 6 or k in (8, 16) and False:
            return m[0]
        sizes.add(k)
        return f"(s8 *) &((Rec{k:X} *) {m['x']})[{m['v']}]"
    s = re.sub(rf"\([su]8 \*\) ?(?P<x>&?data_\w+) \+ \(?(?P<v>{ATOM}) \* (?P<k>0x\w+|\d+)\b(?:(?<=\w)\))?", lambda m: one(m) if m[0].count('(') == m[0].count(')') else m[0], src)
    if not sizes:
        return []
    k = src.index('\n', src.rfind('#include')) + 1
    head = ''.join(f'typedef struct {{ s32 w[{n // 4}]; }} Rec{n:X};\n' if n % 4 == 0 else f'typedef struct {{ s16 h[{n // 2}]; }} Rec{n:X};\n' if n % 2 == 0 else f'typedef struct {{ u8 b[{n}]; }} Rec{n:X};\n' for n in sorted(sizes))
    return [s[:k] + head + s[k:]]


def back(s, i):
    """i just after a ')' or a word -> where that operand starts"""
    while i > 0:
        if s[i - 1] == ')':
            i, d = i - 1, 1
            while d and i > 0:
                i -= 1
                d += (s[i] == ')') - (s[i] == '(')
        elif re.match(r'\w', s[i - 1]):
            while i > 0 and re.match(r'\w', s[i - 1]):
                i -= 1
        else:
            return i
        if i == 0 or not re.match(r'[\w)]', s[i - 1]):
            return i
    return i


def signed_div(src):
    """`((u32) X >> 0x1F) + (Y / 9)` = the sign fix of a signed division, `Y / 9`; `Y - 9 * (Y / 9)` = `Y % 9`"""
    s, at = src, 0
    while (m := re.compile(r' >> 0x1F\) \+ \(').search(s, at)):
        at = m.end()
        a, d = m.start(), 1
        while d and a > 0:
            a -= 1
            d += (s[a] == ')') - (s[a] == '(')
        e = balanced(s, m.end() - 1)
        q = re.fullmatch(r'\((.+) / (0x\w+|\d+)\)', s[m.end() - 1:e]) if e > 0 else None
        if not q or d:
            continue
        x = s[a + 1:m.start()].replace('(u32) ', '')
        cast = '(s32) ' if re.search(rf'^    u32 {re.escape(q[1])};', s, re.M) or ' u32 *' in q[1] else ''
        s = f'{s[:a]}({cast}{q[1]} / {q[2]}){s[e:]}'
        at = a
        del x
    for _ in range(4):
        # one pair of parentheses too many around a quotient
        s = re.sub(r'\((\(((?:[^()]|\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))+) / (?:0x\w+|\d+)\))\)', r'\1', s)
        # v - K * (Y / K)
        m = re.search(r'\b(\w+) - \((0x\w+|\d+) \* \((?:\(s32\) )?((?:[^()]|\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))+) / (0x\w+|\d+)\)\)', s)
        if not m or int(m[2], 0) != int(m[4], 0):
            break
        s = f'{s[:m.start()]}(s32) {m[1]} % {m[4]}{s[m.end():]}'
    s = re.sub(r'^ *\w+ = 0x(?:38E38E39|55555556|66666667|2AAAAAAB|51EB851F|92492493|88888889);\n', '', s, flags=re.M)
    return [s] if s != src else []


def copy_tail(src):
    """`*(Copy112 *) d = *(Copy112 *) s;` then two words by hand = one copy of 120 bytes: ldm / stm finish it"""
    l, i, sizes = src.splitlines(True), 0, set()
    while i < len(l):
        m = re.match(r'^( *)\*\(Copy(\d+) \*\) (.+) = \*\(Copy\2 \*\) (.+);$', l[i].rstrip())
        n = 0
        if m:
            d, s, off = m[3].strip('()'), m[4].strip('()'), 0
            for j in range(i + 1, min(i + 4, len(l))):
                g = re.match(r'^ *M2C_FIELD\((.+), [su](8|16|32) \*, (\w+)\) = (?:\(\w+\) )?M2C_FIELD\((.+), [su]\2 \*, (\w+)\);$', l[j].rstrip())
                w = re.match(r'^ *\*\(Copy(\d+) \*\) (.+) = \*\(Copy\1 \*\) (.+);$', l[j].rstrip())
                if w and w[2].strip('()') == d and w[3].strip('()') == s:
                    off += int(w[1])
                elif g and g[1].strip('()') == d and g[4].strip('()') == s and g[3] == g[5]:
                    off += int(g[2]) // 8
                else:
                    break
                n += 1
            if n:
                k = int(m[2]) + off
                sizes.add(k)
                l[i:i + n + 1] = [f'{m[1]}*(Copy{k} *) {m[3]} = *(Copy{k} *) {m[4]};\n']
        i += 1
    if not sizes:
        return []
    k = next(j for j, x in enumerate(l) if x.startswith('#include'))
    l.insert(k + 1, ''.join(f'typedef struct {{\n    {"s32 w" if n % 4 == 0 else "s16 h" if n % 2 == 0 else "u8 b"}[{n // 4 if n % 4 == 0 else n // 2 if n % 2 == 0 else n}];\n}} Copy{n};\n'
                            for n in sorted(sizes) if f'}} Copy{n};' not in src))
    return [''.join(l)]


def arity(src):
    """a call with fewer arguments than its sisters: the missing one is the 0 or -1 already in a register"""
    names, out = {}, []
    for m in re.finditer(r'\b(func_\w+)\(', src):
        e = balanced(src, m.end() - 1)
        if e > 0 and src[e:e + 2] != ' {':
            names.setdefault(m[1], []).append((m.end(), e - 1, len(split_args(src[m.end():e - 1]))))
    for f, uses in names.items():
        want = max([u[2] for u in uses] + ([5] if f in FIVE else []))
        low = [u for u in uses if u[2] == want - 1 and want > 1]
        if not low:
            continue
        for val in ('0', '1', '-1'):
            s = src
            for a, b, n in sorted(low, reverse=True):
                s = s[:b] + (', ' if n else '') + val + s[b:]
            out.append(s)
    return out


def abs_inline(src):
    """`if (v < 0) v = -v;` on a value used once = an inline abs(): its result comes first in the sum after it"""
    s, n = src, 0
    for m in list(re.finditer(r'^( *)if \((?:\(s32\) )?(\w+) < 0\) \{\n *\2 = 0 - \2;\n\1\}\n', src, re.M)):
        v = m[2]
        if len(re.findall(rf'^ *{v} = ', src, re.M)) != 2:
            continue
        d = re.search(rf'^ *{v} = (.+);\n', s, re.M)
        rest = s.replace(m[0], '', 1).replace(d[0], '', 1)
        rest = re.sub(rf'^    s32 {v};\n', '', rest, flags=re.M)
        if len(re.findall(rf'\b{v}\b', rest)) == 1:
            s = re.sub(rf'\b{v}\b', lambda _: f'abs_s32({d[1]})', rest)
            n += 1
    if not n:
        return []
    k = src.index('\n', src.rfind('#include')) + 1
    turn = re.sub(r'\((abs_s32\((?:[^()]|\([^()]*\))*\)) \+ (abs_s32\((?:[^()]|\([^()]*\))*\))\)', r'(\2 + \1)', s)
    turn = re.sub(r'= (abs_s32\((?:[^()]|\([^()]*\))*\)) \+ (abs_s32\((?:[^()]|\([^()]*\))*\));', r'= \2 + \1;', turn)
    half = re.sub(r'= (abs_s32\((?:[^()]|\([^()]*\))*\)) \+ (abs_s32\((?:[^()]|\([^()]*\))*\));', r'= \2 + \1;', s)
    return [x[:k] + ABS % body + x[k:] for x in dict.fromkeys((s, turn, half, *(s[:g.start()] + g[2] + ' + ' + g[1] + s[g.end():] for g in re.finditer(r'(abs_s32\((?:[^()]|\([^()]*\))*\)) \+ (abs_s32\((?:[^()]|\([^()]*\))*\))', s)))) for body in ('    if (x < 0) {\n        x = -x;\n    }\n    return x;', '    return x < 0 ? -x : x;')]


def or_twice(src, asm):
    """`x | 0x3700` where the code does `orr #0x1700; orr #0x2000`: an inline setter with a flag (the window registers)"""
    s = src
    for m in re.finditer(r'orr (\w+), \w+, #(0x\w+)\n\s+orr \1, \1, #(0x\w+)\n', asm):
        a, b = int(m[2], 0), int(m[3], 0)
        if a & b:
            continue
        g = re.search(rf'\((\*\((?:volatile )?u16 \*\) ?\w+|\w+) & (~0x\w+)\) \| (?:0x{a | b:X}\b|{a | b}\b)', s)
        if g:
            s = f'{s[:g.start()]}or_flag(({g[1]} & {g[2]}) | 0x{a:X}, 1, 0x{b:X}){s[g.end():]}'
    if s == src:
        return []
    k = src.index('\n', src.rfind('#include')) + 1
    return [s[:k] + ORFLAG.replace('RET', r) + s[k:] for r in ('u32', 'u16')]


def zero_order(src):
    """`a = 0; for (b = 0; ...)` = `for (b = 0, a = 0; ...)`: which of the two gets the mov #0"""
    out = []
    for m in re.finditer(r'^( *)(\w+) = 0;\n(?=((?: *\w+ = \w+;\n)*)( *for \()(\w+) = 0;)', src, re.M):
        a = src[m.end():]
        head = f'{m[3]}{m[4]}{m[5]} = 0;'
        b = a[len(head):]
        out += [f'{src[:m.start()]}{m[3]}{m[4]}{m[5]} = 0, {m[2]} = 0;{b}', f'{src[:m.start()]}{m[3]}{m[4]}{m[2]} = {m[5]} = 0;{b}', f'{src[:m.start()]}{m[3]}{m[4]}{m[5]} = {m[2]} = 0;{b}']
    for m in re.finditer(r'^( *)(\w+) = 0;\n\1(\w+) = 0;\n', src, re.M):
        i, a, b = m[1], m[2], m[3]
        out += [f'{src[:m.start()]}{i}{x}{src[m.end():]}' for x in (f'{b} = 0;\n{i}{a} = 0;\n', f'{a} = {b} = 0;\n', f'{b} = {a} = 0;\n')]
    return out[:12]


def two_dim(src):
    """`(i * 0x14) + (s32) (X + j * 4)` = `X[i][j]`, a table of tables: mla"""
    out = []
    a = r'(?P<i>\w+) \* (?P<A>0x\w+|\d+)'
    for m in re.finditer(rf"\*\((?P<t>[su](?:8|16|32)|M2C_UNK) \*\) ?\((?:\(s8 \*\) )?\({a}\) \+ \(s32\) \(?(?:M2C_UNK \*\) ?\()?\(s8 \*\) ?&(?P<x>\w+) \+ (?P<rest>[^\n]*)\)\)\)?;", src):
        t = 's32' if m['t'] == 'M2C_UNK' else m['t']
        r = re.search(r'(func_\w+\([^()]*\)|\w+)(?:, cv)? \*=? (\w+)', m['rest'])
        if r and int(m['A'], 0) % int(r[2], 0) == 0 and int(r[2], 0) == SIZES[t]:
            out.append(f"{src[:m.start()]}(({t} (*)[{int(m['A'], 0) // SIZES[t]}]) &{m['x']})[{m['i']}][{r[1]}];{src[m.end():]}")
    return out


FIVE = {'func_0202b024'}
ABS = '''static inline s32 abs_s32(s32 x) {
%s
}
'''
ORFLAG = '''static inline RET or_flag(u32 v, s32 on, u32 bit) {
    if (on) {
        v |= bit;
    }
    return v;
}
'''


def live_args(src):
    """`f()` right after temp_r0 / temp_r1 were set: they are its arguments (atan2(dy, dx) keeps both in place)"""
    out = []
    for m in list(re.finditer(r'\b(func_\w+)\(\)(?! \{|;\s*(?:/\*|$)(?<=\bextern))', src)):
        line = src.rfind('\n', 0, m.start()) + 1
        if src[line:line + 4] != '    ':
            continue
        last = {}
        for a in re.finditer(r'^ +((?:temp|var)_r([0-3])(?:_\d+)?) = ', src[:line], re.M):
            last[int(a[2])] = a[1]
        args = []
        for r in range(4):
            if r not in last:
                break
            args.append(last[r])
            out.append(src[:m.end() - 1] + ', '.join(args) + src[m.end() - 1:])
    return out[:12]


def drop_arg(src):
    """a parameter only handed over as the last argument of a call: m2c saw a register nobody set"""
    out = []
    h = HEAD.search(src)
    if not h:
        return []
    for m in list(re.finditer(r'(, |(?<=\())(?:\(\w+\) )?(arg\d)\)', src)):
        s = src[:m.start()] + ')' + src[m.end():]
        if len(re.findall(rf'\b{m[2]}\b', s)) == 1:
            s = re.sub(rf'(?:, )?\w+ \**{m[2]}(?=\) \{{)', '', s).replace(f'{h["name"]}() {{', f'{h["name"]}(void) {{')
        out += [s, re.sub(r'^( *\w+ = 0;\n)((?: *\w+ = 0;\n)*)( *\w+ = func_\w+\(\);\n)', r'\3\1\2', s, count=1, flags=re.M)]
    return out[:12]


def last_const(src):
    """the last argument of a call, a constant left in the register by the code before: gone"""
    out = []
    for m in list(re.finditer(r'\b(func_\w+)\(', src)):
        e = balanced(src, m.end() - 1)
        a = split_args(src[m.end():e - 1]) if e > 0 else []
        if a and re.fullmatch(r'-?(?:0x)?\w+', a[-1]) and src[e:e + 2] != ' {' and len(a) != 5:
            out.append(src[:m.end()] + ', '.join(a[:-1]) + src[e - 1:])
    return out[:16]


def rebase(src):
    """`t = p + 8; ... field(p, 8)` where the code reads through t: field(t, 0)"""
    s = src
    for m in re.finditer(r'^ *(\w+) = (\w+) \+ (0x\w+|\d+);\n', src, re.M):
        at = s.find(m[0])
        if at < 0:
            continue
        k = int(m[3], 0)
        z = at + len(m[0])
        s = s[:z] + re.sub(rf'M2C_FIELD\({m[2]}, (\w+ \*+), (0x\w+|\d+)\)', lambda g: f'M2C_FIELD({m[1]}, {g[1]}, {int(g[2], 0) - k})' if k <= int(g[2], 0) < k + 0x10 else g[0], s[z:])
    return [s] if s != src else []


def case_shift(src):
    """`t = x + 2; switch (t) { case 2: }` = `switch (x) { case 0: }`: the cases start below zero (adds; addpl pc), and the
    range test before it belongs to the switch"""
    out = []
    for m in re.finditer(r'^( *)(\w+) = (\w+) ([-+]) (0x\w+|\d+);\n\1switch \(\2\) \{[^\n]*\n', src, re.M):
        e = re.compile(rf'^{m[1]}\}}\n', re.M).search(src, m.end())
        if not e:
            continue
        k = int(m[5], 0) * (1 if m[4] == '+' else -1)
        body = re.sub(rf'^({m[1]}case )(-?\w+):', lambda g: f'{g[1]}{int(g[2], 0) - k}:', src[m.end():e.start()], flags=re.M)
        new = f'{m[1]}switch ({m[3]}) {{\n{body}{e[0]}'
        out.append(src[:m.start()] + new + src[e.end():])
        # if (x <= 9) { switch } else if (x == 0x63) { A }: one switch
        w = re.compile(rf'^( *)if \({m[3]} <= \w+\) \{{\n$', re.M).search(src[:m.start()][src[:m.start()].rfind('\n', 0, m.start() - 1) + 1:])
        f = re.compile(rf'( *)\}} else if \({m[3]} == (\w+)\) \{{\n').match(src, e.end())
        if w and f:
            z = re.compile(rf'^{f[1]}\}}\n', re.M).search(src, f.end())
            if z:
                start = src.rfind('\n', 0, m.start() - 1) + 1
                out.append(f'{src[:start]}{m[1]}switch ({m[3]}) {{\n{body}{m[1]}case {f[2]}:\n{src[f.end():z.start()]}{m[1]}    break;\n{m[1]}}}\n{src[z.end():]}')
        elif w and (f := re.compile(rf'( *)\}} else \{{\n *if \({m[3]} != (\w+)\) \{{\n *return;\n *\}}\n').match(src, e.end())):
            z = re.compile(rf'^{f[1]}\}}\n', re.M).search(src, f.end())
            if z:
                start = src.rfind('\n', 0, m.start() - 1) + 1
                out.append(f'{src[:start]}{m[1]}switch ({m[3]}) {{\n{body}{m[1]}case {f[2]}:\n{src[f.end():z.start()]}{m[1]}    break;\n{m[1]}}}\n{src[z.end():]}')
        elif w:
            z = re.compile(rf'^{w[1]}\}}\n', re.M).match(src, e.end())
            if z:
                start = src.rfind('\n', 0, m.start() - 1) + 1
                out.append(f'{src[:start]}{new}{src[z.end():]}')
    return out


def table_type(src, asm):
    """a table read without a type (M2C_UNK, s32): each width the code uses, all its uses together"""
    out = []
    kinds = [t for o, t in (('ldrsh', 's16'), ('ldrh', 'u16'), ('ldrsb', 's8'), ('ldrb', 'u8')) if re.search(rf'\b{o}(?:eq|ne|lt|gt|le|ge)? ', asm)]
    for x in list(dict.fromkeys(re.findall(r'\*\((?:M2C_UNK|s32) \*\) ?\(?\(M2C_UNK \*\)\(\(s8 \*\) ?&?(\w+)|\*\(\((?:M2C_UNK|s32) \*\) ?\(\(s8 \*\) ?&?(\w+)', src)))[:8]:
        n = x[0] or x[1]
        for t in kinds:
            out.append(re.sub(rf'\*\(\((?:M2C_UNK|s32) \*\) ?\(\(s8 \*\) ?(&?{n}\b)', rf'*(({t} *)((s8 *)\1', src))
    for n in list(dict.fromkeys(re.findall(r'\(\((?:M2C_UNK|s32) \*\) ?&?(\w+)\)\[', src)))[:8]:
        for t in kinds:
            out.append(re.sub(rf'\(\((?:M2C_UNK|s32) \*\) ?(&?{n})\)\[', rf'(({t} *) \1)[', src))
    return out


def step_wide(src):
    """an s16 that steps in a loop: an s32 cast where it is handed over"""
    out = []
    for m in re.finditer(r'^    ([su]16) ((?:var|temp)_\w+);\n', src, re.M):
        if not re.search(rf'^ *{m[2]} [-+]= ', src, re.M):
            continue
        s = src.replace(m[0], f'    s32 {m[2]};\n', 1)
        out += [s, re.sub(rf'(?<=, ){m[2]}(?=[,)])|(?<=\(){m[2]}(?=, )', f'({m[1]}) {m[2]}', s)]
    return out


def inline_next(src):
    """`v = E;` read once on the next line and never again: E in its place"""
    out, s = [], src
    for m in list(re.finditer(r'^( *)(\w+) = ([^;\n]+);\n(\1[^\n]*\n)', src, re.M)):
        v = m[2]
        if len(re.findall(rf'\b{v}\b', m[4])) != 1 or re.match(rf' *{v} ', m[4]):
            continue
        z = src[m.end():]
        n = re.search(rf'\b{v}\b', z)
        if n and not re.match(rf'{v} = ', z[n.start():]) and not re.match(rf'{m[1]}\}}', z):
            continue
        new = re.sub(rf'\b{v}\b', lambda _: f'({m[3]})', m[4])
        out.append(src[:m.start()] + new + src[m.end():])
        s = s.replace(m[0], new, 1)
    return [s] * (len(out) > 1) + out[:14]


def extern_type(src, asm):
    """`extern s32 X[]` read by ldrsh: another width, the index scaled the other way"""
    out = []
    kinds = [t for o, t in (('ldrsh', 's16'), ('ldrh', 'u16'), ('ldrsb', 's8'), ('ldrb', 'u8'), ('ldr', 's32')) if re.search(rf'\b{o}(?:eq|ne|lt|gt|le|ge)? \w+, \[', asm)]
    for m in list(re.finditer(r'^extern ([su](?:8|16|32)|M2C_UNK) (\w+)(\[\])?;$', src, re.M))[:12]:
        old, v = m[1].replace('M2C_UNK', 's32'), m[2]
        if re.search(rf'&{v}\b', src[m.end():]):
            continue
        for t in kinds:
            if t == old:
                continue
            a, b = SIZES[old], SIZES[t]

            def fix(g):
                q = re.fullmatch(r'(.+) \* (0x\w+|\d+)', g[1])
                if a >= b:
                    return f'{v}[{q[1]} * {int(q[2], 0) * a // b}]' if q else f'{v}[({g[1]}) * {a // b}]' if a != b else g[0]
                return f'{v}[{q[1]} * {int(q[2], 0) * a // b}]' if q and int(q[2], 0) * a % b == 0 else g[0]
            s = src[:m.start()] + f'extern {t} {v}{m[3] or ""};' + (re.sub(rf'\b{v}\[((?:[^\[\]]|\[[^\[\]]*\])+)\]', fix, src[m.end():]) if m[3] else src[m.end():])
            out.append(s.replace(' * 1]', ']'))
    return out[:40]


def amp_bytes(src):
    """`&X + offset` with the offset in bytes"""
    out, s = [], src
    for m in list(re.finditer(r'(?<!\(s8 \*\) )(?<!\(s8 \*\))&(data_\w+) \+ (?=\w+\))', src))[:6]:
        out.append(f'{src[:m.start()]}(s8 *) {m[0]}{src[m.end():]}')
    return out


def ptr_step(src):
    """`X - 4` on a pointer m2c typed s32 *: bytes. Also `p + (i * 0x10)` and `*(&X + t)`"""
    s = src
    ptrs = set(re.findall(r'^(?:extern|   ) *(?:[su]\d+|void|M2C_UNK) \*+(\w+);', src, re.M))
    for v in ptrs:
        ty = re.search(rf'^(?:extern|   ) *((?:[su]\d+|void|M2C_UNK) \*+){v};', src, re.M)[1]
        if ty in ('s8 *', 'u8 *', 'void *'):
            continue
        s = re.sub(rf'(?<=[ (])(?<!\(s8 \*\) ){v} ([-+]) (?=0x\w+|\d+|\(\w+ \* (?:0x\w+|\d+)\)|\w*_r\w+\))', rf'(s8 *) {v} \1 ', s)
        s = re.sub(rf'^( *\w+ = )(\(s8 \*\) {v} [-+] [^;]+);', rf'\1({ty}) (\2);', s, flags=re.M)
    t = re.sub(r'\*\(&(\w+) \+ (\w+)\)', r'*(s32 *) ((s8 *) &\1 + \2)', s)
    return [x for x in dict.fromkeys((t, s)) if x != src]


def pre_step(src):
    """`X = X - 4; *t = v` = `*--X = v`: a free list that is pushed"""
    s = re.sub(r'^( *)(\w+) = (data_\w+) - [14];\n *\3 = \2;\n *\*\2 = ', r'\1*--\3 = ', src, flags=re.M)
    s = re.sub(r'^( *)(data_\w+) = \(\2 - [14]\);\n *\*\w+ = ', r'\1*--\2 = ', s, flags=re.M)
    return [s] if s != src else []


def io_volatile(src):
    """the hardware registers are volatile: a read after a store is not moved before it"""
    s = re.sub(r'\*\((v?)([su](?:8|16|32)) \*\) ?(?=0x0?4[0-9A-Fa-f]{6}\b)', r'*(volatile \2 *) ', src)
    return [s] if s != src else []


def field_width(src, asm):
    """one field read with the wrong sign or width"""
    out = []
    kinds = [t for o, t in (('ldrsh', 's16'), ('ldrh', 'u16'), ('ldrsb', 's8'), ('ldrb', 'u8'), ('ldr', 's32')) if re.search(rf'\b{o}(?:eq|ne|lt|gt|le|ge)? \w+, \[', asm)]
    for m in list(re.finditer(r'(?:\((s16|u16|s32|u8|s8)\) )?M2C_FIELD\((?:[^()]|\([^()]*\))+?, (s16|u16|u8|s8) \*, (\w+)\)(?! = )', src))[:24]:
        for t in kinds:
            if t != m[2] and (t != 's32' or m[1]):
                new = m[0].replace(f', {m[2]} *, {m[3]})', f', {t} *, {m[3]})')
                out.append(src[:m.start()] + new + src[m.end():])
    return out[:40]


def swap_cmp(src):
    """`a == b` = `b == a`: the operands of cmp"""
    out = []
    for m in re.finditer(rf'(?<=\()({ATOM}|\*{PAREN}(?: ?{PAREN})?) (==|!=|<=?|>=?) ({ATOM})(?=\))', src):
        if not re.match(r'\d|0x|NULL', m[3]):
            op = m[2].translate(str.maketrans('<>', '><'))
            out.append(f'{src[:m.start()]}{m[3]} {op} {m[1]}{src[m.end():]}')
    return out[:12]


def deref_width(src, asm):
    """an access without a type (`*(a + b) = x`) or through a pointer of the wrong one: each width the code uses"""
    ops = {'str': 's32', 'ldr': 's32', 'strb': 'u8', 'ldrb': 'u8', 'ldrsb': 's8', 'strh': 's16', 'ldrh': 'u16', 'ldrsh': 's16'}
    types = list(dict.fromkeys(ops[re.sub(r'(?:eq|ne|lt|gt|le|ge|hi|ls|lo|hs|mi|pl)$', '', o)] for o in re.findall(r'^\s+((?:ldr|str)(?:s?[bh])?(?:eq|ne|lt|gt|le|ge|hi|ls|lo|hs|mi|pl)?) \w+, \[', asm, re.M)
                               if re.sub(r'(?:eq|ne|lt|gt|le|ge|hi|ls|lo|hs|mi|pl)$', '', o) in ops))
    out = []
    names = set(re.findall(rf'(?:^ *|[=(!] ?)\*((?:temp|var)_\w+)\b', src, re.M))
    for v in sorted(names)[:6]:
        for ty in types:
            out.append(re.sub(rf'(?<![\w)] )(?<![\w)])\*{v}\b(?!;)', f'*({ty} *) {v}', src))
    for m in list(re.finditer(rf'(?<![\w)] )(?<![\w)])\*(?=\((?!(?:[su]\d+|void|M2C_UNK|s8 \*|struct|Words\d+) \*))', src))[:6]:
        for ty in types:
            out.append(src[:m.start()] + f'*({ty} *) ' + src[m.end():])
    return out


def combos(src, asm, cap=90):
    """the corrections together: every subset of those that change the draft (normsweep.py)"""
    steps = (lambda s: io_volatile(s), lambda s: ptr_step(s)[:1], lambda s: signed_div(s), lambda s: copy_tail(s), lambda s: arity(s)[:1], lambda s: rebase(s), lambda s: abs_inline(s)[:1], lambda s: case_shift(s)[-1:], lambda s: or_twice(s, asm)[:1], lambda s: const_args(s, asm)[:1], lambda s: phantom(s, asm), lambda s: rand_inline(s), lambda s: arith(s)[-1:], lambda s: table(s), lambda s: deref_type(s)[:1], lambda s: words_copy(s), lambda s: ptr_scale(s),
             lambda s: wide_temps(s)[:1], lambda s: stack_half(s)[:1], lambda s: goto_do(s), lambda s: compound(s)[-1:], lambda s: typed_index(s), lambda s: struct_table(s), lambda s: index_inline(s)[:1], lambda s: array_decl(s)[:1])
    out = [src]
    for f in steps:
        new = []
        for s in out:
            try:
                new += [x for x in f(s) if x != s]
            except Exception as e:  # noqa: BLE001
                print('combos', repr(e)[:100], flush=True)
        out = list(dict.fromkeys(new + out))
        if len(out) > cap:  # the most corrected first
            out = out[:cap * 2 // 3] + out[-cap // 3:]
    try:
        out = [y for x in out[:6] for y in zero_first(x, asm)] + out
    except Exception as e:  # noqa: BLE001
        print('combos', repr(e)[:100], flush=True)
    return list(dict.fromkeys(out))


def variants(src, asm):
    out = []
    for f in (lambda: member(src), lambda: result(src, asm), lambda: [y for x in member(src) for y in result(x, asm)], lambda: chained(src),
              lambda: flag(src), lambda: both(src), lambda: fewer(src), lambda: returned(src), lambda: ptr_bytes(src), lambda: index(src), lambda: walk(src), lambda: floats(src), lambda: narrow(src, asm), lambda: narrow_proto(src, asm), lambda: element(src), lambda: stack_this(src, asm), lambda: switches(src), lambda: lost_case(src, asm), lambda: float_temp(src), lambda: float_loops(src), lambda: float_split(src), lambda: field_temp(src), lambda: for_loops(src), lambda: guards(src), lambda: two_tests(src), lambda: inline_temp(src), lambda: order(src), lambda: signs(src),
              lambda: table_width(src), lambda: split_sum(src), lambda: typed_index(src), lambda: ptr_scale(src),
              lambda: list_walk(src), lambda: no_args(src), lambda: compound(src), lambda: arith(src), lambda: [y for x in arith(src) for y in typed_index(x)], lambda: table(src), lambda: words_copy(src),
              lambda: const_args(src, asm), lambda: phantom(src, asm), lambda: wide_temps(src), lambda: deref_type(src), lambda: stack_half(src), lambda: goto_do(src), lambda: zero_first(src, asm), lambda: swap_cmp(src), lambda: signed_div(src), lambda: copy_tail(src), lambda: arity(src), lambda: abs_inline(src), lambda: or_twice(src, asm), lambda: zero_order(src), lambda: two_dim(src), lambda: ptr_step(src), lambda: pre_step(src), lambda: io_volatile(src), lambda: [y for x in io_volatile(src) for y in or_twice(x, asm)], lambda: field_width(src, asm), lambda: extern_type(src, asm), lambda: amp_bytes(src), lambda: [z for y in rebase(src) for z in abs_inline(y)], lambda: live_args(src), lambda: drop_arg(src), lambda: last_const(src), lambda: rebase(src), lambda: case_shift(src), lambda: table_type(src, asm), lambda: step_wide(src), lambda: inline_next(src), lambda: struct_table(src), lambda: [y for x in struct_table(src) for y in index_inline(x)[:1]], lambda: index_inline(src), lambda: rand_inline(src), lambda: array_decl(src), lambda: [y for x in typed_index(src) for y in array_decl(x)[:1]], lambda: deref_width(src, asm), lambda: unsigned_shift(src), lambda: swap_lines(src)):
        try:
            out += f()
        except Exception as e:  # noqa: BLE001 - a rule that trips on an odd draft gives nothing
            print('shapes', repr(e)[:120], flush=True)
    return [x for x in dict.fromkeys(out) if x != src]


__all__ = ['variants', 'plain_c']
_ = itertools
