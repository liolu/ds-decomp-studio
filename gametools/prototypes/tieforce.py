"""tieforce.py NAME FILE.c [-p PROFILE] [-j 8] [--budget 2500] [--beam 10] [--stall 6] [--out OUT.c] :
beam search for near-matches stuck on scheduling / register-allocation ties (2-10 diffs that no single rewrite moves).

Why: hunt.py's battery is a greedy climb that stops as soon as no single mutation LOWERS the diff count. Tie puzzles
sit on plateaus: every neighbour has the same diff count, the right source is 2-4 rewrites away (statement order +
declaration order + operand order...). This tool keeps a beam of the best distinct sources and walks the plateau:
  score = (diffs, order distance, register distance)
    diffs     = the judge's count;
    order     = edit distance between target and candidate instruction lists with registers masked
                (how far the SCHEDULE is from the target, even when the diff count does not move);
    register  = lines equal once registers are masked but different with them (pure allocation).
  Each step expands every beam member with hunt.mutations (declaration swaps, statement swaps, commutes,
  signedness, if-invert...) plus statement moves by 2-3 lines (a statement crossing several neighbours), judges the
  new ones in parallel (a source is never judged twice) and keeps the best --beam. Equal scores are kept, so the
  search crosses plateaus; it stops on a match, after --budget judges, or after --stall steps without a new best.
Writes the best source to --out (default FILE.tie.c) and prints the path of mutations that led to it.
Diagnosis of the remaining tie: prototypes/mwcc_ra/postsched.py OUT.c NAME --target (the scheduler's pick that differs).
Run from the game folder."""
import argparse
import hashlib
import os
import re
import sys
import time
from multiprocessing import Pool
from pathlib import Path

os.environ['WB_FULL'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

REG = re.compile(r'\b(r1[0-5]|r[0-9]|ip|lr|sp|sl|fp|sb)\b')


def norm(line, regs=True):
    s = ' '.join(line.split('@')[0].split())
    s = re.sub(r'^\s*[0-9a-f]+:\s*', '', s)
    return REG.sub('R', s) if not regs else s


def edit(a, b):
    if len(a) * len(b) > 4_000_000:
        return abs(len(a) - len(b)) + sum(x != y for x, y in zip(a, b))
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y))
        prev = cur
    return prev[-1]


def score(r):
    if r.get('match'):
        return (0, 0, 0)
    if r.get('status') not in ('near', 'size'):
        return (10 ** 6, 0, 0)
    full = r.get('full') or {}
    t, c = full.get('t') or [], full.get('c') or []
    tm, cm = [norm(x, False) for x in t], [norm(x, False) for x in c]
    order = edit(tm, cm)
    regs = sum(1 for x, y, xm, ym in zip(t, c, tm, cm) if xm == ym and norm(x) != norm(y))
    return (r.get('diffs') if r.get('diffs') is not None else 10 ** 5, order, regs)


SIMPLE = lambda l: l.strip().endswith(';') and not hunt.STMT_BAD.search(l) and not hunt.DECL.match(l)  # noqa: E731


def moves(src, name):
    """statement moves by 2..3 lines inside a run of plain statements at the same indentation"""
    sp = hunt.body_span(src, name)
    if not sp:
        return []
    _, b0, b1, _ = sp
    pre, body, post = src[:b0], src[b0:b1], src[b1:]
    L = body.split('\n')
    ind = lambda l: len(l) - len(l.lstrip())  # noqa: E731
    out = []
    for i, l in enumerate(L):
        if not SIMPLE(l):
            continue
        for d in (2, 3, -2, -3):
            j = i + d
            lo, hi = min(i, j), max(i, j)
            if lo < 0 or hi >= len(L):
                continue
            if not all(SIMPLE(L[k]) and ind(L[k]) == ind(l) for k in range(lo, hi + 1)):
                continue
            M = L[:]
            x = M.pop(i)
            M.insert(j, x)
            out.append((f'move {i}{d:+d}', pre + '\n'.join(M) + post))
    return out


def split_top(expr, op):
    out, depth, cur = [], 0, ''
    for ch in expr:
        if ch in '([':
            depth += 1
        elif ch in ')]':
            depth -= 1
        if ch == op and depth == 0:
            out.append(cur.strip()); cur = ''
        else:
            cur += ch
    out.append(cur.strip())
    return out


