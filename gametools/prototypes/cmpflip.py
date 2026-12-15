"""cmpflip.py - mirror the operands of each comparison (a >= b  ->  b <= a) and judge.

mwcc builds its expression tree in source order, so `FX(x) >= y << 12` and `y << 12 <= FX(x)`
give the same compare but a different vreg numbering / colouring order: whole loops come out
with rotated registers. This tool flips every top-level comparison found in if/while conditions
(split on top-level && and ||), one at a time, judges each with workbench.py judge, then keeps
every flip that lowered the diff count (greedy) and writes the best file to OUT.

Closed: func_ov112_020e6940 (28 -> 0, `data.x << 12 <= FX_Mul(step, i)` like its matched
sibling func_ov116_020e3b4c).

Usage (from the game dir):
  python build/hunt/r60/c14/t/cmpflip.py NAME FILE OUT --profile "2.0/sp1p5 -O2,p" [--limit 20]
"""
import argparse
import json
import os
import re
import subprocess
import sys

WB = os.path.join("..", "..", "..", "..", "studio", "gametools", "workbench.py")
MIRROR = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "==", "!=": "!="}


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


def cond_spans(src):
    """Yield (start, end) of the text inside if(...) / while(...) parentheses."""
    for m in re.finditer(r"\b(if|while)\s*\(", src):
        depth, j = 1, m.end()
        while j < len(src) and depth:
            depth += {"(": 1, ")": -1}.get(src[j], 0)
            j += 1
        yield m.end(), j - 1


def top_split(text, seps):
    """Split text at top-level occurrences of seps; returns list of (start, end)."""
    parts, depth, last, j = [], 0, 0, 0
    while j < len(text):
        c = text[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0:
            for s in seps:
                if text.startswith(s, j):
                    parts.append((last, j))
                    last = j + len(s)
                    j += len(s) - 1
                    break
        j += 1
    parts.append((last, len(text)))
    return parts


def find_cmp(text):
    """Top-level relational operator in text: (pos, op) or None."""
    depth, j = 0, 0
    while j < len(text):
        c = text[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0:
            two = text[j:j + 2]
            if two in ("<=", ">=", "==", "!="):
                return j, two
            if c in "<>" and two not in ("<<", ">>") and text[j - 1:j + 1] not in ("<<", ">>") \
                    and text[j - 1] != "-":
                return j, c
        j += 1
    return None


def candidates(src):
    out = []
    for a, b in cond_spans(src):
        cond = src[a:b]
        for s, e in top_split(cond, ["&&", "||"]):
            piece = cond[s:e]
            fc = find_cmp(piece)
            if not fc:
                continue
            pos, op = fc
            lhs, rhs = piece[:pos].strip(), piece[pos + len(op):].strip()
            if not lhs or not rhs or lhs.startswith("!") or len(top_split(piece, [","])) > 1:
                continue
            lead = piece[:len(piece) - len(piece.lstrip())]
            trail = piece[len(piece.rstrip()):]
            new = "%s%s %s %s%s" % (lead, rhs, MIRROR[op], lhs, trail)
            out.append((a + s, a + e, new))
    return out


def apply(src, edits):
    for s, e, new in sorted(edits, reverse=True):
        src = src[:s] + new + src[e:]
    return src


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("file")
    ap.add_argument("out")
    ap.add_argument("--profile", required=True)
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()
    src = open(a.file).read()
    tmp = a.out + ".try.c"
    base = judge(a.name, a.file, a.profile)
    print("base", base)
    cands = candidates(src)[:a.limit]
    good = []
    for k, ed in enumerate(cands):
        open(tmp, "w").write(apply(src, [ed]))
        d = judge(a.name, tmp, a.profile)
        print("%2d %6d  %s" % (k, d, ed[2].strip()))
        if d < base:
            good.append((d, ed))
    best_src, best = src, base
    if good:
        good.sort(key=lambda x: x[0])
        chosen = []
        for d, ed in good:
            trial = apply(src, chosen + [ed])
            open(tmp, "w").write(trial)
            dd = judge(a.name, tmp, a.profile)
            if dd < best:
                best, best_src, chosen = dd, trial, chosen + [ed]
    open(a.out, "w").write(best_src)
    if os.path.exists(tmp):
        os.remove(tmp)
    print("best", best, "->", a.out)


if __name__ == "__main__":
    main()
