"""castbitfield.py - turn a narrowing cast of a 32-bit struct field into a bitfield read, and judge.

`(u16)p->w40` and a `u32 w40 : 16;` bitfield give the same instructions (ldr; lsl #16; lsr #16) but not the same
virtual registers: the cast is lowered late, so its lsl temp gets the HIGHEST vreg number and mwcc's select
(descending index order, lowest free register) colours it first -> the loop constants around it are pushed into other
registers (whole loops renamed). The bitfield read creates the temp in source order.
radump.py showed it on putOneSomeFrame (r60 c15): 29 -> 0 diffs with `u32 w40 : 16; u32 w40hi : 16;`.

For each field NAME read through `(u16)`, `(s16)`, `(u8)` or `(s8)` (cast directly applied to an expression ending
in `->NAME` / `.NAME`) whose declaration in the file is `u32/s32/int/unsigned int NAME;`, the tool rewrites the
declaration as `T NAME : W; T NAME_hi : 32-W;` (T = u32 for unsigned casts, int for signed ones), drops the casts of
that field, and judges. One field at a time, then all fields that helped together. Best file -> OUT.

Usage (from the game dir):
  python build/hunt/r60/c15/t/castbitfield.py NAME FILE OUT --profile "2.0/sp1p5 -profile"
"""
import argparse
import os
import re
import subprocess
import sys

WB = os.path.join("..", "..", "..", "..", "studio", "gametools", "workbench.py")
CASTS = {"u16": (16, "u32"), "unsigned short": (16, "u32"), "s16": (16, "int"), "short": (16, "int"),
         "u8": (8, "u32"), "unsigned char": (8, "u32"), "s8": (8, "int"), "signed char": (8, "int")}
CAST_RE = re.compile(r"\(\s*(" + "|".join(re.escape(k) for k in CASTS) + r")\s*\)\s*")


def judge(name, path, profile):
    out = subprocess.run([sys.executable, WB, "judge", "--profile", profile, name, path],
                         capture_output=True, text=True, timeout=110).stdout
    m = re.search(r'"diffs": (\d+)', out)
    if '"match": true' in out:
        return 0
    return int(m.group(1)) if m else 10 ** 6


def operand_end(s, i):
    """End index of the postfix expression starting at s[i] (identifier or (...) followed by ->x .x [..])."""
    n = len(s)
    if i < n and s[i] == '(':
        d = 0
        while i < n:
            d += s[i] == '('
            d -= s[i] == ')'
            i += 1
            if d == 0:
                break
    else:
        m = re.match(r"[A-Za-z_]\w*", s[i:])
        if not m:
            return None
        i += m.end()
    while True:
        m = re.match(r"\s*(->|\.)\s*([A-Za-z_]\w*)", s[i:])
        if m:
            i += m.end()
            continue
        if i < n and s[i] == '[':
            d = 0
            while i < n:
                d += s[i] == '['
                d -= s[i] == ']'
                i += 1
                if d == 0:
                    break
            continue
        return i


def find_casts(s):
    """[(start, cast_end, operand_end, field, castname)]"""
    res = []
    for m in CAST_RE.finditer(s):
        e = operand_end(s, m.end())
        if e is None:
            continue
        f = re.search(r"(?:->|\.)\s*([A-Za-z_]\w*)\s*$", s[m.end():e])
        if f:
            res.append((m.start(), m.end(), e, f.group(1), m.group(1)))
    return res


def apply(s, field):
    casts = [c for c in find_casts(s) if c[3] == field]
    if not casts:
        return None
    width, typ = CASTS[casts[0][4]]
    decl = re.compile(r"\b(u32|s32|int|unsigned int|unsigned long|long)\s+" + field + r"\s*;")
    if not decl.search(s):
        return None
    for st, ce, _, _, _ in sorted(casts, reverse=True):
        s = s[:st] + s[ce:]
    return decl.sub("%s %s : %d; %s %s_hi : %d;" % (typ, field, width, typ, field, 32 - width), s, count=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("file")
    ap.add_argument("out")
    ap.add_argument("--profile", required=True)
    a = ap.parse_args()
    src = open(a.file, encoding="utf-8").read()
    tmp = a.out + ".tmp.c"
    base = judge(a.name, a.file, a.profile)
    print("base", base)
    best, best_s, good = base, src, []
    for field in sorted({c[3] for c in find_casts(src)}):
        v = apply(src, field)
        if v is None:
            continue
        open(tmp, "w", encoding="utf-8").write(v)
        d = judge(a.name, tmp, a.profile)
        print("  %-24s %d" % (field, d))
        if d < base:
            good.append(field)
        if d < best:
            best, best_s = d, v
    if len(good) > 1:
        v = src
        for field in good:
            v = apply(v, field) or v
        open(tmp, "w", encoding="utf-8").write(v)
        d = judge(a.name, tmp, a.profile)
        print("  all %s %d" % (",".join(good), d))
        if d < best:
            best, best_s = d, v
    if os.path.exists(tmp):
        os.remove(tmp)
    open(a.out, "w", encoding="utf-8").write(best_s)
    print("best", best, "->", a.out)


if __name__ == "__main__":
    main()
