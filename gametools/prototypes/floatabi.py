#!/usr/bin/env python3
"""Which arguments and results are floats, for every function of the game (soft float: f32 in one register, f64 in two).

    python <studio>/gametools/prototypes/floatabi.py [-j 10] [--rounds 3]     -> build/hunt/fabi.json

The registers do not say it, but a wrong guess never matches: `s32 f(); f(x)` with a f32 x converts it to f64 in C.
m2c reads each function with what is already known of its callees; what it finds (own parameters, results, arguments
that it has to write `M2C_BITWISE(s32, x)`) is known in the next round, so it goes up and down the calls.
The names of the float helpers must be there first: fpnames.py.

`fix(src)` makes a draft of m2c compile with these types: true prototypes for the callees that take floats (`void *`
where every call gives a pointer: mwcc keeps the address of a cast object in a register), and no M2C_BITWISE.
"""
import argparse
import collections
import json
import re
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auto_match as am  # noqa: E402

PATH = am.ROOT / "build" / "hunt" / "fabi.json"
KNOWN = None  # {function: [result or "", {register: "f32" / "f64"}]}
HELPER = re.compile(r"\bbl _(?:[fd]\w+|ll_\w*[fd])$", re.M)


def known():
    global KNOWN
    if KNOWN is None:
        KNOWN = {n: [r, {int(k): t for k, t in p.items()}] for n, (r, p) in
                 (json.loads(PATH.read_text(encoding="utf-8")) if PATH.exists() else {}).items()}
    return KNOWN


def balanced(s, i):
    d = 0
    for k in range(i, len(s)):
        d += {"(": 1, ")": -1}.get(s[k], 0)
        if not d:
            return k + 1
    return -1


def split(s):
    out, d, a = [], 0, 0
    for i, c in enumerate(s):
        d += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(c, 0)
        if c == "," and not d:
            out.append(s[a:i].strip())
            a = i + 1
    return out + [s[a:].strip()] if s.strip() else []


def params(name, n):
    """The parameter types for m2c: `n` registers, the floats known"""
    out, i, f = [], 0, known().get(name, ["", {}])[1]
    n = max([n] + [k + (2 if t == "f64" else 1) for k, t in f.items()])
    while i < n:
        t = f.get(i, "M2C_UNK")
        out.append(t)
        i += 2 if t == "f64" else 1
    return out


def result(name):
    return known().get(name, [""])[0]


def read(src, name):
    """What a draft says: {(function, register or -1): type}, and the integer arguments {(function, register)}"""
    out, ints = {}, set()
    regs = lambda types: [(sum(2 if t == "f64" else 1 for t in types[:i]), t) for i, t in enumerate(types)]
    m = re.search(rf"^(\w[\w ]*?[ *]+){name}\(([^)]*)\) \{{$", src, re.M)
    if not m:
        return out, ints
    if m[1].strip() in ("f32", "f64"):
        out[name, -1] = m[1].strip()
    elif re.search(r"return M2C_BITWISE\(s32, |return \(s32\) \(?f32", src):
        out[name, -1] = "f32"
    elif (q := re.findall(r"^ +return (\w+);", src, re.M)) and all(re.search(rf"\bf32 {v}[;,)]", src) for v in q):
        out[name, -1] = "f32"
    for p in m[2].split(","):
        if (q := re.match(r"\s*(f32|f64) arg(\d+)$", p)) and int(q[2]) < 4:
            out[name, int(q[2])] = q[1]
    for q in re.finditer(r"^(\w[\w ]*?[ *]+)(\w+)\(([^()]*)\);\s*/\* extern \*/", src, re.M):
        if q[1].strip() in ("f32", "f64"):
            out[q[2], -1] = q[1].strip()
        for i, t in regs([x.strip() for x in q[3].split(",")]):
            if t in ("f32", "f64") and i < 4:
                out[q[2], i] = t
    body = src[m.end():]
    for q in re.finditer(r"M2C_BITWISE\(f32, (func_\w+)\(", body):
        out[q[1], -1] = "f32"
    floats = set(re.findall(r"\bf32 (\w+)[;,)]", src))
    for q in re.finditer(r"\b(func_\w+)\(", body):
        e = balanced(body, q.end() - 1)
        for i, a in enumerate(split(body[q.end():e - 1]) if e > 0 else []):
            if i < 4 and (a.startswith("M2C_BITWISE(s32, ") and a.endswith(")") or a in floats or re.fullmatch(r"-?\d+\.\d+f|M2C_FIELD\([^()]*, f32 \*, \w+\)", a)):
                out.setdefault((q[1], i), "f32")
    return out, ints


