"""immfix.py DIR [-j 8] [--rounds 3] : fix the constants of near misses whose only differences are immediates.

DIR holds candidate files NAME.c|.cpp (e.g. portsame's OUT/miss, with OUT/miss.json giving each profile).
Each is judged; while the result is `near` with the same size, every differing line whose instructions differ
only by one immediate gives a pair candidate->target (`ldr r1,[r1,#0x79c]` vs `#0x7a4`). The C's integer literals
are then rewritten: v == a -> b, and the composite forms the compiler splits (`0x479C` = add #0x4000 + #0x79c:
v & 0xfff == a -> v - a + b, also with a shifted by 8 for rotated immediates). Matches (judge match + relcheck
SAME) go to DIR/fixed/NAME.c + results.json for `workbench.py submit-many DIR/fixed`.

Why (Sims 2 Japan, 2026-12-22): the JP global state struct has 8 more bytes than the EU one, so 258 functions of
the EU had the same code with shifted field offsets (data_0213e434 + 0x479C -> 0x47A4) and clone_match's literal
replacement missed the composite constants. Technique id: imm-remap.
"""
import argparse, json, re, subprocess, sys
from multiprocessing import Pool
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GT))

LINE = re.compile(r'^\s*\d+\s+\*\s+(.*?)\s*\|\s*(.*?)\s*$')
IMM = re.compile(r'#(-?(?:0x[0-9a-fA-F]+|\d+))')
LIT = re.compile(r'(?<![\w.])(0[xX][0-9a-fA-F]+|\d+)([uUlL]*)(?![\w.])')


def pairs(diff):
    """{candidate immediate: target immediate} from the starred lines that differ by one immediate only."""
    out = {}
    for line in diff.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        t, c = (re.sub(r'\s*@.*$', '', x) for x in m.groups())
        ti, ci = IMM.findall(t), IMM.findall(c)
        if len(ti) != len(ci) or IMM.sub('#', t) != IMM.sub('#', c):
            continue
        for a, b in zip(ci, ti):
            a, b = int(a, 0), int(b, 0)
            if a != b:
                if out.get(a, b) != b:
                    return None  # one constant would need two values: not an offset shift
                out[a] = b
    return out


def remap(src, mp):
    def sub(m):
        v = int(m.group(1), 0)
        for a, b in mp.items():
            if v == a:
                nv = b
            elif v > 0xfff and a <= 0xfff and (v & 0xfff) == a:
                nv = v - a + b
            elif v > 0xffff and a <= 0xffff and a > 0xfff and (v & 0xffff) == a:
                nv = v - a + b
            else:
                continue
            return (hex(nv) if m.group(1).lower().startswith('0x') else str(nv)) + m.group(2)
        return m.group(0)
    head, _, body = src.partition('\n')  # keep the /* compiler: */ line
    return head + '\n' + LIT.sub(sub, body)


def job(args):
    name, path, prof, rounds = args
    import hunt
    hunt._init()
    src = Path(path).read_text(encoding='utf-8', errors='replace').lstrip('\ufeff')
    last = None
    for _ in range(rounds + 1):
        r = hunt._judge((name, src, prof))
        if r.get('match'):
            # the judge masks pool words: a constant loaded from the pool (ldr r0, =0x47ac) may still be off
            import relcheck
            same, _w, _c, msg = relcheck.check(name, src, prof)
            m = re.match(r'POOL CONSTANT at \S+: target (0x[0-9a-f]+), candidate (0x[0-9a-f]+)', msg or '')
            if m:
                new = remap(src, {int(m.group(2), 16): int(m.group(1), 16)})
                if new != src:
                    last, src = src, new
                    continue
                return name, None, 'pool constant not found in C ' + msg[:60]
            return name, src, 'match'
        if r.get('status') != 'near' or r.get('size') != r.get('target_size'):
            return name, None, f"{r.get('status')} {r.get('diffs')}"
        mp = pairs(r.get('diff') or '')
        if not mp:
            return name, None, f"near {r.get('diffs')}, not immediates only"
        new = remap(src, mp)
        if new == src:
            return name, None, f"near {r.get('diffs')}, constant not found in C {mp}"
        last, src = src, new
    return name, None, 'rounds exhausted'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir'); ap.add_argument('-j', type=int, default=8); ap.add_argument('--rounds', type=int, default=8)
    a = ap.parse_args()
    d = Path(a.dir)
    meta = {}
    for mj in (d / 'miss.json', d.parent / 'miss.json'):
        if mj.exists():
            meta = json.loads(mj.read_text(encoding='utf-8'))
            break
    jobs = []
    for f in sorted(list(d.glob('*.c')) + list(d.glob('*.cpp'))):
        prof = (meta.get(f.stem) or {}).get('profile')
        if not prof:
            m = re.match(r'/\*\s*compiler:\s*([^*]+?)\s*\*/', f.read_text(encoding='utf-8', errors='replace'))
            prof = ' '.join(m.group(1).split()) if m else '1.2/sp2p3'
        jobs.append((f.stem, str(f), prof, a.rounds))
    out = d / 'fixed'; out.mkdir(exist_ok=True)
    res, why = {}, {}
    with Pool(a.j) as pool:
        for name, src, st in pool.imap_unordered(job, jobs):
            why[name] = st
            if src is None:
                continue
            p = out / f'{name}.c'
            p.write_text(src, encoding='utf-8', newline='\n')
            prof = next(j[2] for j in jobs if j[0] == name)
            rel = subprocess.run([sys.executable, str(GT / 'relcheck.py'), name, str(p), prof], capture_output=True,
                                 text=True)
            last = (rel.stdout.strip().splitlines() or [''])[-1]
            if last == 'SAME':
                res[name] = {'status': 'match', 'match': True, 'profile': prof}
                print(f'{name}: MATCH', flush=True)
            else:
                why[name] = 'relcheck ' + last[:80]
                p.unlink()
    (out / 'results.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    (out / 'why.json').write_text(json.dumps(why, indent=1), encoding='utf-8')
    from collections import Counter
    print(Counter(w.split(' ')[0] for w in why.values()).most_common())
    print(f'{len(res)} matches -> {out} (workbench.py submit-many {out})')


if __name__ == '__main__':
    main()
