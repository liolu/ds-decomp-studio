"""shapes_o1.py - more source shapes, for games built at -O1 (no scheduling): variants(src, asm).
Used by beamsweep.py when the profile has -O1.

At -O1 mwcc keeps the order of the source: every load that is out of place says where the original evaluated it.
Near misses of Toy Shop Tycoon (C++, 2.0/sp1p5 -O1,s, 2026-12-24):
- assign_test: `movs r4, r0` = `if ((v = f()) != 0)` (new / delete: `p = operator new(n); p ? ctor(p) : 0`), also for a
  parameter (`movs r4, r1`) and for a result the next call takes (`movs r1, r0`)
- early:       a member read before the call / the store it is used in = the argument of an inlined function: a variable
- backwards:   `v.x = a; v.y = 0; v.z = b` with b loaded first = an inlined constructor, its arguments evaluated last to first
- wide:        two stores at n and n+4 of the halves of one value = one s64
- in_place:    `t = a << 12; if (c) f(t) else g(t)` = the expression written in each branch
- bytes:       `F(a, T ***, 8) + 4`, `*p + 8` = offsets in bytes
- address:    `add r3, sp, #16` / `add r0, r4, #0xf0` before the other arguments = the address kept in a variable
- swapped:    `cmp r0, r1` the other way round = `b != a`
- whiles:     `loop_2: if (c) { ...; goto loop_2; }` = `while (c) { ... }`: at -O1 the test stays at the bottom, entered by a
  jump (`b test; body; test: cmp; bne body`), which no goto gives (217 of the 397 drafts left on that game)
- pairs:      two words copied together, both read before the stores = a structure of 8 bytes copied (12: ldm / stm)
- frame:      the stack objects declared from the highest address to the lowest, each as large as the gap to the next one;
  a word never written (or never read) whose address is not taken is a member of the object below it
- fixed:      `(t >> 12) | ((... + M2C_CARRY(t)) << 20)`, t = a * k + 0x800 = `(s32) (((s64) a * k + 0x800) >> 12)`
- result_first: `r = 0; a.~A(); b.~B(); return r;` = the value of a return is computed before the destructors
  (`mov r4, #0; ...; mov r0, r4`), also when m2c saw a void function
- one_var:     temp_r8 and temp_r8_2 (or var_r8) = one variable, used twice
"""
import itertools
import re

F = r'M2C_FIELD\('
STMT = re.compile(r'^( +)(?!return\b.*\{|else|\}|goto|case|default|break|continue|s32 \w+;|s32 \w+\[)([^\n]*;|if \([^\n]*\{)$', re.M)


def close(s, i):
    """index after the parenthesis that closes s[i]"""
    d = 0
    for j in range(i, len(s)):
        d += (s[j] == '(') - (s[j] == ')')
        if not d:
            return j + 1
    return len(s)


def declare(src, line):
    m = re.search(r'^(?!typedef|struct|extern|static| )[^;\n]*\) \{\n', src, re.M)
    return src[:m.end()] + f'    {line}\n' + src[m.end():] if m else src


def fresh(src):
    return next(f'tmp_{i}' for i in itertools.count() if f'tmp_{i}' not in src)


def fields(text):
    """every member read of a statement, with the casts, shifts and offsets written around it: [(start, end)]"""
    out = []
    for m in re.finditer(F, text):
        a, b = m.start(), close(text, m.end() - 1)
        out.append((a, b))
        while a and text[a - 1] == '(':  # `((s32) F(..) >> 0xC)`
            a -= 1
            if close(text, a) <= b or a and re.match(r'\w', text[a - 1]):
                break
            b = close(text, a)
            out.append((a, b))
        if (c := re.search(r'\((\(\w+\) )$', text[:m.start()])):
            e = close(text, c.start())
            if not re.match(r'\w', text[c.start() - 1:c.start()] or ' '):
                out.append((c.start(), e))
    return list(dict.fromkeys(out))


def ctype(e):
    m = re.fullmatch(rf'{F}.*, ([\w ]+?)( ?\**), \w+\)', e)
    if not m or not m[2]:
        return 's32'
    t = (m[1] + ' ' + m[2].strip()[:-1]).strip()
    return {'s8': 's32', 'u8': 's32', 's16': 's32', 'u16': 's32'}.get(t, t)


def early(src):
    out = []
    for m in STMT.finditer(src):
        t = m[2]
        eq = re.match(rf'({F}.*?\)|\*?\(?[\w\[\]]+\)?) = ', t)
        lo = eq.end() if eq else 0
        found = [(a, b) for a, b in fields(t) if a >= lo and not re.match(r' = ', t[b:])]
        if re.fullmatch(r'(return )?.*;', t[lo:]) and len(found) == 1 and found[0] == (lo, len(t) - 1):
            continue
        for a, b in found[:8]:
            e, v = t[a:b], fresh(src)
            s = src[:m.start()] + f'{m[1]}{v} = {e};\n{m[1]}{t[:a]}{v}{t[b:]}' + src[m.end():]
            out.append(declare(s, f'{ctype(e)} {v};'))
    return out


def backwards(src):
    """a run of stores: one value (each in turn) or all of them read before the run"""
    out = []
    line = rf'(?: +(?:{F}[^\n]*?\)|\w+\.\w+|\w+\[\w+\]|\*\w+|\(\*\([^\n]*?\)) = [^\n]*;\n)'
    for m in re.finditer(rf'^{line}{{2,6}}', src, re.M):
        rows = [re.match(r'( +)(.*?) = (.*);\n', x).groups() for x in m[0].splitlines(True)]
        live = [i for i, r in enumerate(rows) if not re.fullmatch(r'-?(0x)?[0-9A-Fa-f]+U?', r[2])]
        picks = [(i,) for i in live] + [tuple(live[1:][::-1]), tuple(live[::-1]), tuple(live), tuple(live[1:])]
        for p in dict.fromkeys(p for p in picks if p):
            s, pre, new, decl = src, '', list(rows), []
            for k in p:
                v = next(f'tmp_{i}' for i in itertools.count() if f'tmp_{i}' not in src and f'tmp_{i}' not in pre)
                pre += f'{rows[k][0]}{v} = {rows[k][2]};\n'
                e = rows[k][2]
                cast = re.match(r'\((\w+)\) ', e)
                decl.append(f'{cast[1] if cast else ctype(e)} {v};')
                new[k] = (rows[k][0], rows[k][1], v)
            s = src[:m.start()] + pre + ''.join(f'{a}{b} = {c};\n' for a, b, c in new) + src[m.end():]
            for d in decl:
                s = declare(s, d)
            out.append(s)
    return out


