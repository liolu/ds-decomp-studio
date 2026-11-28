import re


def _body(src, name):
    m = re.search(r"\b" + re.escape(name) + r"\s*\([^;{}]*\)\s*\{", src)
    if not m:
        return None
    i = m.end() - 1
    d = 0
    for j in range(i, len(src)):
        c = src[j]
        if c == "{":
            d += 1
        elif c == "}":
            d -= 1
            if d == 0:
                return m, i, j
    return None


ID = 'enum_zero_local'
DESC = 'type a scalar local that is assigned a constant as an anonymous enum {K = value} (changes constant materialisation / reg alloc)'


def rewrite(src, name):
    try:
        b = _body(src, name)
        if not b:
            return []
        m, i, j = b
        body = src[i:j]
        out = []
        for d in re.finditer(r"^([ \t]*)(?:s32|u32|int|s16|u16|u8|s8)[ \t]+(\w+)[ \t]*;", body, re.M):
            v = d.group(2)
            a = re.search(r"\b" + v + r"\s*=\s*(-?(?:0x[0-9A-Fa-f]+|\d+))\s*;", body)
            if not a:
                continue
            rep = d.group(1) + "enum { K_" + v + " = " + a.group(1) + " } " + v + ";"
            out.append(src[:i] + body[:d.start()] + rep + body[d.end():] + src[j:])
            if len(out) >= 40:
                break
        return out
    except Exception:
        return []
