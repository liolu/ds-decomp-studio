"""ghoststore.py NAME FILE [K...] : looks for a store that the compiler deleted (`x = 0; x = value;`).

mwcc drops a store that is overwritten at once, but the constant it needed keeps its early register number and the next
stores of the same constant share it. Symptom: the right instructions in the right order, a constant in another
register. The tool adds `LVALUE = K;` (0 by default, or the given constants) before each simple store and scores.
A hit explains the original; whether the dead store may stay in the source is a decision for a person, not for the tool.
Found Heroes of Mana 2026-12-26: ObjAnimePatWorkSetForAob2Data 8 -> 0.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from batchscore import profile_of, score  # noqa: E402

STORE = re.compile(r"^([ \t]+)([A-Za-z_][\w.\[\]>\- ()+*]*?(?:->|\.|\[)[\w.\[\]>\- ()+*]*?) = ([^=;][^;]*);\n", re.M)


def main(argv):
    name, path, ks = argv[0], argv[1], argv[2:] or ["0"]
    src = Path(path).read_text(encoding="utf-8")
    var = [("draft", src)]
    st = list(STORE.finditer(src))
    for m in st:
        line = src.count("\n", 0, m.start()) + 1
        for k in ks:
            ghost = f"{m[1]}{m[2]} = {k};\n"
            var.append((f"line {line}: {m[2]} = {k}; first", src[: m.start()] + ghost + src[m.start():]))
            # the store of K that follows may have been moved up in the draft to get its register: put it back last
            run = [x for x in st if x[1] == m[1]]
            for z in run:
                if z.start() < m.start() and z[3].strip() == k and src[z.end(): m.start()].count("\n") <= 3:
                    nxt = [x for x in run if x.start() >= m.start()]
                    end = m.end()
                    for x in nxt:
                        if x.start() == end:
                            end = x.end()
                    t = src[: z.start()] + src[z.end(): m.start()] + ghost + src[m.start(): end] + z[0] + src[end:]
                    var.append((f"line {line}: {m[2]} = {k}; first, line {src.count(chr(10), 0, z.start()) + 1} last", t))
    res = sorted(score(name, [s for _, s in var], profile_of(src), path.endswith("pp")))
    base = next(d for d, _, i in res if i == 0)
    print(f"draft {base}, {len(var) - 1} variants")
    for d, size, i in res[:6]:
        print(f"{d:5} {size:5} {var[i][0]}")


if __name__ == "__main__":
    main(sys.argv[1:]) if len(sys.argv) > 2 else sys.exit(__doc__)