def assign_test(src, asm):
    out = []
    if not re.search(r'\bmovs r\d+, r\d+', asm):
        return out
    s0 = src
    # t = f(); v = t; if (v != 0) { v = g(t) }
    for m in re.finditer(r'^( +)(\w+) = ([^\n]*);\n +(\w+) = \2;\n( +if \()\4( [!=]= 0\) \{\n)', src, re.M):
        rest = re.sub(rf'\b{m[2]}\b', m[4], src[m.end():])
        out.append(f'{src[:m.start()]}{m[5]}({m[4]} = {m[3]}){m[6]}{rest}')
        s0 = s0 if len(out) > 1 else out[0]
    for s in dict.fromkeys((src, s0)):
        allofit = s
        for m in re.finditer(r'^( +)(\w+) = ([^\n]*);\n( +if \()(\()?\2( [!=]= 0\)[^\n]*\{\n)', s, re.M):
            new = f'{m[4]}{m[5] or ""}({m[2]} = {m[3]}){m[6]}'
            out.append(s[:m.start()] + new + s[m.end():])
            allofit = allofit.replace(m[0], new, 1)
        if allofit != s:
            out.append(allofit)
    # a parameter: if (arg1 != 0) {
    for m in re.finditer(r'^( +if \()(arg\d)( [!=]= 0\) \{\n)', src, re.M):
        ty = re.search(rf'([\w ]+?[ *]+){m[2]}[,)]', src)
        if not ty:
            continue
        v = fresh(src)
        out.append(declare(f'{src[:m.start()]}{m[1]}({v} = {m[2]}){m[3]}' + re.sub(rf'\b{m[2]}\b', v, src[m.end():]), f'{ty[1].strip()} {v};'))
    # if (f(x) != 0) { return g(a); }: movs r1, r0 = the result is the next argument
    for m in re.finditer(r'^( +if \()(\w+\([^\n]*\))( [!=]= 0\) \{\n)([^\n]*?\w\()([^\n]*)\)(;\n)', src, re.M):
        v = fresh(src)
        for k in re.findall(r'\bmovs r([1-3]), r0', asm)[:2]:
            args = [x for x in [m[5]] if x]
            if (m[5].count(',') + 1 if m[5] else 0) == int(k):
                out.append(declare(f'{src[:m.start()]}{m[1]}({v} = {m[2]}){m[3]}{m[4]}{", ".join(args + [v])}){m[6]}{src[m.end():]}', f's32 {v};'))
    return out


def wide(src):
    out = []
    s = re.sub(rf'^( +){F}([^\n]*?), s32 \*, (0x\w+|\d+)\) = \(s32\) (\w+);\n +{F}\2, s32 \*, (0x\w+|\d+)\) = \(s32\) \(\4 >> (?:32|0x20)\);\n',
               lambda m: f'{m[1]}M2C_FIELD({m[2]}, s64 *, {m[3]}) = {m[4]};\n' if int(m[5], 0) == int(m[3], 0) + 4 else m[0], src, flags=re.M)
    w = re.sub(rf'^( +){F}([^\n]*?), s32 \*, (0x\w+|\d+)\) = (0x\w+|\d+);\n +{F}\2, s32 \*, (0x\w+|\d+)\) = 0;\n',
               lambda m: f'{m[1]}M2C_FIELD({m[2]}, s64 *, {m[3]}) = {m[4]};\n' if int(m[5], 0) == int(m[3], 0) + 4 else m[0], s, flags=re.M)
    out += [s, w]
    return out


def in_place(src):
    out = []
    for m in itertools.islice(re.finditer(r'^( +)((?:temp|var)_\w+) = ([^\n]*);\n', src, re.M), 30):
        rest, n = src[m.end():], len(re.findall(rf'\b{m[2]}\b', src))
        if not 3 <= n <= 6 or len(re.findall(rf'\b{m[2]}\b', rest)) != n - 2 or re.search(r'\b(?!M2C_FIELD)\w+\(', m[3]) or re.search(rf'\b{m[2]} = ', rest):
            continue
        e = m[3] if re.fullmatch(rf'\w+|{F}[^()]*\)', m[3]) else f'({m[3]})'
        out.append(src[:m.start()] + re.sub(rf'\b{m[2]}\b', lambda _: e, rest))
    return out


def bytes_(src):
    out = []
    s = re.sub(rf'(?<!\(s8 \*\) )({F}[^()\n]*, \w+ \*\*\*?, \w+\)) \+ ', r'(s8 *) \1 + ', src)
    p = {m[2] for m in re.finditer(r'(?:^ +|[(,] ?)(\w+ \*\*+)(\w+)(?=[;,)])', src, re.M)}
    t = s
    for v in p:
        t = re.sub(rf'(?<![\w*)] )\(?\*{v}\)? \+ ', f'(s8 *) (*{v}) + ', t)
    out += [s, t]
    q = {m[1] for m in re.finditer(r'(?:^ +|[(,] ?)(?!void|s8|u8)\w+ \*(\w+)(?=[;,)])', src, re.M)}
    for v in q:
        t = re.sub(rf'(?<![\w*)] )\b{v} \+ ', f'(s8 *) {v} + ', t)
    out.append(t)
    return out


def address(src):
    out = []
    for m in STMT.finditer(src):
        for a in itertools.islice(re.finditer(r'(?<=[(,])( ?)(&?sp\w+(?:\[\w+\])?|\w+ \+ 0x\w+)(?=[,)])', m[2]), 6):
            v = fresh(src)
            t = m[2][:a.start(2)] + v + m[2][a.end(2):]
            out.append(declare(f'{src[:m.start()]}{m[1]}{v} = (void *) ({a[2]});\n{m[1]}{t}{src[m.end():]}', f'void *{v};'))
    return out


def swapped(src):
    out, turn = [], {'==': '==', '!=': '!=', '<': '>', '>': '<', '<=': '>=', '>=': '<='}
    for m in re.finditer(r'^( +if \()([^\n]*?) (==|!=|<=?|>=?) ([^\n]*)(\) \{)$', src, re.M):
        if m[4] not in ('0', 'NULL') and all(x.count('(') == x.count(')') for x in (m[2], m[4])) and not re.search(r'&&|\|\|', m[0]):
            out.append(f'{src[:m.start()]}{m[1]}{m[4]} {turn[m[3]]} {m[2]}{m[5]}{src[m.end():]}')
    return out


def whiles(src):
    """every goto loop as a while, the inner ones first"""
    for _ in range(40):
        for m in reversed(list(re.finditer(r'^(loop_\w+):\n( +)if \(([^\n]*)\) \{\n', src, re.M))):
            end = re.compile(rf'^{m[2]}\}}( else \{{)?\n', re.M).search(src, m.end())
            body = src[m.end():end.start()] if end else ''
            if not end or end[1] or not body.endswith(f'goto {m[1]};\n'):
                continue
            body = body[:body.rindex(f'goto {m[1]};')].rstrip(' ')
            rest = src[:m.start()] + src[end.end():]
            if f'goto {m[1]};' in rest:
                continue
            body = body.replace(f'goto {m[1]};', 'continue;')
            src = f'{src[:m.start()]}{m[2]}while ({m[3]}) {{\n{body}{m[2]}}}\n{src[end.end():]}'
            break
        else:
            new = exits(src)
            if new == src:
                return src
            src = new
    return src


