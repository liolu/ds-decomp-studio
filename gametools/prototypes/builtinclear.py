"""builtinclear.py NAME FILE OUT --profile P : struct-zero -> __builtin__clear lever.

Run from the game dir. Rewrites every "zero a whole object" form in FILE into mwcc's intrinsic
`__builtin__clear(&X, sizeof(X))`, one site at a time then all together, judges each variant with
workbench.py judge --profile P, and writes the best to OUT.

Forms rewritten:
  memset(&X, 0, N);  memset(X, 0, N);  __memset(...)        -> __builtin__clear(&X, N)
  X = z;  where z is a `static const T z = {0};` (or a local `T z = {0};`)  -> __builtin__clear(&X, sizeof(X))
  X = (T){0};                                                  -> __builtin__clear(&X, sizeof(X))
  { static const T z = {0}; X = z; } blocks are rewritten as a whole.

Why: on mwcc 1.2 (thumb and ARM) `__builtin__clear` of an aligned word-sized object is emitted IN PLACE as the
same unrolled `movs r0,#0; adds r1,r0,#0 ...; stmia rP!,{r0-r3} x2; subs rN` loop that a local `T b = {0}` gets,
while every C form ({0} copy, compound literal, memset, C++ T()) builds a stack temp + ldmia/stmia copy or calls
memset. Closed func_ov123_020a9cb0 (HoM ov123, 58-word global zeroed with stmia{r0-r3}x2 x7 + stmia{r0,r1};
46 diffs -> match on 1.2/sp2p3 -thumb, r60 c25). Look for it whenever the target zeroes a global/struct with
stmia of r0-r3 all equal to 0 and no memset call.
"""
import json
import os
import re
import subprocess
import sys

GT = os.path.join("..", "..", "..", "..", "studio", "gametools")


def judge(name, path, prof):
    r = subprocess.run([sys.executable, os.path.join(GT, "workbench.py"), "judge", "--profile", prof, name, path],
                       capture_output=True, text=True, timeout=110)
    t = r.stdout
    i = t.find("{")
    try:
        d = json.loads(t[i:])
        return (0 if d.get("match") else 1, d.get("diffs", 9999), d.get("size"))
    except Exception:
        return (2, 99999, None)


def sites(src):
    out = []
    # block form { static const T z = {0}; X = z; }
    for m in re.finditer(r"\{\s*(?:static\s+)?(?:const\s+)?\w+\s+(\w+)\s*=\s*\{\s*0\s*\}\s*;\s*([\w.\[\]>-]+)\s*=\s*\1\s*;\s*\}", src):
        out.append((m.span(), "__builtin__clear(&%s, sizeof(%s));" % (m.group(2), m.group(2))))
    for m in re.finditer(r"\b(?:__)?memset\s*\(\s*(&?)([\w.\[\]>-]+)\s*,\s*0\s*,\s*([^;]+?)\)\s*;", src):
        tgt = m.group(2) if m.group(1) == "" else "&" + m.group(2)
        out.append((m.span(), "__builtin__clear(%s, %s);" % (tgt, m.group(3))))
    for m in re.finditer(r"([\w.\[\]>-]+)\s*=\s*\(\s*\w+\s*\)\s*\{\s*0\s*\}\s*;", src):
        out.append((m.span(), "__builtin__clear(&%s, sizeof(%s));" % (m.group(1), m.group(1))))
    zeros = set(re.findall(r"(?:static\s+)?(?:const\s+)?\w+\s+(\w+)\s*=\s*\{\s*0\s*\}\s*;", src))
    for z in zeros:
        for m in re.finditer(r"(?<![\w.])([\w.\[\]>-]+)\s*=\s*%s\s*;" % re.escape(z), src):
            if not any(a <= m.start() < b for (a, b), _ in out):
                out.append((m.span(), "__builtin__clear(&%s, sizeof(%s));" % (m.group(1), m.group(1))))
    return sorted(out)


def apply(src, chosen):
    for (a, b), rep in sorted(chosen, reverse=True):
        src = src[:a] + rep + src[b:]
    return src


def main():
    args = sys.argv[1:]
    if "--profile" not in args or len(args) < 5:
        print(__doc__)
        sys.exit(1)
    k = args.index("--profile")
    prof = args[k + 1]
    del args[k:k + 2]
    name, path, out = args[:3]
    src = open(path).read()
    st = sites(src)
    if not st:
        print("no zero-fill site")
        return
    base = judge(name, path, prof)
    print("base", base)
    best = (base, src)
    variants = [[s] for s in st] + ([st] if len(st) > 1 else [])
    tmp = out + ".tmp.c"
    for v in variants:
        s2 = apply(src, v)
        open(tmp, "w").write(s2)
        r = judge(name, tmp, prof)
        print([x[1] for x in v], r)
        if r < best[0]:
            best = (r, s2)
    if os.path.exists(tmp):
        os.remove(tmp)
    open(out, "w").write(best[1])
    print("best", best[0], "->", out)


if __name__ == "__main__":
    main()