def direct(asm):
    """What the instructions say themselves: `bl f; bl _d2f` = f returns a f64, `bl _f2d; bl f` = f takes one"""
    out = {}
    takes = {"_d2f": "f64", "_dfix": "f64", "_f2d": "f32", "_ffix": "f32"}
    gives = {"_f2d": "f64", "_dflt": "f64", "_dfltu": "f64", "_fflt": "f32", "_ffltu": "f32", "_d2f": "f32"}
    last = None
    for l in asm.split("\n"):
        l = l.split(";")[0].strip()
        if m := re.match(r"bl (\w+)$", l):
            f = m[1]
            if last and last.startswith("func_") and f in takes:
                out[last, -1] = takes[f]
            elif last in gives and f.startswith("func_"):
                out[f, 0] = gives[last]
            last = f
        elif re.match(r"(b|\.L|pop|bx|blx)", l) or re.match(r"(?!str|cmp|tst)\w+ (?:r[01],|\{r[01]\b)", l):
            last = None
    return out


def one(job):
    name, asm, ctx, more = job
    with tempfile.TemporaryDirectory() as t:
        p, c = Path(t) / "f.s", Path(t) / "c.c"
        p.write_text(asm + "\n")
        c.write_text("typedef float f32; typedef double f64; typedef int s32;\n" + "\n".join(ctx) + "\n")
        try:
            r = am.m2c_run([sys.executable, str(am.M2C), "-t", "arm-mwcc-c", "--valid-syntax", "--no-cache", "--context", str(c), str(p)])
        except Exception:  # noqa: BLE001 - one odd function must not end the run
            return name, {}
    return name, read(r.stdout, name)[0] if not r.returncode else {}


def infer(asm, jobs, rounds):
    global KNOWN
    KNOWN = {}
    arity = json.loads((PATH.parent / "abi.json").read_text(encoding="utf-8"))["arity"] if (PATH.parent / "abi.json").exists() else {}
    callees = {n: list(dict.fromkeys(re.findall(r"^\s+(?:bl|b\w*)\s+(func_\w+)\s*$", a, re.M))) for n, a in asm.items()}
    votes = collections.defaultdict(dict)  # (function, register) -> {reader: type}
    todo, seen = {n for n, a in asm.items() if HELPER.search(a)}, {}
    for n in todo:
        for key, t in direct(asm[n]).items():
            votes[key].update({(n, k): t for k in range(3)})  # surer than what m2c makes of it
    t0 = time.time()
    with Pool(jobs) as p:
        for r in range(rounds):
            work = []
            for n in sorted(todo):
                ctx = []
                for c in callees[n] + [n]:
                    k = KNOWN.get(c)
                    if k and (k[1] or c != n):
                        ctx.append(f"{k[0] or 's32'} {c}({', '.join(x.replace('M2C_UNK', 's32') for x in params(c, arity.get(c, 0))) or 'void'});")
                if seen.get(n) != ctx:
                    seen[n] = ctx
                    work.append((n, asm[n], ctx, None))
            for n, got in p.imap_unordered(one, work, chunksize=8):
                for key, t in got.items():
                    votes[key][n] = t
            new = collections.defaultdict(lambda: ["", {}])
            for (f, i), v in votes.items():
                t = collections.Counter(v.values()).most_common(1)[0][0]
                if i < 0:
                    new[f][0] = t
                else:
                    new[f][1][i] = t
            for f, (_r, q) in new.items():  # the second half of a f64
                for i in [i for i, t in q.items() if t == "f64"]:
                    q.pop(i + 1, None)
            changed = {f for f in new.keys() | KNOWN.keys() if new.get(f) != KNOWN.get(f)}
            KNOWN = dict(new)
            print(f"round {r + 1}: {len(work)} functions read, {len(KNOWN)} with floats, {len(changed)} changed, {time.time() - t0:.0f}s", flush=True)
            todo = {n for n in asm if n in changed or any(c in changed for c in callees[n])}
            if not changed:
                break
    PATH.write_text(json.dumps(KNOWN), encoding="utf-8")


# --- drafts

