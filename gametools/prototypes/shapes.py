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


def variants(src, asm):
    out = []
    for f in (lambda: member(src), lambda: result(src, asm), lambda: [y for x in member(src) for y in result(x, asm)], lambda: chained(src),
              lambda: flag(src), lambda: both(src), lambda: fewer(src), lambda: returned(src), lambda: ptr_bytes(src), lambda: index(src), lambda: walk(src), lambda: floats(src), lambda: narrow(src, asm), lambda: narrow_proto(src, asm), lambda: element(src), lambda: stack_this(src, asm), lambda: switches(src), lambda: lost_case(src, asm), lambda: float_temp(src), lambda: float_loops(src), lambda: float_split(src), lambda: field_temp(src), lambda: for_loops(src), lambda: guards(src), lambda: two_tests(src), lambda: inline_temp(src), lambda: order(src), lambda: signs(src),
              lambda: table_width(src), lambda: split_sum(src)):
        try:
            out += f()
        except Exception as e:  # noqa: BLE001 - a rule that trips on an odd draft gives nothing
            print('shapes', repr(e)[:120], flush=True)
    return [x for x in dict.fromkeys(out) if x != src]


__all__ = ['variants', 'plain_c']
_ = itertools
