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


ID = 'cmp_zero_var'
DESC = 'compare against a local known to be 0 instead of literal 0 ("n > 0" -> "n > z", z = 0 earlier); reuses the zero register'


def rewrite(src, name):
    try:
        b = _body(src, name)
        if not b:
            return []
        m, i, j = b
        body = src[i:j]
        out = []
        for z in re.finditer(r"\b(\w+)\s*=\s*(?:\([^)]*\)\s*)?0\s*;", body):
            v = z.group(1)
            tail = body[z.end():]
            for c in re.finditer(r"(\b\w+\s*(?:>=|<=|>|<|!=|==)\s*)0(?![\w.])", tail):
                if re.search(r"\b" + v + r"\s*=[^=]", tail[:c.start()]):
                    break
                st = z.end() + c.end() - 1
                out.append(src[:i] + body[:st] + v + body[st + 1:] + src[j:])
                break
            if len(out) >= 40:
                break
        return out
    except Exception:
        return []
