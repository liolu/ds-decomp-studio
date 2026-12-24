"""errnear.py - the drafts abisweep.py left as "does not compile": errfix.py's repairs, guided by the compiler's message.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/errnear.py [-j N] [--prof "2.0/sp1p5"] [--near FILE] [--out FILE]

typefix (armsweep.py) only gives a type to `*(a + b)`. The rest was left out of every later step, although the message
names the repair: `x = arg3 - arg4` into a pointer, `*(0x040000B0 + i)`, `**((M2C_UNK *) &table[i])`... Here errfix.py's rules
are applied to the first error until the draft compiles, then it goes back to abi_near.json with its distance
(at least 1: `armsweep.py abisweep --near` judges it again and reports the exact ones).
Then `products`: m2c's MULT_HI / MULTU_HI (never compiled: an unknown function) as `/ K`, fixed-point or s64 products.
Why: Dr Kawashima's Brain Training (2026-12-24): 149 drafts, 104 KB, a quarter of the open code.
"""
import argparse, collections, json, re, sys, tempfile, time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import abisweep  # noqa: E402
import errfix  # noqa: E402


class Tools:  # what errfix.first_error() needs of workbench, without a module to select
    am, pc, ROOT = abisweep.am, abisweep.pc, abisweep.am.ROOT


def table_of_pointers(lines, li, msg, name):
    """`**((M2C_UNK *)((s8 *)&data_X + (i * 4)))`: the table holds pointers, the width of the last load is not known."""
    if '**((M2C_UNK *)' in lines[li]:
        for t in ('s32 **', 'u8 **', 'u16 **', 's16 **', 's8 **'):
            yield lines[:li] + [lines[li].replace('**((M2C_UNK *)', f'**(({t})')] + lines[li + 1:]
    elif re.search(r'\*\(\(M2C_UNK \*\)', lines[li]):
        for t in ('s8 **', 's32 *'):
            yield lines[:li] + [lines[li].replace('*((M2C_UNK *)', f'*(({t})')] + lines[li + 1:]


def pointer_sum(lines, li, msg, name):
    """`p = a - b;`, `p = q * 4;` into a variable m2c calls a pointer: it is a number (try the declaration first)."""
    if m := re.match(r'\s*(\w+) = ', lines[li]):
        for k in range(li):
            if re.match(rf'\s+(?:\w+ )+\*+{m[1]};', lines[k]):
                yield lines[:k] + [f'    s32 {m[1]};'] + lines[k + 1:]
                yield lines[:k] + [f'    s8 *{m[1]};'] + lines[k + 1:]


def repair(job):
    x, prof = job
    errfix.wbm = Tools
    name, src, steps = x[0], x[4], collections.Counter()
    try:
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            err = errfix.first_error(src, prof, tmp)
            for _ in range(60):
                if not err:
                    return x, src, steps, None
                fam, msg, li, _ = err
                lines, seen, ok = src.splitlines(), set(), False
                if not 0 <= li < len(lines) and fam != 'label-decl':
                    break
                rules = [table_of_pointers, pointer_sum, *([errfix.RULES[fam]] if fam in errfix.RULES else [])]
                for rule in rules:
                    for cand in rule(lines, li, msg, name) or ():
                        cs = '\n'.join(cand) + '\n' if cand else src
                        if cs in seen or cs == src or len(seen) > 40:
                            continue
                        seen.add(cs)
                        e2 = errfix.first_error(cs, prof, tmp)
                        if e2 is None or e2[2] > li or e2[2] == li and e2[1] != msg:
                            src, err, ok = cs, e2, True
                            steps[rule.__name__] += 1
                            break
                    if ok:
                        break
                if not ok:
                    break
    except Exception as e:  # noqa: BLE001 - one odd draft must not end the run
        return x, None, steps, repr(e)[:150]
    return x, None, steps, f'{err[0]}: {err[1][:110]}' if err else 'too many steps'


