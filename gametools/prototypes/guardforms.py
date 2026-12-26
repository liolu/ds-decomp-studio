"""guardforms.py NAME FILE [--write OUT] : rewrites each early-exit guard of a draft and scores the variants.

`if (bad) { return; } A; B;` and `if (ok) { A; } else { return; } B;` have the same meaning and nearly the same code, but
in the second the block of A ends with a `b` to B. That `b` is deleted after register allocation, and mwcc then
schedules the block a second time: a load or a store changes place, or the neighbouring registers shift.
Symptom: 2 to 10 differing words around a pool load or a store near the top of a function or a loop body.
For each guard (return / continue / break / goto) the tool moves the 1, 2, ... next statements into the `if`.
Found Heroes of Mana 2026-12-26: ScanParentCallback, 6 -> 0 after 30,000 useless variants.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from batchscore import profile_of, score  # noqa: E402

GUARD = re.compile(r"^([ \t]*)if \((.*)\) \{\n[ \t]*((?:return|continue|break|goto)\b[^\n;]*;)\n\1\}\n", re.M)
MAX_MOVED = 8


def statements(text: str, ind: str) -> list[str]:
    """the statements that follow, at the same indentation, as text pieces"""
    out, cur = [], ""
    for line in text.splitlines(True):
        body = line.strip()
        if body and not line.startswith(ind) or body == "}" and not cur or re.match(r"(case\b.*|default):|\w+:$", body):
            break
        if not body and not cur:
            break
        cur += line
        top = line.startswith(ind) and not line[len(ind):len(ind) + 1].isspace()
        if top and (body.endswith(";") or body == "}" or body.startswith("} while")):
            out.append(cur)
            cur = ""
    return out


def variants(src: str) -> list[tuple[str, str]]:
    out = []
    for m in GUARD.finditer(src):
        ind, cond, leave = m.groups()
        st = statements(src[m.end():], ind)
        line = src.count("\n", 0, m.start()) + 1
        for k in range(1, min(len(st), MAX_MOVED) + 1):
            moved = "".join(st[:k])
            inner = re.sub(r"(?m)^(?=.)", "    ", moved)
            for lab, c in (("!", f"!({cond})"),):
                new = f"{ind}if ({c}) {{\n{inner}{ind}}} else {{\n{ind}    {leave}\n{ind}}}\n"
                out.append((f"line {line}: {k} statement(s) in the if", src[: m.start()] + new + src[m.end() + len(moved):]))
    return out


def main(argv):
    name, path = argv[0], argv[1]
    src = Path(path).read_text(encoding="utf-8")
    var = [("draft", src)] + variants(src)
    res = sorted(score(name, [s for _, s in var], profile_of(src), path.endswith("pp")))
    base = next(d for d, _, i in res if i == 0)
    print(f"draft {base}, {len(var) - 1} variants")
    for d, size, i in res[:6]:
        print(f"{d:5} {size:5} {var[i][0]}")
    if "--write" in argv and res[0][0] < base:
        Path(argv[argv.index("--write") + 1]).write_text(var[res[0][2]][1], encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(sys.argv[1:]) if len(sys.argv) > 2 else sys.exit(__doc__)