def unbitwise(src):
    """M2C_BITWISE(t, x): the field, the variable, the result has the other type"""
    for _ in range(60):
        if not (m := re.search(r"M2C_BITWISE\((\w+), ", src)):
            break
        e = balanced(src, m.start() + 11)
        if e < 0:
            break
        x, t = src[m.end():e - 1], m[1]
        if (q := re.match(r"M2C_BITWISE\(\w+, ", x)) and balanced(x, 11) == len(x):  # twice: nothing
            src = src[:m.start()] + x[q.end():-1] + src[e:]
            continue
        line = src[src.rfind("\n", 0, m.start()) + 1:m.start()]
        new = None
        if q := re.fullmatch(r"M2C_FIELD\((.*), \w+ \*, (\w+)\)", x):
            new = f"M2C_FIELD({q[1]}, {t} *, {q[2]})"
        elif re.fullmatch(r"-?0x[0-9A-F]+|-?\d+", x):
            new = literal(int(x, 0)) if t == "f32" else x
        elif t == "f32" and re.fullmatch(r"\w+", x):  # an integer variable used as a float: it is a float
            src = as_float(src[:m.start()] + x + src[e:], x)
            continue
        elif t == "s32" and src[e] == ";" and (q := re.fullmatch(r" +(?:return |(\w+) = |M2C_FIELD\(.*, [su]32 \*, \w+\) = (?:\([su]32\) )?)", line)):
            src = src[:m.start()] + x + src[e:]
            i = m.start() - len(line)
            if q[1]:
                src = as_float(src, q[1])
            elif "return" in line:
                src = re.sub(r"^[su]32 (?=\w+\([^;\n]*\) \{$)", "f32 ", src, count=1, flags=re.M)
            else:
                src = src[:i] + re.sub(r"[su]32 \*(, \w+\) = )(?:\([su]32\) )?$", r"f32 *\1", line) + src[m.start():]
            continue
        if new is None and re.search(r"\((?:f32|f64)\) $", line):  # `(f64) M2C_BITWISE(s32, f())`: the bits are never converted
            new = x
        if new is None:
            new = f"(*({t} *) &{x})" if re.fullmatch(r"\w+", x) else x if t == "f32" else f"(s32) ({x})"
        src = src[:m.start()] + new + src[e:]
    return src


def compound(src):
    """`x + 0.5f` calls _fadd(0.5f, x), only `x += 0.5f` calls _fadd(x, 0.5f); m2c writes what the registers hold."""
    place = r"M2C_FIELD\([^\n;=]*?, f32 \*, \w+\)|\w+"
    # `t = x + c; x = t; ... t` = `x += c; ... x`
    for m in list(re.finditer(rf"^( *)(\w+) = ({place}) ([-+*/]) ([^\n;]+);\n *(\3) = (?:\(f32\) )?\2;\n", src, re.M))[::-1]:
        if not re.search(rf"^    f32 {m[2]};", src, re.M):
            continue
        rest = src[m.end():]
        stop = re.search(rf"^ *{m[2]} = ", rest, re.M)
        k = stop.start() if stop else len(rest)
        rest = re.sub(rf"\b{m[2]}\b", lambda _: m[3], rest[:k]) + rest[k:]
        src = f"{src[:m.start()]}{m[1]}{m[3]} {m[4]}= {m[5]};\n{rest}"
    out = []
    for l in src.split("\n"):
        if m := re.match(rf"^( +)({place}) = (.*);$", l):
            e = m[3]
            while (c := re.match(r"(?:\(f32\) ?)?\(", e)) and balanced(e, c.end() - 1) == len(e):
                e = e[c.end():-1]
            r = re.match(re.escape(m[2]) + r" ([-+*/]) (.*)$", e)
            if r and ("f32 *" in m[2] or re.search(rf"^    f32 {m[2]};", src, re.M)):
                l = f"{m[1]}{m[2]} {r[1]}= {r[2]};"
        out.append(l)
    return "\n".join(out)


def literal(v):
    import struct
    f = struct.unpack("<f", struct.pack("<I", v & 0xFFFFFFFF))[0]
    for d in range(1, 10):
        s = f"{f:.{d}g}"
        if struct.pack("<f", float(s)) == struct.pack("<f", f):
            break
    return (s if "." in s or "e" in s else s + ".0") + "f"


def as_float(src, x):
    src = re.sub(rf"^    (?:[su]32|M2C_UNK) {x};", f"    f32 {x};", src, count=1, flags=re.M)
    src = re.sub(rf"^( *{x} = )(-?0x[0-9A-F]+|-?\d+);", lambda m: f"{m[1]}{literal(int(m[2], 0))};", src, flags=re.M)
    src = re.sub(rf"^( *{x} = )(?:\([su]32\) )?M2C_FIELD\((.*), [su]32 \*, (\w+)\);", r"\1M2C_FIELD(\2, f32 *, \3);", src, flags=re.M)
    return re.sub(rf"^( *)M2C_FIELD\((.*), [su]32 \*, (\w+)\) = (?:\([su]32\) )?{x};", rf"\1M2C_FIELD(\2, f32 *, \3) = {x};", src, flags=re.M)


def pointer(src, a, names):
    a = a.strip()
    return a.startswith("&") or bool(re.match(r"\((?:\w+ )+\**\*\)", a)) or a == "NULL" or (re.match(r"\(?(\w+)", a) or [0, ""])[1] in names and not re.match(r"\w+\[", a) and "->" not in a