def products(src):
    """m2c's MULT_HI (high word of a 64-bit product): a division by a constant, a fixed-point product, a sum of products."""
    if 'MULT_HI(' not in src and 'MULTU_HI(' not in src:
        return
    s, big = src, set()
    for _ in range(20):  # `(a * b) + (MULT_HI(a, b) << 0x20)` = (s64) a * b (smull, then smlal with the products added)
        i = next((m.start() for m in re.finditer(r'\(MULT_HI\(', s) if s[errfix._matching_paren(s, m.end() - 1) + 1:].startswith(' << 0x20)')), -1)
        if i < 0:
            break
        e = errfix._matching_paren(s, i + 8)
        args = s[i + 9:e]
        d, k = 0, 0
        for k, c in enumerate(args):
            d += (c == '(') - (c == ')')
            if c == ',' and not d:
                break
        a, b = args[:k].strip(), args[k + 1:].strip()
        low, end = f'({a} * {b}) + ', e + len(' << 0x20)') + 1
        if not s[:i].endswith(low):
            break
        s = s[:i - len(low)] + f'((s64) ({a}) * ({b}))' + s[end:]
    for l in s.splitlines():
        if (m := re.match(r'\s+(\w+) = .*\(s64\) \(', l)):
            big.add(m[1])
            t = re.sub(r'\+ \((M2C_FIELD\([^()]*\)|[\w.]+) \* (M2C_FIELD\([^()]*\)|[\w.]+)\)', r'+ ((s64) (\1) * (\2))', l)
            s = s.replace(l, t)
    for v in big:  # ((u32) v >> 0xC) | ((s32) (v >> 0x20) << 0x14) = the 64-bit shift
        s = re.sub(rf'\(\(u32\) {v} >> (0x\w+)\) \| \(\(s32\) \({v} >> 0x20\) << 0x\w+\)', rf'(s32) ({v} >> \1)', s)
        s = re.sub(rf'^(\s+)(?:s32|u32|M2C_UNK) {v};', rf'\1s64 {v};', s, flags=re.M)
    for x in dict.fromkeys((s, src)):
        try:
            y = abisweep.am._mult_hi(x)
        except Exception:  # noqa: BLE001 - an odd draft
            y = x
        for z in (y, x):
            if z != src:
                yield z
                w = re.sub(r'\((?:s32|u32)\) (\w+) / (\w+)', r'\1 / \2', z)  # the low word given on to a call is a leftover
                if w != z:
                    yield w


def rework(a, prof, rows):
    """Every open draft with a MULT_HI: the variants of products(), kept when closer."""
    items = [(x[0], x[2], x[3], s) for x in rows if x[1] and not x[5] for s in dict.fromkeys(products(x[4]))]
    names = {i[0] for i in items}
    targets = {x[0]: abisweep.pc.target_bytes(x[3], x[2]) for x in rows if x[0] in names}
    parts = [(items[i:i + 40], prof, abisweep._c_flags, targets) for i in range(0, len(items), 40)]
    best = {}
    with Pool(a.j) as p:
        for part, res in zip(parts, p.imap(abisweep.judge_part, parts)):
            for it, (bad, _) in zip(part[0], res):
                if bad is not None and bad < best.get(it[0], (99999,))[0]:
                    best[it[0]] = (bad, it[3])
    old = {x[0]: x[1] for x in rows}
    out = [(x[0], max(1, best[x[0]][0]), x[2], x[3], best[x[0]][1], x[5]) if x[0] in best and best[x[0]][0] < old[x[0]] else x for x in rows]
    print(f'products: {len(names)} drafts, {sum(best[n][0] < old[n] for n in best)} closer, {sum(b[0] == 0 for b in best.values())} exact')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-j', type=int, default=8)
    ap.add_argument('--prof', default='2.0/sp1p5')
    ap.add_argument('--near', type=Path, default=abisweep.HUNT / 'abi_near.json')
    ap.add_argument('--out', type=Path, help='default: --near itself')
    a = ap.parse_args()
    t0 = time.time()
    rows = json.loads(a.near.read_text(encoding='utf-8'))
    broken = [x for x in rows if x[1] >= 99999 and not x[5]]
    steps, left, fixed = collections.Counter(), collections.defaultdict(list), {}
    ver, _, extra = a.prof.partition(' ')
    with Pool(a.j) as p:
        for x, src, st, why in p.imap_unordered(repair, [(x, a.prof) for x in broken]):
            steps += st
            if src:
                fixed[x[0]] = (x, src)
            else:
                left[why].append(x[0])
        items = [(n, x[2], x[3], s) for n, (x, s) in fixed.items()]
        targets = {n: abisweep.pc.target_bytes(x[3], x[2]) for n, (x, _) in fixed.items()}
        parts = [(items[i:i + 40], (ver, extra), abisweep._c_flags, targets) for i in range(0, len(items), 40)]
        dist = {it[0]: bad for part, res in zip(parts, p.imap(abisweep.judge_part, parts)) for it, (bad, _) in zip(part[0], res)}
    done = {n: (n, max(1, dist[n]), x[2], x[3], s, x[5]) for n, (x, s) in fixed.items() if dist.get(n) is not None}
    out = rework(a, (ver, extra), [done.get(x[0], x) for x in rows])
    (a.out or a.near).write_text(json.dumps(out), encoding='utf-8')
    print(f'{len(broken)} broken, {len(done)} compile now ({sum(v[2] for v in done.values())} bytes), {sum(dist[n] == 0 for n in done)} exact, '
          f'{sum(dist[n] <= 30 for n in done)} near, {time.time() - t0:.0f}s; repairs {dict(steps)}')
    for why, ns in sorted(left.items(), key=lambda v: -len(v[1]))[:25]:
        print(f'{len(ns):4} {why}  {ns[:3]}')


if __name__ == '__main__':
    main()
