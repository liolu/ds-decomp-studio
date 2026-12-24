#!/usr/bin/env python3
"""Struct copies: `ldm r4!, {r0-r3}; stm lr!, {r0-r3}; ...` (and the loop of mwcc for the long ones) is one assignment.

m2c writes one line per word, which never compiles back to ldm / stm. `before(asm)` puts a call `__copyN(to, from)` in
place of each copy, `after(src)` turns it into `*(CopyN *) to = *(CopyN *) from;`. Used by abisweep.py.
Hotel Dusk 2026-12-24: 201 of the 1595 open functions have one.
"""
import re

LDM = re.compile(r"ldm(?:ia)? (r\d+|ip|lr|sp)(!?), \{([^}]*)\}$")
STM = re.compile(r"stm(?:ia)? (r\d+|ip|lr|sp)(!?), \{([^}]*)\}$")
ARGS = ("r0", "r1", "r2", "r3")


def reads(ins, r):
    """Does the instruction read the register? (None: it writes it without reading it)"""
    m = re.match(r"(\w+)\s*(.*)$", ins)
    op, args = m[1], m[2]
    names = re.findall(r"\b(?:r\d+|ip|lr|sp|pc)\b", args)
    if op.startswith("bl"):
        return True if r in ARGS else False  # may be an argument
    if op.startswith(("str", "stm", "cmp", "cmn", "tst", "teq", "push", "b")):
        return r in names
    first = names[:1]
    if r in (names[1:] if not op.startswith("ldm") else first):
        return True
    if r in (first if not op.startswith("ldm") else names[1:]):
        return None if not re.search(r"(eq|ne|hs|lo|mi|pl|hi|ls|ge|lt|gt|le)$", op) else True
    return False


def free(ins, a, b, regs, moved, last=False):
    """Can this instruction go after the whole copy?"""
    if ins.endswith(":") or re.match(r"(b|bx|bl|blx|pop|push|ldm|stm|cmp|tst|cmn|teq|str)\w*\b", ins):
        return False
    if re.match(r"\w+s (?:r\d+|ip|lr),", ins) and not re.match(r"(subs|adds|movs)", ins) is None:
        return False
    names = re.findall(r"\b(?:r\d+|ip|lr|sp|pc)\b", ins.partition(" ")[2])
    if not names or names[0] in (b,) or names[0] == a and not last or regs & set(names):
        return False
    return not ({a, b} & set(names[1:]) and (moved or {a, b} & set(names[1:]) & {"ip", "lr"}))


def dead(lines, i, regs):
    """Are these scratch registers written before they are read after line i? (up to the end of the block)"""
    left = set(regs)
    for l in lines[i:]:
        t = l.split(";")[0].strip()
        if not t or t.endswith(":"):
            if t:
                break
            continue
        if re.match(r"bl\b", t):  # the arguments not set since the copy: unknown, they were not live values of ours
            return True
        for r in list(left):
            k = reads(t, r)
            if k:
                return False
            if k is None:
                left.discard(r)
        if re.match(r"(b|bx|pop)", t):
            break
    return True


