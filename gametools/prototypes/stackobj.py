#!/usr/bin/env python3
"""The objects on the stack: m2c declares one word for each `&spN` it sees, so the frame is too small.

An object goes from its address to the next one (or the end of the frame). A slot whose address is never taken is a
member of the object before it when it is only read, or only written (filled, then given by address); a slot that is
written and read is a variable the compiler spilled. A struct copy says the size of what it fills.
Hotel Dusk 2026-12-24: 598 of the 1595 open functions have stack objects. Used by abisweep.py.
"""
import re


def frame_of(asm):
    """Bytes of locals, without the arguments given on the stack"""
    n = 0
    for m in re.finditer(r"^\s+(?:sub sp, sp, #(\w+)|(bl)\b|\.L)", asm, re.M):
        if not m[1]:
            break
        n += int(m[1], 0)
    return n


def fix(src, frame, descending=True, word="s32"):
    h = re.search(r"\) \{\n", src)
    if not h or not frame:
        return src
    head, body = src[:h.end()], src[h.end():]
    decl = {m[2]: (int(m[3], 16), m[1].strip(), m[0]) for m in re.finditer(r"^    ([\w ]+?\**) *\b(sp([0-9A-F]+));\n", body, re.M)}
    if not decl:
        return src
    code = body
    for _o, _t, line in decl.values():
        code = code.replace(line, "", 1)
    taken, spill, inside = set(), set(), set()
    for v in decl:
        if re.search(rf"&{v}\b", code):
            taken.add(v)
            continue
        written = bool(re.search(rf"^ *{v} (?:[-+*/|&^]|<<|>>)?= ", code, re.M))
        read = bool(re.search(rf"\b{v}\b(?! = )", re.sub(rf"^( *){v} = ", r"\1", code, flags=re.M)))
        (spill if written and read else inside).add(v)
    if not taken:
        return src
    at = {decl[v][0]: v for v in taken}
    # what a copy fills is one object
    least = {}
    for m in re.finditer(r"\*\(Copy(\d+) \*\) &(sp[0-9A-F]+)\b", code):
        least[m[2]] = max(least.get(m[2], 0), int(m[1]))
    for v, n in least.items():
        o = decl[v][0] if v in decl else None
        for w in list(taken | spill):
            if o is not None and o < decl[w][0] < o + n:
                taken.discard(w)
                spill.discard(w)
                inside.add(w)
    starts = sorted(decl[v][0] for v in taken)
    ends = sorted({decl[v][0] for v in spill | taken} | {frame})
    size, owner = {}, {}
    for o in starts:
        size[at[o]] = max(4, min(e for e in ends if e > o) - o) if o < frame else 4
    for w in inside:
        o = decl[w][0]
        below = [s for s in starts if s < o]
        if below:
            owner[w] = (at[below[-1]], o - below[-1])
    for w, (v, d) in owner.items():
        t = decl[w][1].replace("M2C_UNK", word)
        code = re.sub(rf"&{w}\b", f"((s8 *) &{v} + {d})", code)
        code = re.sub(rf"\b{w}\b", f"M2C_FIELD(&{v}, {t} *, {d})", code)
    lines = []
    for v in sorted(taken, key=lambda v: decl[v][0], reverse=descending):
        t, n = decl[v][1].replace("M2C_UNK", word), size[v]
        code = re.sub(rf"\(&{v}(?:\[0\])?\)\[", f"(({t} *) \0{v})[", code).replace(f"{v}[0]", f"(({t} *) \0{v})[0]")
        if n <= 4 and v not in {x for x, _ in owner.values()}:
            lines.append(f"    {t} {v};\n")
            code = re.sub(rf"&{v} \+ ", f"(s8 *) &{v} + ", code)
            continue
        code = re.sub(rf"&{v} \+ ", f"(s8 *) {v} + ", code)
        code = re.sub(rf"&{v}\b", f"\0{v}", code)
        code = re.sub(rf"(?<!\0)(?<!\(s8 \*\) )\b{v}\b(?!\[)", f"M2C_FIELD(\0{v}, {t} *, 0)", code).replace("\0", "")
        lines.append(f"    s32 {v}[{(n + 3) // 4}];\n")
    rest = "".join(decl[v][2].replace("M2C_UNK", "s32") for v in decl if v not in taken and v not in owner)
    # `*(sp0 + i * 16 + j * 8)`: bytes, but a word is read
    code = re.sub(r"\(s8 \*\) \(s8 \*\)", "(s8 *)", code)
    code = re.sub(r"\*(?=\(\(?\(?s8 \*\) &?sp[0-9A-F]+ \+ )", f"*({word} *) ", code)
    code = re.sub(r"\*(?=\(\(\(s8 \*\) &?sp[0-9A-F]+ \+ )", f"*({word} *) ", code)
    return head + "".join(lines) + rest + code