NOT = {'==': '!=', '!=': '==', '<': '>=', '>=': '<', '>': '<=', '<=': '>'}


def negated(c):
    m = re.fullmatch(r'(.*) (==|!=|<=?|>=?) (.*)', c)
    if m and not re.search(r'&&|\|\|', c) and all(x.count('(') == x.count(')') for x in (m[1], m[3])) and m[1].count(' == ') == 0:
        return f'{m[1]} {NOT[m[2]]} {m[3]}'
    return f'!({c})'


def exits(src):
    """`loop_2: if (c) { a; return x; } ...; goto loop_2;` = `while (!c) { ... } a; return x;`, and the do / while loops"""
    for m in reversed(list(re.finditer(r'^(loop_\w+):\n', src, re.M))):
        n, tail = m[1], src[m.end():]
        if len(re.findall(rf'\bgoto {n};', src)) != 1:
            continue
        g = re.search(rf'^( +)goto {n};\n', tail, re.M)
        ind = g[1]
        h = re.match(rf'{ind}if \(([^\n]*)\) \{{\n((?:{ind} [^\n]*\n|\n)*?){ind}\}}\n', tail)
        if h and re.search(r'^ +return\b[^\n]*;\n\Z', h[2], re.M) and h.end() <= g.start():
            out = ''.join(x[4:] if x.startswith('    ') else x for x in h[2].splitlines(True))
            body = ''.join(f'    {x}' if x.strip() else x for x in tail[h.end():g.start()].splitlines(True))
            return f'{src[:m.start()]}{ind}while ({negated(h[1])}) {{\n{body}{ind}}}\n{out}{tail[g.end():]}'
        q = re.match(r'( +)if \(([^\n]*)\) \{\n +if \(([^\n]*)\) \{\n', tail)
        if q and (e := re.match(rf'( +)goto {n};\n +\}}\n{q[1]}\}}\n', tail[g.start():])):
            body = ''.join(x[4:] for x in tail[q.end():g.start()].splitlines(True))
            return f'{src[:m.start()]}{q[1]}while (({q[2]}) && ({q[3]})) {{\n{body}{q[1]}}}\n{tail[g.start() + e.end():]}'
        k = re.search(rf'^( +)if \(([^\n]*)\) \{{\n +goto {n};\n\1\}}\n', tail, re.M)
        if k:
            body = ''.join(f'    {x}' if x.strip() else x for x in tail[:k.start()].splitlines(True))
            return f'{src[:m.start()]}{k[1]}do {{\n{body}{k[1]}}} while ({k[2]});\n{tail[k.end():]}'
    return src


def counted(src):
    """`i = 0; while (i < n) { ...; i += 1; }` = for, one at a time and all"""
    out, whole = [], src
    for m in re.finditer(r'^( +)while \(([^\n]*)\) \{\n', src, re.M):
        end = re.compile(rf'^{m[1]}\}}\n', re.M).search(src, m.end())
        if not end:
            continue
        body = src[m.end():end.start()]
        last = re.search(r'^ +([^\n{}]*);\n\Z', body, re.M)
        if last and 'continue;' not in body:
            new = f'{m[1]}for (; {m[2]}; {last[1]}) {{\n{body[:last.start()]}{m[1]}}}\n'
            out.append(src[:m.start()] + new + src[end.end():])
    return out


def pairs(src, most=3):
    side = r'(M2C_FIELD\((?P<{0}>[^\n]*?), \w+ \*\**, (?P<{0}o>0x\w+|\d+)\)|(?P<{0}s>sp\w+)\[(?P<{0}i>\d)\])'
    word = re.compile(rf'^( +){side.format("a")} = (?:\(s32\) )?{side.format("b")};\n', re.M)

    def ref(m, k):
        return (m[k], int(m[k + 'o'], 0)) if m[k] else (m[k + 's'], int(m[k + 'i']) * 4)

    out, pos = '', 0
    while True:
        m = word.search(src, pos)
        if not m:
            break
        run, p = [m], m.end()
        while len(run) < most and (n := word.match(src, p)) and all(
                ref(n, k) == (ref(m, k)[0], ref(m, k)[1] + 4 * len(run)) for k in 'ab'):
            run.append(n)
            p = n.end()
        if len(run) == 1:
            out += src[pos:m.end()]
            pos = m.end()
            continue
        (a, ao), (b, bo), ty = ref(m, 'a'), ref(m, 'b'), f'Words{len(run)}'
        out += f'{src[pos:m.start()]}{m[1]}*({ty} *) ((s8 *) ({a}) + {ao}) = *({ty} *) ((s8 *) ({b}) + {bo});\n'
        pos = p
    s = out + src[pos:]
    if s == src:
        return []
    decl = ''.join(f'typedef struct {{ s32 w[{n}]; }} Words{n};\n' for n in (2, 3) if f'(Words{n} *)' in s and f'}} Words{n};' not in s)
    return [s.replace('#include "m2c.h"\n', '#include "m2c.h"\n\n' + decl, 1)]


SIZE = {'u8': 1, 's8': 1, 'u16': 2, 's16': 2, 's64': 8, 'u64': 8, 'f64': 8}


def frame(src, asm):
    m = re.search(r'\bsub sp, sp, #(\w+)', asm)
    decl = list(re.finditer(r'^    (\w[\w ]*?)( ?\**) ?\b(sp([0-9A-F]+))(?:\[(\w+)\])?;\n', src, re.M))
    if not m or not decl:
        return src
    size, body = int(m[1], 0), src
    for d in reversed(decl):
        body = body[:d.start()] + body[d.end():]
    objs = {}
    for d in decl:
        objs[int(d[4], 16)] = (d[1], d[2].strip(), d[3], d[5])
    pushed = [n for n in objs if n >= size]
    addr = {n for n, o in objs.items() if o[3] or re.search(rf'&{o[2]}\b', body)}
    member = {}
    for n in sorted(objs):
        ty, st, v, arr = objs[n]
        if n in addr or n in pushed or not addr or min(addr) > n:
            continue
        uses = len(re.findall(rf'\b{v}\b', body))
        writes = len(re.findall(rf'^ +{v} = ', body, re.M))
        if uses and writes in (0, uses):
            member[n] = max(a for a in addr if a < n)
    keep = [n for n in sorted(objs) if n not in member and n not in pushed]
    lines = [f'    {objs[n][0]} {objs[n][1]}{objs[n][2]};\n' for n in pushed if not objs[n][3]]
    for n, up in reversed(list(zip(keep, keep[1:] + [size]))):
        ty, st, v, arr = objs[n]
        one = 4 if st else SIZE.get(ty, 4)
        gap = up - n
        if arr:
            lines.append(f'    {ty} {st}{v}[{max(gap // one, 1)}];\n')
        elif n in addr and gap > max(one, 3) and (gap > 4 or one < 4):
            lines.append(f'    struct {{ {ty} {st}v; ' + (f's8 p[{4 - one}]; ' if one < 4 else '') + (f's32 w[{(gap - 4) // 4}]; ' if gap >= 8 else '') + f'}} {v};\n')
            body = re.sub(rf'\b{v}\b', f'{v}.v', body)
        else:
            lines.append(f'    {ty} {st}{v};\n')
    for n, a in member.items():
        ty, st, v, _ = objs[n]
        base = f'{objs[a][2]}' if objs[a][3] else f'&{objs[a][2]}'
        body = re.sub(rf'\b{v}\b', f'(*({ty} {st}*) ((s8 *) {base} + {n - a}))', body)
    h = re.search(r'^(?!typedef|struct|extern|static)[^;\n]*\) \{\n', body, re.M)
    return body[:h.end()] + ''.join(lines) + body[h.end():] if h else src


