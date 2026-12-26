"""Missing call arguments: compare the number of arguments of every call of a draft with the callee's real definition in src/.

    python ../../../../studio/gametools/prototypes/argcount.py FILE.c [FILE.c ...]

m2c drops an argument that already sits in its register (no `mov` in the asm). The draft then compiles to a pure register swap
that no permutation fixes. Origin: HoM ObjInitializeByFirstPara / ObjOneParaSet, 2026-12-25 (func_02002474(0, 0) was
func_02002474(0, 0, t)). A definition can be a variadic or have an unused parameter: read the target registers before the call."""
import re, sys
from pathlib import Path

KEY = {'if', 'while', 'for', 'switch', 'return', 'sizeof'}


def args(s: str, i: int) -> tuple[list[str], int]:
    """arguments of the parenthesis opened at s[i], and the index after it"""
    d, cur, out = 0, '', []
    for j in range(i, len(s)):
        c = s[j]
        if c in '([{':
            d += 1
            if d == 1:
                continue
        elif c in ')]}':
            d -= 1
            if d == 0:
                return ([*out, cur.strip()] if cur.strip() else out), j + 1
        if c == ',' and d == 1:
            out.append(cur.strip()); cur = ''
        else:
            cur += c
    return out, len(s)


def strip(s: str) -> str:
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', lambda m: '""' if m[0][0] == '"' else ' ', s, flags=re.S)


def definition(name: str, cache: dict = {}) -> list[str] | None:
    if name not in cache:
        cache[name] = None
        for p in (Path('src/auto') / (name + e) for e in ('.c', '.cpp')):
            if p.is_file():
                s = strip(p.read_text(encoding='utf-8', errors='replace'))
                for m in re.finditer(r'\b' + re.escape(name) + r'\s*\(', s):
                    a, e = args(s, m.end() - 1)
                    if s[e:].lstrip().startswith('{'):
                        cache[name] = [x for x in a if x != 'void']
    return cache[name]


for f in sys.argv[1:]:
    s, seen = strip(Path(f).read_text(encoding='utf-8', errors='replace')), set()
    for m in re.finditer(r'\b([A-Za-z_]\w*)\s*\(', s):
        n = m[1]
        if n in KEY:
            continue
        a, e = args(s, m.end() - 1)
        before = s[:m.start()].rstrip()
        if s[e:].lstrip().startswith('{') or re.search(r'(?:^|[;}])\s*(?:extern\s+)?[\w\s*]*[\w*]$', before[before.rfind('\n') + 1:]) and re.search(r'\b(?:void|extern|int|[su]\d+)\b[\s*]*$', before):
            continue  # definition or declaration
        d = definition(n)
        if d is not None and len(d) != len(a) and (n, len(a)) not in seen:
            seen.add((n, len(a)))
            print(f'{Path(f).stem}: {n}({", ".join(a)}) has {len(a)}, the definition {len(d)}: ({", ".join(d)})')
