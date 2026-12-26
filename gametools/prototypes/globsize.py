"""globsize.py NAME FILE [--write OUT] : gives every extern object of a draft its REAL size, and scores the result.

mwcc decides which accesses may alias, and how a table is addressed, from the size of the object: `extern T x[];`,
`[1]`, or a struct cut after the last field used give another schedule and other registers. The real size is the
distance to the next symbol of symbols.txt. The tool lists the objects whose declared size differs, then scores: every
fix alone, all together, each with `s32` index parameters as `int` too. Array: the count is written; struct: a tail
`u8 unk_XX[N]` is added to its typedef.
Found Heroes of Mana 2026-12-26: QuadArrow 53 -> 0 (array size + int), func_ov112_020e7d20 31 -> 0, and two matched
ov119 functions that no longer need an odd profile.
"""
import itertools
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from batchscore import profile_of, score, w  # noqa: E402

EXT = re.compile(r"^([ \t]*extern\s+(?:const\s+)?)([\w ]+?)(\s*\**\s*)\b(\w+)((?:\[[^\]]*\])*);", re.M)


def real_size(sym: str):
    """bytes from sym to the next symbol of its module"""
    for f in Path("config").rglob("symbols.txt"):
        t = f.read_text(encoding="utf-8")
        m = re.search(r"^%s kind:\S+ addr:0x(\w+)" % re.escape(sym), t, re.M)
        if m:
            a = int(m[1], 16)
            nxt = [x for x in (int(y, 16) for y in re.findall(r"addr:0x(\w+)", t)) if x > a]
            return min(nxt) - a if nxt else None
    return None


def sizeofs(src: str, exprs: list[str], profile: str, cpp: bool) -> list:
    """sizeof of each expression, read from the object: one char array per expression"""
    ver = profile.partition(" ")[0]
    out = []
    for e in exprs:
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            f = t / ("z.cpp" if cpp else "z.c")
            f.write_text(src + f"\nchar zz_probe[sizeof({e})];\n", encoding="utf-8")
            w.am.run_limited(f'"{w.am.MWCC_ROOT / ver / "mwccarm.exe"}" -O4,p {w.pc.BASE_FLAGS.replace("-lang=c", "-lang=c++") if cpp else w.pc.BASE_FLAGS} '
                             f'-i "{w.ROOT / "include"}" -c {f.name} -o z.o', cwd=t, shell=True, timeout=60)
            out.append(sym_size(t / "z.o", "zz_probe"))
    return out


def sym_size(obj: Path, name: str):
    if not obj.exists():
        return None
    import struct
    b = obj.read_bytes()
    shoff, = struct.unpack_from("<I", b, 32)
    n, = struct.unpack_from("<H", b, 48)
    sec = [struct.unpack_from("<10I", b, shoff + 40 * i) for i in range(n)]
    for s in sec:
        if s[1] == 2:
            st = sec[s[6]][4]
            for o in range(s[4], s[4] + s[5], 16):
                nm, _, size = struct.unpack_from("<3I", b, o)
                if b[st + nm : b.index(b"\0", st + nm)].decode() == name:
                    return size
    return None


def fixes(src: str, profile: str, cpp: bool) -> list[tuple]:
    """[(label, function source -> source)]"""
    out = []
    for m in EXT.finditer(src):
        pre, typ, star, sym, dims = m.groups()
        real = real_size(sym)
        if not real:
            continue
        typ, star = typ.strip(), star.strip()
        elem = typ + star + re.sub(r"^\[[^\]]*\]", "", dims)
        if dims:
            base = f"(*{sym})"
            es, = sizeofs(src, [base], profile, cpp)
            cur = re.match(r"\[([^\]]*)\]", dims)[1].strip()
            if not es or real < es:
                print(f"  {sym}: element {es}, real {real}: type too large")
                continue
            cnt = real // es
            if cur == str(cnt):
                continue
            new = m[0].replace(sym + dims, sym + f"[{cnt}]" + re.sub(r"^\[[^\]]*\]", "", dims))
            print(f"  {sym}: {elem}[{cur}] -> [{cnt}] ({real} bytes)")
            out.append((sym, lambda s, a=m[0], b=new: s.replace(a, b, 1)))
        elif not star:
            es, = sizeofs(src, [sym], profile, cpp)
            if not es or es == real:
                continue
            print(f"  {sym}: {typ} is {es} bytes, real {real}")
            if real > es and re.search(r"\}\s*%s\s*;" % re.escape(typ), src):
                out.append((sym, lambda s, t=typ, e=es, r=real: re.sub(
                    r"\}\s*%s\s*;" % re.escape(t), "    u8 unk_%x[0x%x];\n} %s;" % (e, r - e, t), s, count=1)))
    return out


def with_int(src: str, name: str) -> str:
    """s32 parameters and locals of the function (and of its static inline helpers) as int"""
    return re.sub(r"(?m)^(?!extern|typedef).*", lambda m: m[0], re.sub(
        r"((?:^|\n)[^\n;{}]*\b%s\s*\()([^)]*)(\)\s*\{)" % re.escape(name),
        lambda m: m[1] + re.sub(r"\bs32\b(?!\s*\*)", "int", m[2]) + m[3], src))


def main(argv):
    name, path = argv[0], argv[1]
    src = Path(path).read_text(encoding="utf-8")
    pf, cpp = profile_of(src), path.endswith("pp")
    fx = fixes(src, pf, cpp)
    var = [("draft", src), ("int parameters", with_int(src, name))]
    subsets = [c for k in range(1, len(fx) + 1) for c in itertools.combinations(fx, k)] if len(fx) <= 5 else \
        [(f,) for f in fx] + [tuple(fx)]
    for c in subsets:
        s = src
        for _, f in c:
            s = f(s)
        lab = "+".join(n for n, _ in c)
        var += [(lab, s), (lab + " + int parameters", with_int(s, name))]
    res = sorted(score(name, [s for _, s in var], pf, cpp))
    base = next(d for d, _, i in res if i == 0)
    print(f"draft {base}")
    for d, size, i in res[:8]:
        print(f"{d:5} {size:5} {var[i][0]}")
    if "--write" in argv and res[0][0] < base:
        Path(argv[argv.index("--write") + 1]).write_text(var[res[0][2]][1], encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(sys.argv[1:]) if len(sys.argv) > 2 else sys.exit(__doc__)