def product(hi):
    """(a, b) of the 64-bit product whose high word is `hi`, from the high word alone."""
    if m := re.search(r'\((\([^\n]*?|[\w.]+) >> 0x1F\) (<<|\*) (-?\w+)\)', hi):
        a = m[1]
        # the operand is balanced: start at the parenthesis that closes on `>> 0x1F)`
        end = m.end(1)
        for i in range(m.start(1), end):
            if hi[i:end].count('(') == hi[i:end].count(')') and hi[i - 1] == '(':
                a = hi[i:end]
                break
        return a, hex(1 << int(m[3], 0)) if m[2] == '<<' else m[3]
    if m := re.search(r'MULTU?_HI\(', hi):
        end, depth = close(hi, m.end() - 1), 0
        body = hi[m.end():end - 1]
        for i, c in enumerate(body):
            depth += (c in '([') - (c in ')]')
            if c == ',' and not depth:
                return body[:i].strip(), body[i + 1:].strip()
    return None


def carried(src):
    """Every other spelling of a rounded fixed-point product (split over two statements, high
    word first, high word in a variable) -> one s64 expression, read from the high word."""
    # X = HI + CARRY(t);  ... (X << n)          -> (HI + CARRY(t)) << n
    for m in reversed(list(re.finditer(r'^ +(\w+) = ([^\n]*M2C_CARRY\(\w+\)[^\n]*);\n', src, re.M))):
        if '<<' in m[2][m[2].find('M2C_CARRY'):]:
            continue
        rest = src[m.end():]
        use = re.search(rf'\(\(?{m[1]} << (0x\w+)\)', rest)
        if use and use.start() < 600 and '<<' not in m[2].split('M2C_CARRY')[1]:
            rest = rest[:use.start()] + use[0].replace(m[1], f'({m[2]})', 1) + rest[use.end():]
            src = src[:m.start()] + rest
    # X = HI << n;  X = X | (t >> k);           -> X = (HI << n) | (t >> k);
    src = re.sub(r'^( +)([^\n=]+?) = ([^\n]*M2C_CARRY\((\w+)\)[^\n]*);\n((?:[^\n]*\n){0,3}?) +\2 (?:\|=|= \2 \||=) \(\((\4 >> 0x\w+)\)\);\n',
                 r'\5\1\2 = \3 | (\6);\n', src, flags=re.M)
    pos = 0
    while m := re.compile(r'M2C_CARRY\((\w+)\)').search(src, pos):
        pos, t = m.end(), m[1]
        a, b = src.rfind('\n', 0, m.start()) + 1, src.find('\n', m.end())
        line = src[a:b]
        lo = [q for q in re.finditer(rf'\({t} >> (0x\w+)\)', line)]
        best = None
        for i, c in enumerate(line):
            if c != '(' or not i < m.start() - a:
                continue
            e = close(line, i)
            if e > m.end() - a and re.search(r'<< 0x\w+\)+$', line[i:e]):
                best = (i, e)
        if not best or not lo:
            continue
        i, e = best
        while i and line[i - 1] == '(' and line[e:e + 1] == ')':
            i, e = i - 1, e + 1
        k = min(lo, key=lambda q: abs(q.start() - i))
        p = product(line[i:e])
        gap = line[k.end():i] if k.start() < i else line[e:k.start()]
        if not p or gap.strip() != '|':
            continue
        n = int(k[1], 0)
        new = f'(s32) (((s64) (s32) ({p[0]}) * {p[1]} + {hex(1 << (n - 1))}) >> {k[1]})'
        x, y = min(i, k.start()), max(e, k.end())
        src = src[:a] + line[:x] + new + line[y:] + src[b:]
        pos = a + x + len(new)
    return src


def angles(src):
    """FX_DEG_TO_IDX / FX_RAD_TO_IDX (a 48-bit constant, rounded, >> 44, as a u16)."""
    pos = 0
    while m := re.compile(r'\(u32\) \(\(').search(src, pos):
        pos = m.end()
        end = close(src, m.end() - 2)
        body = src[m.end() - 2:end]
        k = re.search(r'\* (0x\w+)\)\)\) \* 0x10\)$', body)
        h = re.search(r'\* (0x\w+)\) \+ MULTU_HI\(', body)
        if not (k and h and '+ 0x800 +' in body and src.startswith(' >> 0x10', end)):
            continue
        a = body[body.index('M2C_CARRY((') + 11:k.start()].strip()
        big = (int(h[1], 0) << 32) | int(k[1], 0)
        new = f'(u16) (((s64) {a} * {big:#x}LL + 0x80000000000LL) >> 44)'
        src = src[:m.start()] + new + src[end + 8:]
        pos = m.start() + len(new)
    return src


def fixed(src):
    src = re.sub(r'^( +)(\w+) = (0x\w+);\n +\2 = \2 \+ \((.*)\);\n', r'\1\2 = \4 + \3;\n', src, flags=re.M)
    src = re.sub(r'^( +)(\w+) = ([^\n]*);\n +\2 = \2 \+ \(([^\n]*)\);\n', r'\1\2 = \3 + \4;\n', src, flags=re.M)
    pos = 0
    while m := re.compile(r'\((\w+) >> (0x\w+)\) \| \(').search(src, pos):
        t, n = m[1], int(m[2], 0)
        end = close(src, m.end() - 1)
        hi = src[m.end():end - 1]
        pos = m.end()
        if f'M2C_CARRY({t})' not in hi or not hi.endswith(f'<< {hex(32 - n).replace("0x", "0x").upper().replace("X", "x")}'):
            continue
        defs = list(re.finditer(rf'^ +{t} = \(?(.*?)\)?(?: \+ (0x\w+))?;\n', src[:m.start()], re.M))
        if not defs:
            continue
        d = defs[-1]
        e, add = d[1], d[2]
        if e.count('(') != e.count(')'):
            q = re.fullmatch(rf'^ +{t} = (.*?)(?: \+ (0x\w+))?;\n', d[0])
            e, add = q[1], q[2]
        e = e.strip()
        while e.startswith('(') and close(e, 0) == len(e):
            e = e[1:-1]
        k = re.fullmatch(r'(.*) (\*|<<) (\w+)', e)
        if not k:
            continue
        mul = k[3] if k[2] == '*' else hex(1 << int(k[3], 0))
        a = k[1]
        new = f'(s32) (((s64) (s32) ({a}) * {mul}' + (f' + {add}' if add else '') + f') >> {m[2]})'
        src = src[:m.start()] + new + src[end:]
        pos = m.start() + len(new)
    src = angles(carried(src))
    for d in reversed(list(re.finditer(r'^ +((?:temp|var)_\w+) = [^\n]*;\n', src, re.M))):
        if len(re.findall(rf'\b{d[1]}\b', src)) == 2 and not re.search(r'\b(?!M2C_FIELD)\w+\(', d[0]):
            src = src[:d.start()] + src[d.end():]
    return src


