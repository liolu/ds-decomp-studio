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


ID = 'scope_split'
DESC = 'inside a bare { } block, close it after a nested "}" and reopen one ("}{" scope split) to end local lifetimes'


def rewrite(src, name):
    try:
        b = _body(src, name)
        if not b:
            return []
        m, i, j = b
        body = src[i:j]
        out = []
        stack = []  # True when the brace is a bare block
        for k, c in enumerate(body):
            if k == 0:
                continue
            if c == "{":
                pre = body[:k].rstrip()
                stack.append(pre[-1:] in (";", "}", "{"))
            elif c == "}":
                bare = stack.pop() if stack else False
                if stack and stack[-1] and not bare:
                    rest = body[k + 1:].lstrip()
                    if rest and not rest.startswith("}") and not rest.startswith("else") and not rest.startswith("while"):
                        out.append(src[:i] + body[:k + 1] + "\n}\n{" + body[k + 1:] + src[j:])
                if len(out) >= 40:
                    break
        return out
    except Exception:
        return []
