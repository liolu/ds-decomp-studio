"""batchscore.py : score many sources of one function in ONE mwccarm call (about 40 variants/s, 20x the judge).

Library:  score(NAME, [sources], PROFILE, cpp=False) -> [(distance, size, index)], distance = words that differ
          (branches, bl targets and literal pools masked; 0 = give it to workbench.judge, which decides).
CLI:      batchscore.py NAME FILE...        one line per file, sorted (profile = `compiler:` comment of the first file)
Run from the game folder. Found Heroes of Mana (2026-12-25, agent a13); used by globsize.py and guardforms.py.
"""
import difflib
import re
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import workbench as w  # noqa: E402


def norm(b: bytes) -> list:
    ws = struct.unpack("<%dI" % (len(b) // 4), b[: len(b) // 4 * 4])
    pool = set()
    for i, x in enumerate(ws):
        if (x & 0x0F7F0000) == 0x051F0000:
            pool.add(i + 2 + ((x & 0xFFF) // 4 if x & 0x800000 else -((x & 0xFFF) // 4)))
    out = []
    for i, x in enumerate(ws):
        if i in pool:
            x = "P"
        elif (x & 0xFE000000) == 0xFA000000:
            x = 0xEB000000
        elif (x & 0x0E000000) == 0x0A000000:
            x &= 0xFF000000
        elif (x & 0x0F7F0000) == 0x051F0000:
            x &= 0xFFFFF000
        out.append(x)
    return out


def dist(a: list, b: list) -> int:
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b))
    m = sum(k.size for k in difflib.SequenceMatcher(None, a, b, False).get_matching_blocks())
    return max(len(a), len(b)) - m + 1


def score(name: str, srcs: list[str], profile: str = "2.0/sp1p5", cpp: bool = False, batch: int = 50) -> list[tuple]:
    w.select_module(name)
    f = w.function(name)
    target = norm(w.pc.target_bytes(f["addr"], f["size"]))
    ver, _, extra = profile.partition(" ")
    mw = w.am.MWCC_ROOT / ver / "mwccarm.exe"
    flags = w.pc.BASE_FLAGS.replace("-lang=c", "-lang=c++") + " -Cpp_exceptions off" if cpp else w.pc.BASE_FLAGS
    e = "cpp" if cpp else "c"
    res = []
    for s in range(0, len(srcs), batch):
        chunk = srcs[s : s + batch]
        pend = list(range(len(chunk)))
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "o").mkdir()
            for i, x in enumerate(chunk):
                (t / f"v{i}.{e}").write_text(x, encoding="utf-8", newline="\n")
            while pend:  # mwcc stops at the first file with an error: go on after it
                w.am.run_limited(f'"{mw}" -O4,p {flags} {extra} -nofail -i "{w.ROOT / "include"}" -c '
                                 + " ".join(f"v{i}.{e}" for i in pend) + " -o o", cwd=t, shell=True, timeout=120)
                miss = [i for i in pend if not (t / "o" / f"v{i}.o").exists()]
                if not miss:
                    break
                pend = pend[1:] if miss == pend else [i for i in miss if i > miss[0]]
            for i in range(len(chunk)):
                o = t / "o" / f"v{i}.o"
                c = w.pc.compiled_function(o, name) if o.exists() else None
                res.append((9999, 0, s + i) if c is None else (dist(target, norm(c)), len(c), s + i))
    return res


def profile_of(src: str) -> str:
    m = re.search(r"compiler: (.*?) \*/", src)
    return m[1] if m else "2.0/sp1p5"


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    S = [Path(p).read_text(encoding="utf-8") for p in sys.argv[2:]]
    for d, size, i in sorted(score(sys.argv[1], S, profile_of(S[0]), sys.argv[2].endswith("pp"))):
        print(d, size, sys.argv[2 + i])
