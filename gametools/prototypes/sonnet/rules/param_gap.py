import re

ID = 'param_gap'
DESC = 'declare missing unused parameters in a gap (only arg1/arg3 present -> add arg0 / arg1,arg2) so later args keep their registers'


def rewrite(src, name):
    try:
        m = re.search(r"\b" + re.escape(name) + r"\s*\(([^;{}]*)\)\s*\{", src)
        if not m:
            return []
        txt = m.group(1).strip()
        ps = [] if txt in ("", "void") else [p.strip() for p in txt.split(",")]
        out = []
        n = 0
        for k, p in enumerate(ps):
            q = re.search(r"\barg(\d+)\s*$", p)
            if not q:
                n += 1
                continue
            idx = int(q.group(1))
            if idx > n:
                miss = ["s32 arg%d" % x for x in range(n, idx)]
                out.append(src[:m.start(1)] + ", ".join(ps[:k] + miss + ps[k:]) + src[m.end(1):])
            n = idx + 1
        return out[:40]
    except Exception:
        return []
