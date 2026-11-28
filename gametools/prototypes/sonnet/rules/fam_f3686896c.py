"""Family f3686896c: fx sin/cos table index computed twice (not CSE'd)."""
import re

ID = "fam_f3686896c"
DESC = ("mwcc CSEs two identical Idx((s64)ang*K...) calls; wrap the argument of one call "
        "as (s32)(u32)ang so the second index computation stays separate (target recomputes it)")

_PAT = re.compile(r"\bIdx\(\s*([A-Za-z_]\w*)\s*\)")


def rewrite(src, name):
    try:
        out = []
        ms = list(_PAT.finditer(src))
        if len(ms) < 2:
            return out
        for m in ms:
            v = m.group(1)
            if v.startswith("(") or "u32" in v:
                continue
            new = src[:m.start()] + "Idx((s32)(u32)%s)" % v + src[m.end():]
            if new != src:
                out.append(new)
        return out
    except Exception:
        return []