def dtor_run(rows, end):
    """index of the first line of the run of destructor calls that ends before rows[end]"""
    i = end
    while i:
        x = rows[i - 1].strip()
        if re.match(r'func_\w+\(&?\(?\*?\(?sp\w', x) and x.endswith(');') or re.search(r'\bsp\w.* = .*&data_\w+\)?;$', x):
            i -= 1
        elif x == '}' and i >= 3 and re.match(r'if \(.*\bsp\w.*\{$', rows[i - 3].strip()):
            i -= 3
        else:
            break
    return i


def saved_consts(asm):
    """constants put in a saved register that a later `mov r0, rS` returns, in the order of the code"""
    out, live = [], {}
    for x in asm.splitlines():
        if m := re.match(r'\s+mov (r(?:[4-9]|1[01])), #(\w+)$', x):
            live[m[1]] = m[2]
        elif (m := re.match(r'\s+mov r0, (r(?:[4-9]|1[01]))$', x)) and m[1] in live:
            out.append(live.pop(m[1]))
        elif re.match(r'\s*\.L_\w+:', x):
            live = {}
    return out


def result_first(src, asm):
    """[one variable for every return, one variable each]"""
    head = re.search(r'^(?!typedef|struct|extern|static)(\w[\w ]*?[ *]+)(\w+)\([^;\n]*\) \{\n', src, re.M)
    if not head or not re.search(r'\bmov r0, r(?:[4-9]|1[01])\n', asm):
        return []
    void = head[1].strip() == 'void'
    consts = saved_consts(asm) if void else []
    out = []
    for each in (False, True):
        rows, names, k, i = src.split('\n'), [], 0, 0
        while i < len(rows):
            m = re.match(r'( +)return ?(.*);$', rows[i])
            a = dtor_run(rows, i) if m else i
            if a < i:
                v = m[2]
                if void and not v:
                    v = consts[k] if k < len(consts) else '0'
                    k += 1
                if v and not re.fullmatch(r'(?:\(s32\) ?)?\(?(?:temp|var|ret)_\w+\)?', v) and 'sp' not in v:
                    n = f'ret_{len(names)}' if each else 'ret_v'
                    names.append(n)
                    rows[i] = f'{m[1]}return {n};'
                    rows.insert(a, f'{m[1]}{n} = {v};')
                    i += 1
            i += 1
        if not names:
            return []
        t = '\n'.join(rows)
        if void:
            t = t.replace(head[0], head[0].replace('void', 's32', 1), 1)
        ty = 's32' if void else head[1].strip() if '*' not in head[1] else 'void *'
        for n in dict.fromkeys(names):
            t = declare(t, f'{ty} {n};')
        out.append(t)
    return out


def normal(src, asm):
    """the rules that say what the compiler did, together and one by one"""
    a, b, c = whiles(src), frame(src, asm), fixed(src)
    full = frame(fixed(whiles(src)), asm)
    return [full, *result_first(full, asm), *result_first(src, asm), fixed(whiles(src)), frame(whiles(src), asm), a, b, c]


def one_var(src):
    out, decl = [], {m[2]: m[1].strip() for m in re.finditer(r'^    (\w[\w ]*[ *]+)((?:temp|var)_\w+);\n', src, re.M)}
    groups = {}
    for v in decl:
        groups.setdefault(re.sub(r'^(temp|var)_(\w+?)(_\d+)?$', r'\2', v), []).append(v)

    def merge(s, a, b):
        if decl[a] != decl[b] and '*' in decl[a] + decl[b]:
            s = re.sub(rf'^    \w[\w ]*[ *]+{a};\n', f'    void *{a};\n', s, flags=re.M)
        s = re.sub(rf'^    \w[\w ]*[ *]+{b};\n', '', s, flags=re.M)
        return re.sub(rf'^ +{a} = {a};\n', '', re.sub(rf'\b{b}\b', a, s), flags=re.M)

    everything = src
    for g in groups.values():
        whole = src
        for b in g[1:]:
            whole = merge(whole, g[0], b)
            if decl[g[0]] == decl[b]:
                everything = merge(everything, g[0], b)
        for a, b in itertools.islice(itertools.combinations(g, 2), 10):
            out.append(merge(src, a, b))
        out.append(whole)
    out.append(everything)
    names = list(decl)
    for a, b in itertools.combinations(names, 2) if len(names) <= 9 else ():
        if decl[a] == decl[b]:
            out.append(merge(src, a, b))
    return out


def hidden_args(src, asm):
    """An argument m2c did not see because its register already held the value: `x->f = 0; g(x);` is
    `x->f = 0; g(x, 0);`. Every call gets one more argument, from the constants and the names of the function."""
    out = []
    names = re.findall(r'^    (?!return)\w[\w ]*[ *]+((?:temp|var)_\w+);\n', src, re.M)
    head = re.search(r'^(?!typedef|struct|extern|static)[^;\n]*\((.*)\) \{\n', src, re.M)
    if not head:
        return out
    names += re.findall(r'(\w+)(?=,|$)', head[1])
    slots = [v if n else '&' + v for v, n in re.findall(r'^    \w+ (sp\w+)(\[\w+\])?;\n', src, re.M)]
    big = [str(int(x, 0)) for x in re.findall(r'\bmov r[0-3], #(\w+)', asm)]
    values = list(dict.fromkeys(['0'] + [v for v in names if v != 'void'] + slots + big))
    calls = [m for m in re.finditer(r'\b(func_\w+)\(', src[head.end():])]
    for m in calls[:12]:
        a = head.end() + m.end()
        end = close(src, a - 1) - 1
        inner = src[a:end]
        args = 0 if not inner.strip() else 1 + sum(c == ',' and inner[:i].count('(') == inner[:i].count(')') for i, c in enumerate(inner))
        if args > 3:
            continue
        for v in values[:14]:
            out.append(src[:end] + (', ' if args else '') + v + src[end:])
    return out


