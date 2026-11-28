"""Family f0e375876 (Sims 2 stack-block builders): a literal that is both stored in
the argument struct and passed as the last argument of the next call is kept in one
register by mwcc only when its store sits right before that call (after the other
field stores).  Move the earlier `s.fX = LIT;` store to just before the call."""
import re

ID = "fam_f0e375876"
DESC = "move a store of LIT to right before the call that also takes LIT as its last argument"

_CALL = re.compile(r"^(\s*)(?:[\w.\[\]>\-\s*()]+=\s*)?\(?\w+\)?\s*\w+\s*\((.*?),\s*(-?(?:0x[0-9A-Fa-f]+|\d+))\s*\)\s*;\s*$")
_STORE = re.compile(r"^\s*[\w.\[\]>\-\s*()+]+=\s*(-?(?:0x[0-9A-Fa-f]+|\d+))\s*;\s*$")


def _val(t):
    try:
        return int(t, 0)
    except Exception:
        return None


def rewrite(src, name):
    out = []
    try:
        lines = src.split("\n")
        for i, ln in enumerate(lines):
            m = _CALL.match(ln)
            if not m:
                continue
            v = _val(m.group(3))
            if v is None or v in (0, 1, -1):
                continue
            for j in range(i - 1, -1, -1):
                s = lines[j]
                if s.strip().startswith("}") or "(" in s and "=" not in s:
                    break
                sm = _STORE.match(s)
                if sm and _val(sm.group(1)) == v:
                    if j != i - 1:
                        new = lines[:j] + lines[j + 1:i] + [s] + lines[i:]
                        out.append("\n".join(new))
                    break
    except Exception:
        return []
    return out
