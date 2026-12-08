"""slide.py NAME FILE.c|.cpp [--n 80] [--budget 80] | --dir DIR... : move each simple top-level assignment of a local to every other
top-level statement boundary where it still means the same thing, and judge each position on the file's profile.

  cl7 = 4;                      the assignment `LOCAL = constant | other local | parameter;` (no call, no memory read)
  func_ov119_020f1528(...);     may slide across calls and statements that neither read nor write LOCAL nor write
  GX_SetBankForSubBG(cl7);      what it reads, up to its first use (and back up to the end of the declarations)

Why: under `-flag no-opt_propagation` (and with constants kept in locals) where the assignment sits relative to the
nearest call decides where the scheduler puts its `mov rX,#K`; mwcc cuts scheduling blocks at calls.
Origin: HoM r58 list14 func_ov119_020f1680 (2026-12-08): `cl7 = 4;` moved before the call = 3 -> 0 diffs; the agent
found it by sliding the line by hand. Best kept when it beats the file (old -> .preslide). Technique id: const-local-early.
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

DECL = re.compile(r'^\s*(?:const\s+|unsigned\s+|signed\s+|struct\s+|volatile\s+|register\s+)*[A-Za-z_]\w*[\s\*]+'
                  r'(\w+)(\[\w*\])?\s*(=[^;]*)?;\s*$')
ASSIGN = re.compile(r'^(\s*)([A-Za-z_]\w*)\s*=\s*([^;=()\[\]*&|^<>?:]+?)\s*;\s*$')
IDENT = re.compile(r'\b[A-Za-z_]\w*\b')
KEYWORDS = {'if', 'else', 'for', 'while', 'do', 'switch', 'case', 'return', 'break', 'continue', 'goto', 'sizeof'}


def _writes(line: str) -> set:
    """identifiers a line may write: `x =`, `x +=`, `x++`, `++x`, and anything whose address is taken"""
    w = set(re.findall(r'\b([A-Za-z_]\w*)\s*(?:[-+*/%&|^]|<<|>>)?=(?!=)', line))
    w |= set(re.findall(r'\b([A-Za-z_]\w*)\s*(?:\+\+|--)', line))
    w |= set(re.findall(r'(?:\+\+|--)\s*([A-Za-z_]\w*)', line))
    w |= set(re.findall(r'&\s*([A-Za-z_]\w*)', line))
    return w


def _ends_stmt(lines, p, skip):
    """the line before insertion point p (line `skip` is the one being moved) closes a statement: otherwise the moved
    line becomes the body of a brace-less `if (...)` / `for (...)` / `else` or splits a multi-line statement
    (HoM r59 list6 func_ov123_0208cbd8: `k0 = 0;` slid under an `if`, read uninitialised on the other path)"""
    j = p - 1
    while j >= 0 and (j == skip or not lines[j].strip()):
        j -= 1
    if j < 0:
        return True
    t = re.sub(r'//.*$|/\*.*?\*/', '', lines[j]).rstrip()
    return not t or t.endswith((';', '{', '}')) or t.lstrip().startswith('#')


def variants(src: str, name: str, n: int = 80) -> list:
    sp = hunt.body_span(src, name)
    if not sp:
        return []
    _hs, bs, be, _ = sp
    lines = src[bs:be - 1].split('\n')
    base = next((re.match(r'[ \t]*', l).group(0) for l in lines if l.strip()), None)
    if base is None:
        return []
    locals_ = {m.group(1) for l in lines if (m := DECL.match(l))}
    top = [i for i, l in enumerate(lines) if l.strip() and re.match(r'[ \t]*', l).group(0) == base]
    first_stmt = next((i for i in top if not DECL.match(lines[i])), None)
    if first_stmt is None:
        return []
    out = []
    for i in top:
        m = ASSIGN.match(lines[i])
        if not m or m.group(2) not in locals_ or DECL.match(lines[i]):
            continue
        var, rhs = m.group(2), m.group(3)
        reads = {x for x in IDENT.findall(rhs) if x not in KEYWORDS}
        # how far it can go: a line that uses or writes var, or writes what it reads, stops it (nested lines too)
        def blocks(j):
            return var in IDENT.findall(lines[j]) or bool(_writes(lines[j]) & reads)
        up = i
        while up - 1 >= first_stmt and not blocks(up - 1):
            up -= 1
        down = i + 1  # insertion before original line `down` at the latest: the first line that stops it
        while down < len(lines) and not blocks(down):
            down += 1
        rest = lines[:i] + lines[i + 1:]
        # insertion points p = "before original line p", top-level statements only, nearest first
        ps = [p for p in range(up, min(down, len(lines) - 1) + 1)
              if p not in (i, i + 1) and lines[p].strip() and re.match(r'[ \t]*', lines[p]).group(0) == base
              and not DECL.match(lines[p]) and _ends_stmt(lines, p, i)]
        for p in sorted(ps, key=lambda p: abs(p - i)):
            q = p if p < i else p - 1  # the same line's index in `rest`
            out.append(src[:bs] + '\n'.join(rest[:q] + [lines[i]] + rest[q:]) + src[be - 1:])
            if len(out) >= n:
                return out
    return out


def score(r):
    if r.get('match'):
        return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def one(name, f, n=80, budget=80.0):
    t0 = time.time()
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    vs = list(dict.fromkeys(variants(src, name, n)))
    if not vs:
        return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    best = (a, None, prof)
    for v in vs:
        if time.time() - t0 > budget:
            break
        s = score(hunt._judge((name, v, prof)))
        if s < best[0]:
            best = (s, v, prof)
        if s == 0:
            break
    if best[0]:
        # the position can pay off only with another profile (origin: header said -flag no-opt_propagation, the
        # match was -flag no-opt_dead_assignments): every profile of the game, header first
        for v in vs:
            if time.time() - t0 > budget:  # all profiles x all positions can pass 2 minutes (r59 ov121_020eb3e0)
                break
            r = hunt._judge((name, (f'/* compiler: {prof} */\n' if prof else '') + v, None))
            s = score(r)
            if s < best[0]:
                best = (s, v, r.get('profile') or prof)
            if s == 0:
                break
    if best[1] is not None:
        Path(f).replace(f + '.preslide')
        p = best[2]
        open(f, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {p} */\n' if p else '') + best[1])
        return f'{name}: {"MATCH" if best[0] == 0 else "BETTER"} {a} -> {best[0]} ({len(vs)} positions)'
    return f'{name}: {a} kept old ({len(vs)} positions)'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        sys.exit(1)
    hunt._init()
    n = int(a[a.index('--n') + 1]) if '--n' in a else 80
    bud = float(a[a.index('--budget') + 1]) if '--budget' in a else 80.0
    if a[0] == '--dir':
        for d in [x for x in a[1:] if not x.startswith('--') and not x.replace('.', '').isdigit()]:
            for f in sorted(list(Path(d).glob('*.c')) + list(Path(d).glob('*.cpp'))):
                if '.' in f.stem:
                    continue
                print(one(f.stem, str(f), n, bud), flush=True)
    else:
        print(one(a[0], a[1], n, bud))
    import os
    sys.stdout.flush()
    os._exit(0)