def same_kind(src):
    """`f() != p->x` with the call first in the `cmp`: both sides are pointers."""
    out = []
    for m in re.finditer(r'(?<=[(&|] )?\(([^()&|]*(?:\([^()]*(?:\([^()]*\)[^()]*)*\)[^()&|]*)*) ([=!]=) ([^()&|]*(?:\([^()]*(?:\([^()]*\)[^()]*)*\)[^()&|]*)*)\)', src):
        if not re.fullmatch(r'-?(0x)?[0-9A-Fa-f]+U?|NULL', m[3]):
            out.append(f'{src[:m.start()]}((void *) {m[1]} {m[2]} (void *) {m[3]}){src[m.end():]}')
    return out


OPS = {'ldr': 's32', 'str': 's32', 'ldrb': 'u8', 'strb': 'u8', 'ldrsb': 's8', 'ldrh': 'u16', 'strh': 'u16', 'ldrsh': 's16'}


def width(src, asm):
    """a member read with a width no instruction of the function uses at that offset -> the width the ROM uses"""
    at = {}
    for op, off in re.findall(r'\b((?:ldr|str)(?:s?[bh])?)(?:eq|ne|l[eto]|g[et]|h[is]|cc|cs|ls)? \w+, \[\w+(?:, #(\w+))?\]', asm):
        at.setdefault(int(off or '0', 0), set()).add(OPS[op])
    kind = lambda t: {'u32': 's32', 'M2C_UNK': 's32'}.get(t, 's32' if '*' in t else t)

    def fix(m):
        real = at.get(int(m[3], 0), set())
        if len(real) == 1 and kind(m[1]) not in real and kind(m[1]) in OPS.values():
            return f', {next(iter(real))} *, {m[3]})'
        return m[0]
    s = re.sub(r', ([\w ]+?(?: \*+)?) ?\*(), (0x\w+|\d+)\)', fix, src)
    one = [src[:m.start()] + t + src[m.end():] for m in re.finditer(r', ([\w ]+?(?: \*+)?) ?\*(), (0x\w+|\d+)\)', src)
           for r in sorted(at.get(int(m[3], 0), ())) if r != kind(m[1]) for t in [f', {r} *, {m[3]})']]
    seen = {OPS[k] for k in re.findall(r'\b((?:ldr|str)(?:s?[bh])?)(?:eq|ne|l[eto]|g[et]|h[is]|cc|cs|ls)? \w+, \[\w+, -?r?\w+', asm) if k in OPS}
    for m in re.finditer(r'\*\((s8|u8|s16|u16|s32|M2C_UNK) \*\)(?= ?[\w(])', src):  # `*(s8 *) (base + index)`
        one += [f'{src[:m.start()]}*({k} *){src[m.end():]}' for k in sorted(seen - {m[1]})]
    return ([s] if s != src else []) + one[:40]


def give_back(src):
    """a void function whose last value stays in r0"""
    m = re.search(r'^(?:void|M2C_UNK) (\w+\([^;\n]*\) \{\n)', src, re.M)
    if not m:
        return []
    wide_ = []
    b = src[m.end():]
    if g := re.match(r'((?:    [^\n]*;\n|\n)*)    if \((?!.*\belse\b)([^\n]*)\) \{\n((?:        [^\n]*\n|\n)*)    \}\n\}', b):
        names = list(dict.fromkeys(re.findall(r'^    [\w ]+[ *]+((?:temp|var)_\w+);', g[1], re.M)))
        test = g[2][2:-1] if g[2].startswith('!(') and close(g[2], 1) == len(g[2]) else f'!({g[2]})'
        body = re.sub(r'^    ', '', g[3], flags=re.M)
        for v in names[-6:]:
            out_ = f'{src[:m.start()]}s32 {m[1]}{g[1]}    if ({test}) {{\n        return 0;\n    }}\n{body}    return (s32) {v};\n}}{b[g.end():]}'
            wide_.append(out_)
    elif 'return' not in b:
        for v in dict.fromkeys(re.findall(r'^    [\w ]+[ *]+((?:temp|var)_\w+);', b, re.M)):
            wide_.append(re.sub(r'\n\}', f'\n    return (s32) {v};\n}}', f'{src[:m.start()]}s32 {m[1]}{b}', count=1))
    last = re.search(r'^    (?!return)(?:(\w+) = )?([^\n;=]+);\n\}', src, re.M)
    s = f'{src[:m.start()]}s32 {m[1]}{src[m.end():]}'
    out = [s]
    if last:
        out.append(re.sub(r'^    (?!return)(?:(\w+) = )?([^\n;=]+);\n\}', r'    return (s32) (\2);\n}', s, flags=re.M))
    return out + wide_[:12]


def arguments(text, a):
    """[(start, end)] of the arguments of the call whose `(` is text[a]"""
    out, end, at, depth = [], close(text, a) - 1, a + 1, 0
    for i in range(a + 1, end + 1):
        if i == end or text[i] == ',' and not depth:
            k = at + (len(text[at:i]) - len(text[at:i].lstrip()))
            if k < i:
                out.append((k, i))
            at = i + 1
        else:
            depth += (text[i] in '([') - (text[i] in ')]')
    return out


def call_order(src, asm='', most=60):
    """-O1 works the arguments out in source order: every ordered pick of up to three of them (whole, or
    the member read inside) goes to its own variable before the call."""
    out = []
    for m in re.finditer(r'^((?: +tmp_\d+ = [^\n]*;\n)*)( +)((?!tmp_|if|while|\}|else)[^\n]*?)\b(func_\w+)(\([^\n]*;)\n', src, re.M):
        pre, pad, left, name, rest = m.groups()
        line, keep = f'{left}{name}{rest}', []
        for row in reversed(pre.splitlines(True)):
            v, e = re.match(r' +(\w+) = (.*);\n', row).groups()
            if len(re.findall(rf'\b{v}\b', src)) == 3 and len(re.findall(rf'\b{v}\b', line)) == 1:
                line = re.sub(rf'\b{v}\b', lambda _: e if re.fullmatch(rf'{F}[^()]*\)|\(.*\)|\w+', e) else f'({e})', line)
            else:
                keep.insert(0, row)
        at = line.index(name, len(left)) + len(name)
        spots = []
        for a, b in arguments(line, at):
            e = line[a:b]
            if re.fullmatch(r'&?\w+(\[\w+\])?', e):
                continue
            spots.append((a, b))
            inner = [(a + x, a + y) for x, y in fields(e) if (x, y) != (0, len(e))]
            spots += inner[:2]
        picks = [p for n in (1, 2, 3) for p in itertools.permutations(spots, n)
                 if all(x[1] <= y[0] or y[1] <= x[0] for x, y in itertools.combinations(p, 2))]
        picks.sort(key=len)
        for p in [()] * bool(pre) + picks[:most]:
            t, decl, hoist = line, [], ''
            names = iter(f'arg_{i}' for i in itertools.count() if f'arg_{i}' not in src)
            who = {q: next(names) for q in p}
            for q in p:
                e = line[q[0]:q[1]]
                hoist += f'{pad}{who[q]} = {e};\n'
                decl.append((who[q], ctype(e)))
            for q in sorted(p, reverse=True):
                t = t[:q[0]] + who[q] + t[q[1]:]
            new = src[:m.start()] + ''.join(keep) + hoist + f'{pad}{t}\n' + src[m.end():]
            for v, k in decl:
                new = declare(new, f'{k} {v};')
            out.append(re.sub(r'\barg_(\d+)\b', lambda k: f'tmp_{100 + int(k[1])}', new) if 'tmp_100' not in src else new)
    return out