def sums(src, name):
    """`x = a + b + c (+ d);` / `return ...;`: every term order (<= 24) and two groupings (operand order of the adds
    and which partial sums stay live = which registers the allocator can reuse)"""
    import itertools
    sp = hunt.body_span(src, name)
    if not sp:
        return []
    _, b0, b1, _ = sp
    pre, body, post = src[:b0], src[b0:b1], src[b1:]
    out = []
    for m in re.finditer(r'^(\s*(?:return\s+|[\w\[\]\.>*-]+\s*[+]?=\s*))([^;=<>!&|?:]+);\s*$', body, re.M):
        expr = m.group(2)
        if '-' in expr.replace('->', ''):
            continue
        terms = split_top(expr, '+')
        if not 3 <= len(terms) <= 4 or any(not t for t in terms):
            continue
        forms = set()
        for perm in itertools.permutations(terms):
            forms.add(' + '.join(perm))
            if len(perm) == 4:
                forms.add(f'({perm[0]} + {perm[1]}) + ({perm[2]} + {perm[3]})')
            forms.add(f'{perm[0]} + ({" + ".join(perm[1:])})')
        for f in sorted(forms):
            if f == expr.strip():
                continue
            nb = body[:m.start(2)] + f + body[m.end(2):]
            out.append((f'sum {f[:40]}', pre + nb + post))
        lhs = m.group(1).strip()
        ind = m.group(1)[:len(m.group(1)) - len(m.group(1).lstrip())]
        if lhs.endswith('=') and not lhs.endswith('+='):
            v = lhs[:-1].strip()
            for perm in itertools.permutations(terms):   # x = a; x += b; ... (one vreg per step, other live ranges)
                lines = [f'{ind}{v} = {perm[0]};'] + [f'{ind}{v} += {t};' for t in perm[1:]]
                nb = body[:m.start()] + '\n'.join(lines) + body[m.end():]
                out.append((f'sum-split {"/".join(perm)[:40]}', pre + nb + post))
        for k, t in enumerate(terms):                     # one term through a temp declared just before
            if re.fullmatch(r'\w+', t):
                continue
            tmp = f'tf{k}'
            nexpr = ' + '.join(tmp if i == k else x for i, x in enumerate(terms))
            nb = body[:m.start()] + f'{ind}tf_{k} = {t};\n' + body[m.start():m.start(2)] \
                + nexpr.replace(tmp, f'tf_{k}') + body[m.end(2):]
            out.append((f'sum-temp {t[:30]}', pre + f'\n    s32 tf_{k};' + nb + post))
    return out


def key(src):
    return hashlib.sha1(re.sub(r'\s+', ' ', src).encode()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name'); ap.add_argument('file')
    ap.add_argument('-p', '--profile'); ap.add_argument('-j', type=int, default=8)
    ap.add_argument('--budget', type=int, default=2500); ap.add_argument('--beam', type=int, default=10)
    ap.add_argument('--stall', type=int, default=6); ap.add_argument('--out')
    a = ap.parse_args()
    src0 = Path(a.file).read_text(encoding='utf-8', errors='replace')
    out = Path(a.out or Path(a.file).with_suffix('.tie' + Path(a.file).suffix))
    t0 = time.time()
    with Pool(a.j, initializer=hunt._init, initargs=(False,)) as pool:
        prof = a.profile or pool.apply(hunt._profiles_job, (a.name,))[0]
        r0 = pool.apply(hunt._judge, ((a.name, src0, prof),))
        s0 = score(r0)
        print(f'start {r0.get("status")} {r0.get("diffs")} score {s0} ({prof})', flush=True)
        beam = [(s0, src0, [])]
        seen = {key(src0)}
        best = beam[0]
        judged, stall, step = 1, 0, 0
        while judged < a.budget and stall < a.stall and best[0][0] != 0:
            step += 1
            cand = []
            for _, s, path in beam:
                for tag, ns in hunt.mutations(s, a.name) + moves(s, a.name) + sums(s, a.name):
                    k = key(ns)
                    if k in seen:
                        continue
                    seen.add(k)
                    cand.append((ns, path + [tag]))
            if not cand:
                break
            cand = cand[:max(0, a.budget - judged)]
            rs = pool.map(hunt._judge, [(a.name, ns, prof) for ns, _ in cand], chunksize=2)
            judged += len(cand)
            scored = sorted(((score(r), ns, p) for r, (ns, p) in zip(rs, cand)), key=lambda x: x[0])
            pool_beam = sorted(beam + scored, key=lambda x: x[0])
            nb, ks = [], set()
            for item in pool_beam:   # keep distinct sources, prefer the new ones on equal scores (walk the plateau)
                k = key(item[1])
                if k not in ks:
                    ks.add(k); nb.append(item)
                if len(nb) >= a.beam:
                    break
            beam = nb
            if scored and scored[0][0] < best[0]:
                best = scored[0]; stall = 0
                out.write_text(best[1], encoding='utf-8', newline='\n')
            else:
                stall += 1
            print(f'step {step}: {len(cand)} judged ({judged} total), step best {scored[0][0] if scored else "-"}, '
                  f'overall {best[0]} [{time.time() - t0:.0f}s]', flush=True)
        if best is beam[0] and best[1] is src0:
            pass
        print(('MATCH ' if best[0][0] == 0 else 'best ') + f'{best[0]} via {" + ".join(best[2]) or "(start)"}')
        if best[1] is not src0:
            out.write_text(best[1], encoding='utf-8', newline='\n')
            print(f'-> {out}')


if __name__ == '__main__':
    main()
