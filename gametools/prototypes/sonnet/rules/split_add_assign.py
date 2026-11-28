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


ID = 'split_add_assign'
DESC = 'split "r = call(...) + x ;" into "r = call(...) ; r += x ;" (call result kept in r, add scheduled separately)'


def rewrite(src, name):
    try:
        b = _body(src, name)
        if not b:
            return []
        m, i, j = b
        body = src[i:j]
        out = []
        pat = r"^([ \t]*)(\w+)[ \t]*=[ \t]*(\w+[ \t]*\([^;{}]*\))[ \t]*\+[ \t]*([^;{}()]+?)[ \t]*;"
        for s in re.finditer(pat, body, re.M):
            ind, v = s.group(1), s.group(2)
            rep = ind + v + " = " + s.group(3) + ";\n" + ind + v + " += " + s.group(4) + ";"
            out.append(src[:i] + body[:s.start()] + rep + body[s.end():] + src[j:])
            if len(out) >= 40:
                break
        return out
    except Exception:
        return []