def before(asm):
    L = asm.split("\n")
    code = [l.split(";")[0].strip() for l in L]
    out, i, n = [], 0, 0
    while i < len(L):
        # the loop: `mov rC, #K` somewhere above, a label, pairs, subs, bne
        start, k, words, loop = i, i, 0, None
        a = b = None
        used = set()
        if (m := re.match(r"(\.L\w+):$", code[i])):
            loop, k = m[1], i + 1
        mid, pre = [], []

        def pairs(k, words, a, b):
            open_, moved = True, bool(words)
            while open_ and k + 1 < len(L):
                x = LDM.match(code[k])
                if not x and words:  # what the scheduler put between two pairs
                    q = k
                    while q < min(k + 5, len(L)) and code[q] and free(code[q], a, b, set(ARGS), moved) and not LDM.match(code[q]):
                        q += 1
                    if q < len(L) and q > k and (x := LDM.match(code[q])) and x[1] == a:
                        between = L[k:q]
                        k = q
                    else:
                        break
                else:
                    between = []
                if not x or a not in (None, x[1]):
                    break
                r = [q.strip() for q in x[3].split(",")]
                j = k + 1
                own = []
                while j < min(k + 7, len(L)) and not STM.match(code[j]) and code[j]:
                    if free(code[j], x[1], None, set(r), moved, not x[2]):
                        own.append(j)
                    elif words or not re.match(r"(add (?:r3|ip|lr|r\d+), sp, #\w+|mov (?:r3|ip|lr|r\d+), (?:r[4-9]|r1[01]))$", code[j]):
                        break
                    j += 1
                y = STM.match(code[j]) if j < len(L) else None
                if not y or x[3] != y[3] or b not in (None, y[1]) or any(
                        not free(code[q], x[1], y[1], set(r), moved, not x[2]) and re.match(r"\w+ (\w+)", code[q])[1] != y[1] for q in range(k + 1, j)):
                    break
                pre.extend(L[q] for q in range(k + 1, j) if re.match(r"\w+ (\w+)", code[q])[1] == y[1])
                a, b = x[1], y[1]
                mid.extend(between + [L[q] for q in range(k + 1, j) if re.match(r"\w+ (\w+)", code[q])[1] != y[1]])
                used.update(r)
                words += len(r)
                open_ = bool(x[2] and y[2])
                moved = True
                k = j + 1
            return k, words, a, b, open_
        k, words, a, b, more = pairs(k, 0, None, None)
        count = None
        if loop:
            m = re.match(r"subs (r\d+|ip|lr), \1, #0x1$", code[k]) if words and k + 1 < len(L) else None
            if m and code[k + 1] == f"bne {loop}" and sum(f" {loop}" in c for c in code) == 1:
                for q in range(len(out) - 1, max(-1, len(out) - 14), -1):
                    t = out[q].split(";")[0].strip()
                    if (c := re.match(rf"mov {m[1]}, #(\w+)$", t)):
                        count = int(c[1], 0)
                        break
                    if t.endswith(":") or re.match(r"b", t):
                        break
            if not count:
                out.append(L[i])
                i += 1
                continue
            words *= count
            k, w2, a, b, more = pairs(k + 2, 0, a, b)
            words += w2
            del out[q]
        elif not words:
            out.append(L[i])
            i += 1
            continue
        if more:  # the last word alone: `ldr r1, [lr]; ...; str r1, [ip]`
            x = next((q for q in range(k, min(k + 5, len(L))) if re.match(rf"ldr (r[0-3]), \[{a}, #0x0\]$", code[q])), None)
            if x is not None and all(free(c, a, b, set(), True) for c in code[k:x]):
                t = code[x].split()[1].rstrip(",")
                y = next((q for q in range(x + 1, min(x + 6, len(L))) if code[q] == f"str {t}, [{b}, #0x0]"), None)
                if y is not None and all(free(c, a, b, {t}, True, True) for c in code[x + 1:y]):
                    mid += L[k:x] + L[x + 1:y]
                    used.add(t)
                    words += 1
                    k = y + 1
        again, lost = [], False  # what lives on in a register that a call destroys is computed again after it
        for r in ("ip", "lr", *ARGS):
            if r in used or dead(L, k, {r}) and r not in (a, b) or dead(L, k, {r}):
                lost |= r in used and not dead(L, k, {r})
                continue
            src = [*out[-30:], *pre]
            at = next((q for q in range(len(src) - 1, -1, -1) if re.match(rf"\s+\w+ {r}\b", src[q]) and not re.match(r"\s+(str|cmp|tst|cmn)", src[q])), None)
            d = src[at] if at is not None else ""
            m = re.match(r"\s+(?:(?:add|sub) \w+, (sp|r[4-9]|r1[01]), #\w+|ldr \w+, \.L\w+|mov \w+, (r[4-9]|r1[01]|#\w+)|mvn \w+, #\w+)\s*$", d)
            if m and not any(re.match(rf"\s+\w+ {x}\b", t) and not re.match(r"\s+(str|cmp|tst|cmn)", t) for x in (m[1], m[2]) if x and x[0] == "r" for t in src[at + 1:]):
                again.append(d)
            else:
                lost = True
        if words < 3 or a == "sp" and b == "sp" or lost:
            if loop:
                return asm  # the counter is gone already: leave the function alone
            out.append(L[i])
            i += 1
            continue
        d = next((t for t in reversed([*out[-25:], *pre]) if re.match(rf"\s+\w+ {b}\b", t)), "")
        if re.match(rf"\s+mov {b}, sp$", d):
            out += [f"    mov r0, {a}", f"    bl __byval{words * 4}", *(f"    str r0, [sp, #{4 * q:#x}]" for q in range(words)), *again, *mid]
            n += 1
            i = k
            continue
        out += pre
        out += [f"    mov r3, {a}", f"    mov r0, {b}" if b != "r3" else "", "    mov r1, r3"] if b != "r3" else [f"    mov r2, {a}", "    mov r0, r3", "    mov r1, r2"]
        out.append(f"    bl __copy{words * 4}")
        out += again + mid
        n += 1
        i = k
    return "\n".join(l for l in out if l) if n else asm


