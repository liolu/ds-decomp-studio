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


ID = 'inline_alias'
DESC = 'replace a plain-local call argument by the expression it was assigned from (undo alias variable / shorten live range)'


def rewrite(src, name):
    try:
        b = _body(src, name)
        if not b:
            return []
        m, i, j = b
        body = src[i:j]
        out = []
        for a in re.finditer(r"^[ \t]*(\w+)[ \t]*=[ \t]*([^;{}=]+?)[ \t]*;", body, re.M):
            v, e = a.group(1), a.group(2)
            if re.search(r"\b" + v + r"\b", e) or len(e) > 60:
                continue
            tail = body[a.end():]
            n = re.search(r"\b\w+\s*\([^;{}]*?(?<![\w.>])" + v + r"(?=\s*[,)])", tail)
            if not n:
                continue
            k = n.end() - len(v)
            ex = e if re.fullmatch(r"[\w.]+", e) else "(" + e + ")"
            out.append(src[:i] + body[:a.end()] + tail[:k] + ex + tail[k + len(v):] + src[j:])
            if len(out) >= 40:
                break
        return out
    except Exception:
        return []
