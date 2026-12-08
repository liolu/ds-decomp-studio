"""ortree.py NAME FILE.c|.cpp [--line N] [--budget 80] [--ops |+^] [--skip N] : for each single-line `LHS = a | b | c ...;`
(3 to 5 operands of one associative operator, inner bracketed sub-chains kept whole or opened), judge every operand order and every bracketing, nearest
to the original first, on the file's header profile; keep the best (old file -> .preortree).

  ob->w0 = C | B | X | Y;     ->  (B | C) | (Y | X),  B | (Y | (C | X)),  ...

Why: mwcc evaluates an OR/ADD tree in the order it is written, which decides which value lands in which register
and in what order the orr instructions come out; a correct-looking store can sit 10-30 diffs away only because of
its tree shape. Origin: HoM r59 list3 (2026-12-08), the OAM family func_ov113/114/115/116/117/121: the agent
generated the 120 shapes by hand (gen113*.py). Technique id: or-tree-order.
Pair it with a local assigned right before the store (`lo = e->h.lo;`), which also moves the evaluation order.
"""
import itertools
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hunt  # noqa: E402
from slide import score  # noqa: E402

LINE = re.compile(r'^(\s*)([^=;]*?[^=!<>+\-*/%&|^])=(?!=)(.*);\s*$')


def split_top(expr: str, op: str):
    """operands of `expr` at bracket depth 0 split on the single-char operator `op` (not `||`, `&&`, `<<`...)"""
    out, depth, cur, i = [], 0, '', 0
    while i < len(expr):
        c = expr[i]
        if c in '([':
            depth += 1
        elif c in ')]':
            depth -= 1
        if depth == 0 and c == op and expr[i - 1:i] != op and expr[i + 1:i + 2] not in (op, '='):
            out.append(cur.strip())
            cur = ''
        else:
            cur += c
        i += 1
    out.append(cur.strip())
    return out if all(out) else [expr]


def flatten(expr: str, op: str):
    """operands of the whole associative chain, through redundant brackets: `(a | b) | c` -> [a, b, c]"""
    e = expr.strip()
    while e.startswith('(') and e.endswith(')') and _balanced(e[1:-1]):
        e = e[1:-1].strip()
    parts = split_top(e, op)
    if len(parts) == 1:
        return [expr.strip()]
    res = []
    for p in parts:
        q = p
        while q.startswith('(') and q.endswith(')') and _balanced(q[1:-1]):
            q = q[1:-1].strip()
        sub = split_top(q, op)
        res += flatten(q, op) if len(sub) > 1 else [p]
    return res


def _strip(e: str) -> str:
    e = e.strip()
    while e.startswith('(') and e.endswith(')') and _balanced(e[1:-1]):
        e = e[1:-1].strip()
    return e


def _node(e: str, op: str):
    """nested lists of the chain: a leaf is its text, a bracketed sub-chain a list"""
    parts = split_top(_strip(e), op)
    return e.strip() if len(parts) == 1 else [_node(p, op) for p in parts]


def _opts(node, op, top=False):
    """every operand list of node: each inner sub-chain kept whole (one operand) or opened into its operands"""
    if isinstance(node, str):
        return [[node]]
    combos = [[]]
    for ch in node:
        combos = [c + o for c in combos for o in _opts(ch, op)]
    if not top:
        combos.append([_render(node, op)])
    return combos


def _render(node, op):
    return node if isinstance(node, str) else '(' + f' {op} '.join(_render(c, op) for c in node) + ')'


def groupings(expr: str, op: str, lo=3, hi=5):
    """operand lists of the chain from partial flattening, fewest operands first (r59 ov113: B=(b8|b9), C, X, Y)"""
    node = _node(expr, op)
    if isinstance(node, str):
        return []
    out = []
    for c in _opts(node, op, top=True):
        if lo <= len(c) <= hi and c not in out:
            out.append(c)
    return sorted(out, key=len)


def _balanced(s: str) -> bool:
    d = 0
    for c in s:
        d += c in '(['
        d -= c in ')]'
        if d < 0:
            return False
    return d == 0


def trees(items: list, op: str):
    """every full bracketing of items in this order"""
    if len(items) == 1:
        yield items[0]
        return
    for k in range(1, len(items)):
        for a in trees(items[:k], op):
            for b in trees(items[k:], op):
                yield f'({a} {op} {b})'


def shapes(ops: list, op: str):
    """flat chain first, then each order with each bracketing; outer brackets dropped"""
    seen = set()
    for perm in itertools.permutations(ops):
        left = perm[0]
        for x in perm[1:]:
            left = f'({left} {op} {x})'
        seen.add(left[1:-1])  # the flat chain already is this (left-leaning) tree
        for t in itertools.chain([f' {op} '.join(perm)], trees(list(perm), op)):
            t = t[1:-1] if t.startswith('(') and t.endswith(')') and _balanced(t[1:-1]) else t
            if t not in seen:
                seen.add(t)
                yield t


def candidates(src: str, ops_chars: str, only=None):
    lines = src.split('\n')
    for i, l in enumerate(lines):
        if only is not None and i + 1 != only:
            continue
        m = LINE.match(l)
        if not m or m.group(3).count('"'):
            continue
        for op in ops_chars:
            gs = groupings(m.group(3), op)
            if gs:
                for parts in gs:
                    yield i, m.group(1), m.group(2).rstrip(), op, parts
                break


def one(name, f, only=None, budget=80.0, ops='|+^', skip=0):
    t0 = time.time()
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    if m and only is not None:
        only -= raw[:m.end()].count('\n')  # --line counts the file's lines
    cs = list(candidates(src, ops, only))
    if not cs:
        return f'{name}: no chain of 3-6 operands'
    a = score(hunt._judge((name, src, prof)))
    best, tried, idx, stopped = (a, None), 0, 0, False
    lines = src.split('\n')
    for i, ind, lhs, op, parts in cs:
        for t in shapes(parts, op):
            idx += 1
            if idx <= skip:  # --skip: resume a run that hit its budget (HoM r59 list18: 186 of ~600 shapes)
                continue
            if time.time() - t0 > budget:
                stopped = True
                break
            v = '\n'.join(lines[:i] + [f'{ind}{lhs} = {t};'] + lines[i + 1:])
            tried += 1
            s = score(hunt._judge((name, v, prof)))
            if s < best[0]:
                best = (s, v)
                if s == 0:
                    break
        if best[0] == 0 or stopped:
            break
        if best[1] is not None:  # later chains start from the best so far
            lines = best[1].split('\n')
    if best[1] is not None:
        Path(f).replace(f + '.preortree')
        open(f, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + best[1])
        more = f'; budget hit: rerun with --skip {idx - 1}' if stopped else ''
        return f'{name}: {"MATCH" if best[0] == 0 else "BETTER"} {a} -> {best[0]} ({tried} shapes, {len(cs)} chains{more})'
    more = f'; budget hit: rerun with --skip {idx - 1}' if stopped else ''
    return f'{name}: {a} kept old ({tried} shapes, {len(cs)} chains{more})'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        sys.exit(1)
    hunt._init()
    ln = int(a[a.index('--line') + 1]) if '--line' in a else None
    bud = float(a[a.index('--budget') + 1]) if '--budget' in a else 80.0
    ops = a[a.index('--ops') + 1] if '--ops' in a else '|+^'
    sk = int(a[a.index('--skip') + 1]) if '--skip' in a else 0
    print(one(a[0], a[1], ln, bud, ops, sk), flush=True)
    import os
    sys.stdout.flush()
    os._exit(0)