def by_value_callees(asm):
    """The functions that take one of the structs given by value: their arguments are counted on the stack"""
    out, wait = set(), False
    for l in asm.split("\n"):
        if m := re.match(r"\s+bl (\w+)$", l):
            if m[1].startswith("__byval"):
                wait = True
            elif wait:
                out.add(m[1])
                wait = False
    return out


def protos(asm):
    return [f"void {f}(void *, void *);" for f in dict.fromkeys(re.findall(r"\bbl (__copy\d+)$", asm, re.M))] + [
        f"s32 {f}(void *);" for f in dict.fromkeys(re.findall(r"\bbl (__byval\d+)$", asm, re.M))]


def by_value(src):
    """`t = __byval36(p); f(a, t, t, t, t, t, t, t, t, t, b)` = `f(a, *(Copy36 *) p, b)`"""
    src = re.sub(r"^\w[\w ]* __byval\d+\([^;{\n]*\);[^\n]*\n", "", src, flags=re.M)
    for m in reversed(list(re.finditer(r"^ *(\w+) = __byval(\d+)\((.*)\);\n", src, re.M))):
        n = int(m[2]) // 4
        run = rf"(?:\(s32\) )?{m[1]}\b(?:, (?:\(s32\) )?{m[1]}\b){{{n - 1}}}"
        p = m[3] if re.fullmatch(r"&?\w+", m[3]) else f"({m[3]})"
        rest = src[m.end():]
        # m2c left the words on the stack as variables: `sp0 = t; sp4 = t; ...; sp24 = b; f(a);`
        call = re.search(r"^[^\n]*\b(func_\w+)\(", rest, re.M)
        words = {int(q[1], 16): q for q in re.finditer(r"^ *sp([0-9A-F]+) = ([^\n]*);\n", rest[:call.start()], re.M)} if call else {}
        if words and all(4 * i in words for i in range(n)):
            args, o = [f"*(Copy{m[2]} *) {p}"], 4 * n
            while o in words:
                args.append(words[o][2])
                o += 4
            d, e = 0, call.end() - 1
            while e < len(rest):
                d += {"(": 1, ")": -1}.get(rest[e], 0)
                if not d:
                    break
                e += 1
            gone = [words[x] for x in range(0, o, 4)]
            rest = rest[:e] + ", " + ", ".join(args) + rest[e:]
            for q in sorted(gone, key=lambda q: -q.start()):
                rest = rest[:q.start()] + rest[q.end():]
            src = src[:m.start()] + rest
            for x in [m[1], *(f"sp{x:X}" for x in range(0, o, 4))]:
                if len(re.findall(rf"\b{x}\b", src)) == 1:
                    src = re.sub(rf"^    [\w ]+?\**{x};\n", "", src, flags=re.M)
            src = re.sub(rf"^(\w[\w ]*?[ *]+{call[1]})\([^;{{\n]*\);[^\n]*\n", r"\1();\n", src, flags=re.M)
            continue
        rest, k = re.subn(run, lambda _: f"*(Copy{m[2]} *) {p}", rest, count=1)
        if k:
            src = src[:m.start()] + rest
            if len(re.findall(rf"\b{m[1]}\b", src)) == 1:
                src = re.sub(rf"^    [\w ]+?\**{m[1]};\n", "", src, flags=re.M)
    return src


def after(src):
    src = by_value(src)
    sizes = sorted({int(x) for x in re.findall(r"\b(?:__copy|Copy)(\d+)\b", src)})
    if not sizes:
        return src
    src = re.sub(r"^\w[\w ]* __copy\d+\([^;{\n]*\);[^\n]*\n", "", src, flags=re.M)
    src = re.sub(r"^( *)__copy(\d+)\((.*)\);$", _assign, src, flags=re.M)
    types = "".join(f"typedef struct {{\n    s32 w[{n // 4}];\n}} Copy{n};\n" for n in sizes)
    return src.replace('#include "m2c.h"\n', f'#include "m2c.h"\n\n{types}', 1)


def _assign(m):
    d, parts, a = 0, [], 0
    for i, c in enumerate(m[3]):
        d += (c in "([") - (c in ")]")
        if c == "," and not d:
            parts.append(m[3][a:i].strip())
            a = i + 1
    parts.append(m[3][a:].strip())
    if len(parts) != 2:
        return m[0]
    p = [x if re.fullmatch(r"&?\w+", x) else f"({x})" for x in parts]
    return f"{m[1]}*(Copy{m[2]} *) {p[0]} = *(Copy{m[2]} *) {p[1]};"