def fix(src):
    # a f64 argument, in two registers
    src = re.sub(r", (?:/\* f64\+0x4 \*/ )?\(?second half of f64\)?", "", src).replace("/* f64+0x0 */ ", "")
    src = compound(unbitwise(src))
    num = r"-?\d+\.\d+(?:e-?\d+)?f"
    src = re.sub(rf"(M2C_FIELD\([^()]*, )(?:[su]32|M2C_UNK) \*(, \w+\) (?:[-+*/<>]|[<>=!]=) {num})", r"\1f32 *\2", src)
    src = re.sub(rf"({num} (?:[-+*/<>]|[<>=!]=) M2C_FIELD\([^()]*, )(?:[su]32|M2C_UNK) \*(, \w+\))", r"\1f32 *\2", src)
    for f, h, t in (("sqrtf", "_fsqrt", "f32"), ("sqrt", "_dsqrt", "f64")):  # m2c's names for the helpers
        if re.search(rf"\b{f}\(", src):
            src = re.sub(rf"\b{f}\(", f"{h}(", re.sub(rf"^\w[^\n]*\b{f}\([^;{{\n]*\);[^\n]*\n", "", src, flags=re.M))
            src = src.replace("\n\n", f"\n\n{t} {h}({t});\n", 1)
    if (q := re.findall(r"^ +return ([^;\n]*);", src, re.M)) and all(re.search(rf"\bf32 {re.escape(v)}[;,)]", src) or re.fullmatch(r"-?\d+\.\d+f", v) for v in q):
        src = re.sub(r"^[su]32 (?=\w+\([^;\n]*\) \{$)", "f32 ", src, count=1, flags=re.M)
    b = src.find(") {\n")
    if b < 0:
        return src
    names = set(re.findall(r"\*\s?(\w+)[;,)]", src)) | set(re.findall(r"^    [\w ]+? \**(\w+)\[[^\n]*\];", src, re.M))
    for d in list(re.finditer(r"^(?:extern )?([\w ]+?[ *]+)(func_\w+)\([^;{\n]*\);[^\n]*\n", src, re.M))[::-1]:
        f = d[2]
        k = known().get(f)
        if not k or d.start() > src.find(") {\n"):
            continue
        cs, body = [], src.find(") {\n")
        for m in re.finditer(rf"\b{f}\(", src[body:]):
            i = body + m.end()
            if (e := balanced(src, i - 1)) > 0:
                cs.append((i, e - 1, split(src[i:e - 1])))
        ret = k[0] or ("void " if d[1].strip() == "void" else "s32")
        if not k[1]:
            if k[0]:
                src = f"{src[:d.start()]}{ret} {f}();\n{src[d.end():]}"
            continue
        counts = {len(c[2]) for c in cs}
        if len(counts) != 1:
            continue
        n, types, r = counts.pop(), [], 0
        for i in range(n):
            t = k[1].get(r) or ("void *" if cs and all(pointer(src, c[2][i], names) for c in cs) else "s32")
            types.append(t)
            r += 2 if t == "f64" else 1
        for i, e, a in cs[::-1]:
            new = []
            for t, x in zip(types, a):
                if t == "s32" and pointer(src, x, names):
                    x = f"(s32) ({x})" if not re.fullmatch(r"&?\w+", x) else f"(s32) {x}"
                elif t == "f32" and re.fullmatch(r"-?0x[0-9A-F]+|-?\d+", x):
                    x = literal(int(x, 0))
                elif t == "void *":
                    x = re.sub(r"^\(s32\) ", "", x)
                new.append(x)
            src = src[:i] + ", ".join(new) + src[e:]
        src = f"{src[:d.start()]}{ret.strip()} {f}({', '.join(types) or 'void'});\n{src[d.end():]}"
    return src


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-j", type=int, default=10)
    ap.add_argument("--rounds", type=int, default=4)
    ap.add_argument("--asm", type=Path, default=am.ASM_DIR, help="folder of .s files (all the code is better than the open functions)")
    a = ap.parse_args()
    asm = {}
    for p in sorted(a.asm.rglob("*.s")):
        for m in re.finditer(r"^(\S+): .*?^\s+(?:arm|thumb)_func_end \1$", p.read_text(encoding="utf-8"), re.S | re.M):
            asm.setdefault(m[1], m[0])
    print(len(asm), "functions")
    infer(asm, a.j, a.rounds)
    c = collections.Counter(t for r, q in KNOWN.values() for t in (*q.values(), *([f"-> {r}"] if r else [])))
    print(dict(c))


if __name__ == "__main__":
    main()
