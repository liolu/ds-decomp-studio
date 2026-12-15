"""castpin.py NAME FILE OUT [--profile P] : keep struct locals in memory by a type-punned address.

Lever (closed func_ov123_020c8d2c, r60 c18, 1.2/sp3, 52 -> 0 diffs):
mwcc promotes a local struct to registers when it is only accessed by fields, even through `&v`
or an inline helper taking `T *`. Returning it by value from an inline helper instead gives TWO
memory copies (return temp + local, frame twice too big). The target had ONE stack copy per
struct, stored once (`str [sp,#k]`), with `ldr [rE]` reloaded after each store (the store aliases)
and the fields reloaded from the stack later. Writing the field through a cast address,
`((T *)(void *)&v)->f = ...` (or calling a helper `(s32 *)&v`), pins v in memory with one copy.

Signs to try it: target frame holds 8/16 bytes of locals never passed to a call, the same global /
pointer word is reloaded after each `str [sp,#k]`, candidate frame smaller (size miss) or two copies.

The tool finds every local declared `TypeName var;` whose type is not a builtin scalar, rewrites the
field WRITES `var.f =` (variant w) or every access `var.f` (variant a) to the cast form, for each
variable alone then all together, judges each with workbench.py and writes the best to OUT.
Run from the game dir.
"""
import argparse
import json
import re
import subprocess
import sys

SCALARS = {"s8", "u8", "s16", "u16", "s32", "u32", "s64", "u64", "int", "char", "short", "long",
           "unsigned", "signed", "void", "BOOL", "f32", "f64", "float", "double", "vs32", "vu32",
           "vu16", "vs16", "vu8", "vs8", "return", "goto", "else"}


def judge(name, path, profile):
    cmd = [sys.executable, "../../../../studio/gametools/workbench.py", "judge", "--profile", profile,
           name, path]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=115).stdout
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except Exception:
        return 9999, "error"
    diffs = d.get("diffs")
    if d.get("status") == "match":
        return 0, "match"
    return (diffs if isinstance(diffs, int) else 9999), d.get("status")


def locals_of(src):
    found = []
    for m in re.finditer(r"^\s+([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*;", src, re.M):
        t, v = m.group(1), m.group(2)
        if t in SCALARS or t == "struct":
            continue
        if re.search(r"\b%s\.\w+" % re.escape(v), src):
            found.append((t, v))
    return found


def rewrite(src, t, v, writes_only):
    cast = "((%s *)(void *)&%s)->" % (t, v)
    if writes_only:
        pat = re.compile(r"\b%s\.(\w+)(\s*(?:[-+*/|&^]|<<|>>)?=(?!=))" % re.escape(v))
        return pat.sub(lambda m: cast + m.group(1) + m.group(2), src)
    return re.sub(r"\b%s\.(\w+)" % re.escape(v), lambda m: cast + m.group(1), src)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("file")
    ap.add_argument("out")
    ap.add_argument("--profile")
    a = ap.parse_args()
    src = open(a.file).read()
    prof = a.profile
    if not prof:
        m = re.match(r"/\* compiler: (.*?) \*/", src)
        prof = m.group(1) if m else "2.0/sp1p5"
    locs = locals_of(src)
    print("struct locals:", locs)
    base, st = judge(a.name, a.file, prof)
    print("base", base, st)
    best = (base, src, "base")
    tmp = a.out + ".tmp.c"
    variants = []
    for wo in (True, False):
        tag = "w" if wo else "a"
        for t, v in locs:
            variants.append(("%s:%s" % (tag, v), rewrite(src, t, v, wo)))
        if len(locs) > 1:
            s = src
            for t, v in locs:
                s = rewrite(s, t, v, wo)
            variants.append(("%s:all" % tag, s))
    for label, s in variants:
        if s == src:
            continue
        open(tmp, "w").write(s)
        d, st = judge(a.name, tmp, prof)
        print(label, d, st)
        if d < best[0]:
            best = (d, s, label)
        if d == 0:
            break
    open(a.out, "w").write(best[1])
    print("best", best[2], best[0], "->", a.out)


if __name__ == "__main__":
    main()