def some_first(src):
    """one store of a run reads its value before the stores just above it"""
    out = []
    rows = src.splitlines(True)
    st = re.compile(rf'( +)((?:{F}[^\n]*?\)|\w+\.\w+|\w+\[\w+\])) = ([^\n]*{F}[^\n]*);\n')
    for i, r in enumerate(rows):
        m = st.fullmatch(r)
        if not m:
            continue
        for back in (1, 2, 3):
            if i < back or not re.fullmatch(r' +[^\n{}]*;\n', rows[i - back]) or 'return' in rows[i - back] or rows[i - back].startswith('    s32 '):
                break
            v = fresh(src)
            cast = re.match(r'\((\w+)\) ', m[3])
            s = ''.join(rows[:i - back]) + f'{m[1]}{v} = {m[3]};\n' + ''.join(rows[i - back:i]) + f'{m[1]}{m[2]} = {v};\n' + ''.join(rows[i + 1:])
            out.append(declare(s, f'{cast[1] if cast else ctype(m[3])} {v};'))
    return out


def moved(src):
    """a value read one or two statements earlier or later, or before the `if` above it; the base of a store read first"""
    out, rows = [], src.splitlines(True)
    simple = re.compile(r' {4,}(?!return|goto|break|s32 \w+[;\[]|void \*\w+;|u32 \w+;)[^\n{}]* = [^\n{}]*;\n| {4,}func_[^\n]*;\n')
    for i, r in enumerate(rows):
        if m := re.fullmatch(rf'( +){F}(.*), ([\w *]+), (\w+)\) = ([^\n]*;)\n', r):
            if re.search(r'[(*]', m[2]) and m[2].count('(') == m[2].count(')'):
                v = fresh(src)
                s = ''.join(rows[:i]) + f'{m[1]}{v} = (void *) ({m[2]});\n{m[1]}M2C_FIELD({v}, {m[3]}, {m[4]}) = {m[5]}\n' + ''.join(rows[i + 1:])
                out.append(declare(s, f'void *{v};'))
        if not re.match(r' +(?:tmp|temp)_\w+ = (?!func_)', r):
            continue
        name = r.split()[0]
        for step in (1, 2, 3):
            if i + step < len(rows) and simple.fullmatch(rows[i + step]) and not any(re.search(rf'\b{name}\b', x) for x in rows[i + 1:i + step + 1]):
                out.append(''.join(rows[:i] + rows[i + 1:i + step + 1] + [r] + rows[i + step + 1:]))
            else:
                break
        for step in (1, 2, 3):
            if i > step and simple.fullmatch(rows[i - step]) and not re.search(rf'\b{re.escape(rows[i - step].split()[0].rstrip(chr(44)))}', r.split('=', 1)[1]):
                out.append(''.join(rows[:i - step] + [r] + rows[i - step:i] + rows[i + 1:]))
            else:
                break
        k = i
        while re.match(r' +(?:tmp|temp)_\w+ = (?!func_)', rows[k - 1]):
            k -= 1
        pad = re.match(' +', r)[0]
        if rows[k - 1] == pad + '}\n':
            j = next((j for j in range(k - 2, 0, -1) if rows[j].startswith(pad + 'if (')), None)
            if j:
                e = i + 1
                while re.match(r' +(?:tmp|temp)_\w+ = (?!func_)', rows[e]):
                    e += 1
                out += [''.join(rows[:j] + rows[a:b] + rows[j:a] + rows[b:]) for a, b in {(k, e), (k, i + 1), (i, i + 1)}]
    return out


def drop_arg(src):
    """the last argument m2c gave because the register happened to hold something"""
    out, base = [], re.search(r'^(?!typedef|struct|extern|static)[^;\n]*\) \{\n', src, re.M)
    if not base:
        return out
    for m in re.finditer(r'\bfunc_\w+\(', src[base.end():]):
        a = base.end() + m.end() - 1
        q = arguments(src, a)
        if len(q) > 1:
            out.append(src[:q[-2][1]] + src[q[-1][1]:])
            if len(q) > 2:
                out.append(src[:q[-3][1]] + src[q[-1][1]:])
    return out


RND = re.compile(r'\(s32\) \((\w+) \+ \(\(u32\) \(\1 >> 0xE\) >> 0x11\)\) >> 0xF')


def random_(src):
    """`range(lo, hi)` = `(hi - lo + 1) * rand() / 0x8000 + lo`, an inline function of the game: its `+ 0` stays in the code at -O1"""
    out, names = [], {}
    for m in reversed(list(RND.finditer(src))):
        d = list(re.finditer(rf'^ +{m[1]} = (.*) \* (func_\w+)\(([^\n]*)\);\n', src[:m.start()], re.M))
        if not d:
            continue
        a, b, lo = m.start(), m.end(), '0'
        while a and src[a - 1] == '(' and src[b:b + 1] == ')':
            a, b = a - 1, b + 1
            if q := re.match(r' \+ (\w+)', src[b:]):
                lo, b = q[1], b + q.end()
        d, x = d[-1], d[-1][1]
        fn = d[2]
        call = f'some({lo}, {x})'
        if q := re.fullmatch(r'\((\w+) \+ 1\)', x):
            hi = q[1]
            if (w := list(re.finditer(rf'^ +{hi} = ([^\n]*);\n', src[:d.start()], re.M))) and len(re.findall(rf'\b{hi}\b', src)) == 3:
                hi = w[-1][1]
            call = f'range({lo}, {hi})'
        names[fn] = 1
        src = src[:d.start()] + src[d.end():a] + f'({call})' + src[b:]
    if not names:
        return []
    fn = next(iter(names))
    for order in (f'n * {fn}()', f'{fn}() * n'):
        m = re.search(r'^(?!typedef|struct|extern|static|#|s32 func_\w+\(\);)[^;\n]*\) \{\n', src, re.M)
        out.append(src[:m.start()] + f's32 {fn}();\nstatic inline s32 some(s32 lo, s32 n) {{\n    return {order} / 0x8000 + lo;\n}}\n'
                   f'static inline s32 range(s32 lo, s32 hi) {{\n    return {order.replace("n *", "(hi - lo + 1) *").replace("* n", "* (hi - lo + 1)")} / 0x8000 + lo;\n}}\n' + src[m.start():])
    for x in list(out):  # the index in its own variable, worked out before the rest of the statement
        for m in reversed(list(re.finditer(r'^( +)([^\n]*?)((?:\(+(\w+)\) )?\(+((?:some|range)\([^\n]*?)\)+)(?=[ );*])', x, re.M))):
            line = x[m.start():x.index('\n', m.start())]
            if line.lstrip().startswith(('return n', 'return (hi')) or line.count('some(') + line.count('range(') != 1:
                continue
            k = re.search(r'(\(u8\) )?\((some|range)\(', line)
            if not k:
                continue
            e = close(line, k.end() - len(k[2]) - 2)
            v = fresh(x)
            new = f'{m[1]}{v} = {line[k.end() - len(k[2]) - 1:e - 1]};\n{line[:k.start()]}{v}{line[e:]}'
            x = declare(x[:m.start()] + new + x[m.start() + len(line):], f'{"u8" if k[1] else "s32"} {v};')
        out.append(x)
    for v in re.findall(r'^    s32 (temp_\w+);\n', src, re.M):
        if len(re.findall(rf'\b{v}\b', src)) == 1:
            out = [re.sub(rf'^    s32 {v};\n', '', x, flags=re.M) for x in out]
    return out


