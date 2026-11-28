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


ID = 'accum_assign'
DESC = 'turn "x = K ;" into "x += K ;" when x was set to 0 earlier (same value, different codegen)'


def rewrite(src, name):
    try:
        b = _body(src, name)
        if not b:
            return []
        m, i, j = b
        body = src[i:j]
        out = []
        seen = set()
        for z in re.finditer(r"\b(\w+)\s*=\s*0\s*;", body):
            v = z.group(1)
            pat = r"(?<![\w.>\[])" + v + r"(\s*)=(\s*)(-?\d+|0x[0-9A-Fa-f]+)(\s*;)"
            for s in re.finditer(pat, body[z.end():]):
                if int(s.group(3), 0) == 0:
                    continue
                st = z.end() + s.start()
                if st in seen:
                    break
                seen.add(st)
                new = body[:st] + v + s.group(1) + "+=" + s.group(2) + s.group(3) + s.group(4) + body[z.end() + s.end():]
                out.append(src[:i] + new + src[j:])
                break
            if len(out) >= 40:
                break
        return out
    except Exception:
        return []
