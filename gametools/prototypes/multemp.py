"""multemp.py - hoist the compound operand of a multiplication into a named local, and judge.

ARMv4 `mul rd, rm, rs` needs rd != rm.  mwcc gives rm to the operand that is a named
variable (a local) and rs to the operand that is an expression temp, whatever the source
order of the operands (swapping `a * b` to `b * a` changes nothing).  When the target has
`sub r2, r0, r4 ; mul r0, r2, r3` (the difference in a fresh register, in rm) but the
candidate gives `sub r0, r0, r4 ; mul r0, r3, r0`, the original stored the difference in
a local first:  `s32 d = hi - lo; f(d * cur, tot);`.

The tool finds every `(EXPR) * X` / `X * (EXPR)` whose parenthesised EXPR is a + or -
expression, on a statement line, hoists EXPR into `s32 mtN = EXPR;` (inserted on the line
before the statement, with the declaration placed at the start of the enclosing block), judges
each variant alone, then greedily combines the ones that lowered the diff count, writes OUT.

Closed / improved: MoveScreenRGB_Aengine 43 -> 18 diffs (then 7 with two hand changes),
HoM r60 list c30.

Usage (from the game dir):
  python build/hunt/r60/c30/t/multemp.py NAME FILE OUT --profile "2.0/sp1p5 -profile" [--limit 12]
"""
import argparse
import json
import os
import re
import subprocess
import sys

WB = os.path.join("..", "..", "..", "..", "studio", "gametools", "workbench.py")


def judge(name, path, profile):
    out = subprocess.run([sys.executable, WB, "judge", "--profile", profile, name, path],
                         capture_output=True, text=True, timeout=110).stdout
    i = out.find("{")
    try:
        d = json.loads(out[i:])
    except Exception:
        return 10 ** 6
    if d.get("status") == "match":
        return 0
    if d.get("size") != d.get("target_size"):
        return 10 ** 5 + d.get("diffs", 0)
    return d.get("diffs", 10 ** 5)


def paren_groups(line):
    """(start, end) of each balanced (...) group in line (end exclusive)."""
    out, stack = [], []
    for j, c in enumerate(line):
        if c == "(":
            stack.append(j)
        elif c == ")" and stack:
            out.append((stack.pop(), j + 1))
    return out


def candidates(lines):
    """(line index, start, end) of each (a +/- b) group that is a multiplication operand."""
    res = []
    for i, l in enumerate(lines):
        s = l.strip()
        if not s.endswith(";") or "*" not in s or s.startswith(("/*", "typedef", "extern")):
            continue
        for a, b in paren_groups(l):
            inner = l[a + 1:b - 1]
            if not re.search(r"[^-+]\s[-+]\s", inner) or "," in inner:
                continue
            before = l[:a].rstrip()
            after = l[b:].lstrip()
            if before.endswith("*") or after.startswith("*") and not after.startswith("*="):
                # skip casts like (u32)(...) and function calls f(...)
                if re.search(r"[\w\]]\s*$", l[:a]):
                    continue
                res.append((i, a, b))
    return res


def apply(lines, picks):
    lines = list(lines)
    n = 0
    # rightmost first on each line so offsets stay valid
    for i, a, b in sorted(picks, key=lambda p: (p[0], -p[1])):
        l = lines[i]
        expr = l[a + 1:b - 1]
        name = "mt%d" % n
        n += 1
        indent = re.match(r"\s*", l).group(0)
        new = l[:a] + name + l[b:]
        decl = indent + "s32 " + name + " = " + expr + ";\n"
        if re.match(r"\s*(const\s+)?(s|u)(8|16|32|64)\s+\w", l) or re.match(r"\s*s32 mt\d", l):
            # a declaration line: the new local goes just before it (still in the decl list)
            lines[i] = decl + new
        else:
            # a statement: wrap it in a block so the declaration stays C89-legal
            lines[i] = indent + "{\n" + decl + new.rstrip("\n") + "\n" + indent + "}\n"
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("file")
    ap.add_argument("out")
    ap.add_argument("--profile", required=True)
    ap.add_argument("--limit", type=int, default=12)
    a = ap.parse_args()
    lines = open(a.file).read().splitlines(True)
    base = judge(a.name, a.file, a.profile)
    print("base", base, flush=True)
    cands = candidates(lines)[:a.limit]
    tmp = a.out + ".tmp.c"
    good = []
    for c in cands:
        open(tmp, "w").write("".join(apply(lines, [c])))
        s = judge(a.name, tmp, a.profile)
        print("%3d %6d  %s" % (c[0] + 1, s, lines[c[0]][c[1]:c[2]]), flush=True)
        if s < base:
            good.append((s, c))
    best, picks = base, []
    for s, c in sorted(good):
        if any(p[0] == c[0] for p in picks):
            continue  # one hoist per line (offsets)
        open(tmp, "w").write("".join(apply(lines, picks + [c])))
        s2 = judge(a.name, tmp, a.profile)
        if s2 < best:
            best, picks = s2, picks + [c]
    open(a.out, "w").write("".join(apply(lines, picks)))
    if os.path.exists(tmp):
        os.remove(tmp)
    print("best", best, "->", a.out)


if __name__ == "__main__":
    main()