def tested(src):
    """`loop: t = X; if (i < t) { ..; goto loop; }` = `while (i < (t = X))`;
    `loop: if (v) { if (c) { A } else { B; goto loop; } }` = `while (v) { if (c) { A; break; } B; }`"""
    out = []
    for m in re.finditer(r'^(\w+):\n( +)(\w+) = ([^\n]*);\n +if \((.*)\) \{\n((?:.*\n)*?) +goto \1;\n\2\}\n', src, re.M):
        if src.count(f'goto {m[1]};') != 1 or not re.search(rf'\b{m[3]}\b', m[5]):
            continue
        rest = src[m.end():]
        for e in (f'({m[3]} = {m[4]})', f'({m[4]})'):
            r = rest if '= ' in e else re.sub(rf'\b{m[3]}\b', lambda _: f'({m[4]})', rest)
            test = re.sub(rf'\b{m[3]}\b', lambda _: e, m[5], count=1)
            out.append(f'{src[:m.start()]}{m[2]}while ({test}) {{\n{m[6]}{m[2]}}}\n{r}')
    for m in re.finditer(r'^(\w+):\n( +)if \((.*)\) \{\n((?:.*\n)*?)\2    \} else \{\n((?:.*\n)*?) +goto \1;\n +\}\n\2\}\n', src, re.M):
        if src.count(f'goto {m[1]};') == 1:
            out.append(f'{src[:m.start()]}{m[2]}while ({m[3]}) {{\n{m[4]}{m[2]}        break;\n{m[2]}    }}\n{m[5]}{m[2]}}}\n{src[m.end():]}')
    return out


def by_value(src):
    """three words read one after the other as arguments = a 12-byte struct passed by value"""
    s = src
    for m in reversed(list(re.finditer(rf'{F}(\w+), \w+ \*, (\w+)\), \*\(PAIR8 \*\) \(\(s8 \*\) \((\w+)\) \+ 4\)', s))):
        s = f'{s[:m.start()]}*(TRIPLE12 *) ((s8 *) ({m[1]}) + {m[2]}){s[m.end():]}'
    if s == src:
        return []
    s = re.sub(r'^typedef struct \{ s32 a; s32 b; \} PAIR8;\n', lambda m: m[0] + 'typedef struct { s32 a; s32 b; s32 c; } TRIPLE12;\n', s, flags=re.M)
    t = s
    for m in re.finditer(r'^ +((?:temp|tmp)_\w+) = [^\n(]*;\n', s, re.M):
        if len(re.findall(rf'\b{m[1]}\b', s)) == 2:
            t = t.replace(m[0], '')
    return [t, s]


def small_types(src):
    """u16 / u8 parameters and temporaries instead of a cast at each use"""
    out = []
    m = re.search(r'^(?!typedef|struct|extern|static)[^;\n]*\((.*)\) \{\n', src, re.M)
    if m:
        s = src
        for k, v in set(re.findall(r'\((u8|u16|s16|s8)\) (arg\d)\b', src[m.end():])):
            t = re.sub(rf'\b(?:s32|u32) {v}\b(?=[,)])', f'{k} {v}', src[:m.end()]) + re.sub(rf'\({k}\) {v}\b', v, src[m.end():])
            s = re.sub(rf'\b(?:s32|u32) {v}\b(?=[,)])', f'{k} {v}', s[:m.end()]) + re.sub(rf'\({k}\) {v}\b', v, s[m.end():])
            out.append(t)
        out.append(s)
    s = src
    for k, v in set(re.findall(r'\((u8|u16|s16|s8)\) ((?:tmp|temp)_\w+)\b', src)):
        s = re.sub(rf'^    [su]32 {v};', f'    {k} {v};', s, flags=re.M)
        s = re.sub(rf'\({k}\) {v}\b', v, s)
    out.append(s)
    out += [re.sub(r'\((\w+) & ~3\)', r'((\1 >> 2) << 2)', src), re.sub(r'\((\w+) & ~3\)', r'(((u32) \1 >> 2) << 2)', src)]
    return [x for x in out if x != src]


def text_var(src):
    """the same string constant twice in a row (`assign(s, "x", strlen("x"))`): the compiler keeps the literal in a register,
    the address of a named object only when a variable holds it"""
    out, rows = [], src.splitlines(True)
    every = {}
    for i, r in enumerate(rows):
        if not r.startswith('extern'):
            for d in set(re.findall(r'&(data_\w+)', r)):
                every.setdefault(d, []).append((i, r.count('&' + d)))
    done = src
    for d, at in every.items():
        for k, (i, n) in enumerate(at):
            near = [j for j, _ in at[k:] if j - i <= 4]
            if n + len(near) - 1 < 2 or k and i - at[k - 1][0] <= 4:
                continue
            pad, v = re.match(' *', rows[i])[0], fresh(src)
            body = ''.join(rows[:i]) + f'{pad}{v} = (s8 *) &{d};\n' + ''.join(r.replace('&' + d, v) if j in near else r for j, r in enumerate(rows[i:], i))
            out.append(declare(body, f's8 *{v};'))
    return out


def variants(src, asm):
    out = []
    for f in (lambda: normal(src, asm), lambda: width(src, asm), lambda: same_kind(src), lambda: tested(src), lambda: text_var(src), lambda: by_value(src), lambda: small_types(src), lambda: random_(src), lambda: drop_arg(src)[:40], lambda: give_back(src), lambda: hidden_args(src, asm)[:60],
              lambda: call_order(src)[:120], lambda: some_first(src), lambda: moved(src)[:80], lambda: pairs(src) + pairs(src, 2), lambda: counted(src), lambda: assign_test(src, asm), lambda: early(src), lambda: backwards(src), lambda: wide(src), lambda: in_place(src),
              lambda: bytes_(src), lambda: address(src), lambda: swapped(src), lambda: one_var(src)):
        try:
            out += f()
        except Exception as e:  # noqa: BLE001 - a rule that trips on an odd draft gives nothing
            print('shapes_o1', repr(e)[:120], flush=True)
    return [x for x in dict.fromkeys(out) if x != src]
