"""armsweep.py - abisweep.py / bulkperm.py for ARM games: the distance that guides their repairs reads ARM words.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/armsweep.py abisweep [--overlays] [--near] [-j N] [--prof "2.0/sp1p5"]
    python ../../../../studio/gametools/prototypes/armsweep.py bulkperm [--minutes 10] [-j N] [--prof "2.0/sp1p5"]
    python ../../../../studio/gametools/prototypes/armsweep.py typefix [-j N] [--prof "2.0/sp1p5"]
    python ../../../../studio/gametools/prototypes/armsweep.py rules [-j N] [--prof "2.0/sp1p5"]

Both were written for a Thumb game: abisweep.distance() decodes halfwords, so on ARM code the "best" draft of a function
was close to random (branch offsets, registers and immediates all weighed the same) and the four repair rounds started
from the wrong one. Same idea here on 32-bit words: calls and pools blank, then the shape without registers.
bulkperm.py takes distance 0 for a match: the numbers of the literal pool are compared too.
typefix: the drafts abisweep left as "does not compile" because of `*(a + b)` without a type (ldr rX, [rA, rB] whose base
m2c takes for a number): every access gets each width the asm uses, the drafts that compile go back to abi_near[_ov].json
(run abisweep --near after it).
rules: what the ARM code says and m2c does not write, on every draft that is still wrong, best variant kept, 4 rounds:
smlabb / smulbb = a s16 operand; `and #0xff`, lsl #16 = a u8 / u16 one; movne + moveq in the other order = the opposite
ternary; mov #255 + strb = u8, not s8; `movs r1, r0` after a call = the result is an argument of the next call; `add r0, sp`
+ `ldr rX, [r1]` + blx = a virtual function that returns a struct (`p = obj->get(id)`). Exact ones: found_rules.json.
Why: Hotel Dusk (ARM, 2.0/sp1p5), 2026-12-24.
"""
import difflib, itertools, json, re, struct, sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import abisweep  # noqa: E402
import shapes  # noqa: E402


def words(code):
    return list(struct.unpack(f'<{len(code) // 4}I', code[:len(code) & ~3]))


def pools(w):
    out = set()
    for i, x in enumerate(w):
        if x & 0x0F7F0000 == 0x051F0000:  # ldr rX, [pc, #imm]
            o = (x & 0xFFF) // 4
            out.add(i + 2 + (o if x & 0x00800000 else -o))
    return out


def outside(w, i):
    """`b` to another function (a tail call)."""
    o = w[i] & 0xFFFFFF
    return w[i] & 0x0F000000 == 0x0A000000 and not 0 <= i + 2 + (o - 0x1000000 if o & 0x800000 else o) < len(w)


def masked(w, tails=frozenset()):
    pool, out = pools(w), []
    for i, x in enumerate(w):
        if x & 0xFE000000 == 0xFA000000:
            x = 0xEB000000
        out.append(-1 if i in pool else x & 0xFF000000 if x & 0x0F000000 == 0x0B000000 or i in tails and x & 0x0F000000 == 0x0A000000 else x)
    return out


def shape(x):
    """An ARM word without its registers and branch offset; condition, operation and immediates stay."""
    if x < 0:
        return x
    k = x >> 25 & 7
    if k == 5:
        return x & 0xFF000000
    if k == 4:
        return x & 0xFFF00000
    if k == 0 and x & 0x90 == 0x90:  # mul, ldrh, ldrsb...
        return x & (0xFFF00FF0 if x & 0x60 and x & 0x00400000 == 0 else 0xFFF00FFF if x & 0x60 else 0xFFF000F0)
    if k in (0, 3):  # register operand, the shift stays
        return x & 0xFFF00FF0
    return x & 0xFFF00FFF


def distance(t, c, addr):
    t, c = words(t), words(c)
    tails = {i for i in range(len(t)) if outside(t, i)} if len(t) == len(c) else set()
    a, b = masked(t, tails), masked(c, tails)
    if a == b:  # 0 in the object = an address the linker fills
        return sum(i < len(c) and c[i] not in (0, t[i]) for i in pools(t))

    def lost(x, y):
        return max(len(x), len(y)) - sum(m.size for m in difflib.SequenceMatcher(None, x, y, False).get_matching_blocks())
    return 1 + lost(a, b) + 4 * lost([shape(x) for x in a], [shape(x) for x in b])


WIDTH = {'ldr': 's32', 'str': 's32', 'ldrb': 'u8', 'strb': 'u8', 'ldrh': 'u16', 'strh': 'u16', 'ldrsh': 's16', 'ldrsb': 's8'}
COND = 'eq ne hs lo mi pl vs vc hi ls ge lt gt le'.split()


def widths(asm):
    """C types of the register-offset accesses of a function."""
    out = {}
    for m in re.finditer(r'^\s+((?:ldr|str)\w*) \w+, \[\w+, -?r\w+|^\s+((?:ldr|str)\w*) \w+, \[\w+\]', asm, re.M):
        op = m[1] or m[2]
        op = op if op in WIDTH else op[:-2] if op[-2:] in COND else op
        if op in WIDTH:
            out[WIDTH[op]] = 1
    return list(out)


def typed(src, asm, most=200):
    """The source with a type on each `*(...)` that has none, every combination up to MOST."""
    spots = []
    for m in re.finditer(r'(?<![\w)\]])(?<!\) )(?<!\w )\*\((?!(?:const |volatile )?(?:struct )?\w+ \*+\))|(?<=return )\*\((?!\w+ \*+\))', src):
        spots.append(m.start() + 1)
    kinds = widths(asm)
    if not spots or not kinds:
        return []
    combos = itertools.product(kinds, repeat=len(spots)) if len(kinds) ** len(spots) <= most else [(k,) * len(spots) for k in kinds]
    out = []
    for c in combos:
        s = src
        for at, k in sorted(zip(spots, c), reverse=True):
            s = f'{s[:at]}({k} *){s[at:]}'
        out.append(s)
    return out


def typefix(prof, jobs):
    am, vs = abisweep.am, abisweep.vs
    import workbench as wb
    for tag in ('', '_ov'):
        near = abisweep.HUNT / f'abi_near{tag}.json'
        if not near.exists():
            continue
        rows = json.loads(near.read_text(encoding='utf-8'))
        broken = {x[0]: x for x in rows if x[1] == 99999 and not x[5]}
        asm = vs.asm_index(broken)
        items = [(n, x[2], x[3], s) for n, x in broken.items() for s in typed(x[4], asm.get(n, ''))]
        targets = {}
        for n, x in broken.items():
            wb.select_module(n)
            targets[n] = am.pc.target_bytes(x[3], x[2])
        parts = [(items[i:i + 60], prof, abisweep._c_flags, targets) for i in range(0, len(items), 60)]
        best = {}
        with Pool(jobs) as p:
            for part, res in zip(parts, p.imap(abisweep.judge_part, parts)):
                for it, (bad, _) in zip(part[0], res):
                    if bad is not None and bad < best.get(it[0], (99999,))[0]:
                        best[it[0]] = (bad, it[3])
        # an exact one gets distance 1: abisweep --near judges it again and reports it
        near.write_text(json.dumps([(x[0], max(1, best[x[0]][0]), x[2], x[3], best[x[0]][1], x[5]) if x[0] in best else x for x in rows]),
                        encoding='utf-8')
        print(f'{near.name}: {len(broken)} broken, {len(items)} variants, {len(best)} compile now, '
              f'{sum(b[0] == 0 for b in best.values())} exact, {sum(b[0] <= 30 for b in best.values())} near', flush=True)


RET = re.compile(r'^( *)(\(\((VC\d+) \*\) .*\)->v)\((\(s32\) \([^;]*?\)|[^,;]*), (.*)\);\n', re.M)


def struct_return(src):
    """`obj->v(obj, id); sp[3..5] = sp[0..2]` -> `p = obj->v(id)`, a 3-word struct returned by value."""
    out, n = src, 0
    for m in RET.finditer(src):
        rest = src[m.end():]
        c = re.match(r' *M2C_FIELD\((sp\w+), s32 \*, (\w+)\) = \(s32\) \(\(?\*\(s32 \*\) ?(sp\w+)\)?\);\n'
                     r' *M2C_FIELD\(\1, s32 \*, \w+\) = \(s32\) \(M2C_FIELD\(\3, s32 \*, 4\)\);\n'
                     r' *M2C_FIELD\(\1, s32 \*, \w+\) = \(s32\) \(M2C_FIELD\(\3, s32 \*, 8\)\);\n', rest)
        if not c or c[1] != c[3] or m[3] not in out:
            continue
        sp, to, p = c[1], int(c[2], 0), f'ret{n}'
        n += 1
        out = out.replace(m[0] + c[0], f'{m[1]}{p} = {m[2]}({m[5]});\n')
        out = re.sub(rf'^    s32 {sp}\[\d+\];\n', f'    Ret3 {p};\n', out, flags=re.M)
        for k in range(3):
            for o in (k * 4, to + k * 4):
                out = re.sub(rf'M2C_FIELD\({sp}, s32 \*, (?:{o}|0x{o:X})\)', p + ('.h.w0', '.h.w1', '.v')[k], out)
        out = re.sub(rf'\(?\*\(s32 \*\) ?{sp}\)?', f'{p}.h.w0', out).replace(f'if ({p}.h.w0 ', f'if (({p}.h.w0) ')
        args = ', '.join(['s32'] * (m[5].count('(s32) (') or m[5].count(',') + 1))
        out = re.sub(rf'(struct {m[3]} \{{.*?virtual )void v\([^)]*\)', rf'\1Ret3 v({args})', out, count=1, flags=re.S)
    return [out.replace('#include "m2c.h"\n', '#include "m2c.h"\nstruct Ret3 {\n    struct {\n        s32 w0, w1;\n    } h;\n    s32 v;\n};\n', 1)] if n else []


def call_variants(src, asm, head):
    """Higurashi 3 (2026-12-24): `f(x) + y` where the ROM keeps the result in its own variable (`mov r1, r0` ... `add r1, r1, r5`)
    = `(v = f(x), v += y)`; a `(u8)` m2c adds to an argument the ROM passes whole; globals indexed with the wrong width."""
    out = []
    for m in itertools.islice(re.finditer(r'\b\w+\(', src[head.end():]), 60):
        a = head.end() + m.start()
        e = abisweep.balanced(src, head.end() + m.end() - 1)
        if not m[0].startswith(('func_', '_Z')) or not isinstance(e, int):
            continue
        o = re.match(r' ([-+&|^*]|<<|>>) ((?:\(\w+\) )?\w+)\b(?![\[(])', src[e:])
        if o:
            t = f'{src[:a]}(cv = {src[a:e]}, cv {o[1]}= {o[2]}){src[e + o.end():]}'
            out.append(t.replace(head[0] + '\n', head[0] + '\n    s32 cv;\n', 1))
    for m in itertools.islice(re.finditer(r'(?:\(s32\) )?\(u(?:8|16)\) (?=\w)', src[head.end():]), 8):
        a = head.end() + m.start()
        out.append(src[:a] + src[head.end() + m.end():])
    for m in itertools.islice(re.finditer(r'^( *)if \((.+)\) \{\n\s*return ([^;{}]+);\n\s*\}\n\s*return ([^;{}]+);', src, re.M), 4):
        c, neg, x, y = m[2], abisweep.negated(m[2]), m[3], m[4]
        for t in (f'return ({c}) ? {x} : {y};', f'return ({neg}) ? {y} : {x};', f'if ({neg}) {{\n{m[1]}    return {y};\n{m[1]}}}\n{m[1]}return {x};'):
            out.append(f'{src[:m.start()]}{m[1]}{t}{src[m.end():]}')
    kinds = [k for k, r in (('u8', r'\b(?:ldr|str)b'), ('s8', r'\bldrsb'), ('u16', r'\b(?:ldr|str)h'), ('s16', r'\bldrsh')) if re.search(r, asm)]
    for k in kinds:
        for m in itertools.islice(re.finditer(r'\(M2C_UNK \*\)|\(s32 \*\)|, (?:s32|u32|M2C_UNK) \*, ', src[head.end():]), 10):
            a = head.end() + m.start()
            out.append(src[:a] + re.sub(r'M2C_UNK|[su]32', k, m[0]) + src[head.end() + m.end():])
        for m in itertools.islice(re.finditer(r'^extern (?:M2C_UNK|s32|u32) (\w+);', src, re.M), 6):
            out.append(f'{src[:m.start()]}extern {k} {m[1]};{src[m.end():]}')
    return out


def variants(src, asm):
    out = []
    head = re.search(r'^\w[^;\n]*\) \{$', src, re.M)
    if not head:
        return out
    kinds = [k for k, r in (('s16', r'\bsm(?:la|ul)[bt][bt]|asr #0x10'), ('u8', r'\band r\d+, r\d+, #0xff\b'), ('u16', r'lsr #0x10'), ('s8', r'asr #0x18'))
             if re.search(r, asm)]
    params = [m for m in re.finditer(r'\b(?:s32|M2C_UNK) (arg\d)\b', head[0])]
    for k in kinds:  # the type of one variable, of every pair of parameters
        for r in (1, 2):
            for c in itertools.combinations(params, r):
                h = head[0]
                for m in reversed(c):
                    h = h[:m.start()] + f'{k} {m[1]}' + h[m.end():]
                out.append(src.replace(head[0], h, 1))
        for m in re.finditer(r'^    s32 (\w+);$', src[head.end():], re.M):
            a = head.end() + m.start()
            out.append(f'{src[:a]}    {k} {m[1]};{src[head.end() + m.end():]}')
    if re.search(r'mov(?:ne|eq) r\d+, #', asm):
        for m in re.finditer(r'^( *)if \((.+)\) \{\n\s*(return|\w+ =) (?:\(s32\) )?\(?([01])\)?;\n\s*\}(?: else \{\n\s*\3 (?:\(s32\) )?\(?([01])\)?;\n\s*\}|\n\s*return \(?([01])\)?;)', src, re.M):
            a, b, neg = m[4], m[5] or m[6], abisweep.negated(m[2])
            for x in (f'({m[2]}) ? {a} : {b}', f'({neg}) ? {b} : {a}', f'!({m[2]}) ? {b} : {a}', f'{"" if a == "1" else "!"}({m[2]})'):
                out.append(f'{src[:m.start()]}{m[1]}{m[3]} {x};{src[m.end():]}')
            out.append(f'{src[:m.start()]}{m[1]}if ({neg}) {{\n{m[1]}    {m[3]} {b};\n{m[1]}}} else {{\n{m[1]}    {m[3]} {a};\n{m[1]}}}{src[m.end():]}')
    if re.search(r'strb', asm):
        out += [src.replace('s8 *', 'u8 *').replace('uu8', 'u8')]
        out += [f'{src[:m.start()]}u8 *{src[m.end():]}' for m in re.finditer(r'\bs8 \*', src)][:12]
    if re.search(r'ldrs?h|strh', asm):
        for m in itertools.islice(re.finditer(r'\b([su])16 \*', src), 16):
            out.append(f'{src[:m.start()]}{"u" if m[1] == "s" else "s"}16 *{src[m.end():]}')
    if re.search(r'\bbl \S+\n\s+movs r[1-3], r0', asm):
        for m in re.finditer(r'^( *)if \((func_\w+\([^;\n]*\)) (==|!=) (0|NULL)\) \{\n', src, re.M):
            tail = src[m.end():]
            for c in itertools.islice(re.finditer(r'\b(func_\w+)\(', tail), 3):
                q = abisweep.balanced(tail, c.end() - 1)
                if not isinstance(q, int):
                    continue
                e = q - 1
                sep = ', ' if tail[c.end():e].strip() else ''
                body = f'{tail[:e]}{sep}fwd{tail[e:]}'
                s = f'{src[:m.start()]}{m[1]}fwd = {m[2]};\n{m[1]}if (fwd {m[3]} 0) {{\n{body}'
                s = s.replace(head[0] + '\n', head[0] + '\n    s32 fwd;\n', 1)
                out.append(re.sub(rf'^((?:extern )?\w+ \**{c[1]})\([^)]*\);', r'\1();', s, count=1, flags=re.M))
    if RET.search(src):
        out += struct_return(src)
    out += shapes.variants(src, asm)
    out += call_variants(src, asm, head)
    return [x for x in dict.fromkeys(out) if x != src]


def rules(prof, jobs, rounds=6):
    am, vs = abisweep.am, abisweep.vs
    import workbench as wb
    out = vs.OUT / 'found_rules.json'
    done = {p.stem for p in (am.ROOT / 'src').rglob('*.c*')} | {x[0] for r in vs.OUT.glob('found*.json') for x in json.loads(r.read_text(encoding='utf-8'))}
    rows = {}
    for tag in ('', '_ov'):
        f = abisweep.HUNT / f'abi_near{tag}.json'
        for x in json.loads(f.read_text(encoding='utf-8')) if f.exists() else []:
            if x[0] not in done and x[1] < 99999:
                rows[x[0]] = [x[1], x[2], x[3], x[4], x[5], tag]
    asm, targets = vs.asm_index(rows), {}
    for n, x in rows.items():
        wb.select_module(n)
        targets[n] = am.pc.target_bytes(x[2], x[1])
    wb.select_module('main')
    todo, start = set(rows), {n: x[0] for n, x in rows.items()}
    for x in rows.values():  # C++ drafts without a class: back to C (only kept when they still compile, see below)
        if x[4] and (c := shapes.plain_c(x[3])):
            x.append(c[0])
    with Pool(jobs) as p:
        for rnd in range(rounds):
            parts = []
            for cpp in (False, True):
                items = [(n, rows[n][1], rows[n][2], s) for n in sorted(todo) if rows[n][4] == cpp for s in variants(rows[n][3], asm.get(n, ''))]
                if not cpp and not rnd:
                    items += [(n, x[1], x[2], s) for n, x in sorted(rows.items()) if len(x) > 6 for s in [x[6], *variants(x[6], asm.get(n, ''))]]
                if cpp and not rnd:  # C drafts of the same call: C++ first
                    for n in sorted(todo):
                        if not rows[n][4] and re.search(r'M2C_UNK \(\*\*\)\([^)]*\), \w+\)\(&?sp', rows[n][3]):
                            frame = re.search(r'\bsub sp, sp, #(\w+)', asm[n])
                            for c in abisweep.cplus(rows[n][3], n, int(frame[1], 0) if frame else 0):
                                items += [(n, rows[n][1], rows[n][2], s) for s in struct_return(c)]
                pr = (prof[0], f'{prof[1]} {abisweep.cs.CPP}') if cpp else prof
                fl = abisweep.CPP_FLAGS if cpp else abisweep._c_flags
                for i in range(0, len(items), 60):
                    q = items[i:i + 60]
                    parts.append((q, pr, fl, {k: targets[k] for k in {y[0] for y in q}}, cpp))
            todo = set()
            for part, res in zip(parts, p.imap(abisweep.judge_part, [q[:4] for q in parts])):
                for it, (bad, _) in zip(part[0], res):
                    if bad is not None and (bad < rows[it[0]][0] or len(rows[it[0]]) > 6 and it[3] == rows[it[0]][6] and bad == rows[it[0]][0]):
                        rows[it[0]][0], rows[it[0]][3], rows[it[0]][4] = bad, it[3], part[4]
                        todo.add(it[0])
            todo = {n for n in todo if rows[n][0]}
            print(f'round {rnd + 1}: {sum(len(q[0]) for q in parts)} variants, {sum(not x[0] for x in rows.values())} exact, '
                  f'{sum(x[0] < start[n] for n, x in rows.items())} of {len(rows)} closer', flush=True)
            if not todo:
                break
    mark = '' if prof == tuple(am.COMPILERS[0]) else f'{am.MARKER}{am.prof_str(prof)} */\n'
    found = [(n, x[1], x[2], mark + x[3]) for n, x in rows.items() if not x[0]]
    old = json.loads(out.read_text(encoding='utf-8')) if out.exists() else []
    out.write_text(json.dumps(old + found), encoding='utf-8')
    for tag in ('', '_ov'):
        f = abisweep.HUNT / f'abi_near{tag}.json'
        if f.exists():
            keep = [x for x in json.loads(f.read_text(encoding='utf-8')) if x[0] not in rows]
            f.write_text(json.dumps(keep + [(n, *x[:5]) for n, x in rows.items() if x[5] == tag and x[0]]), encoding='utf-8')
    print(f'{len(found)} exact, {sum(x[1] for x in found)} bytes')


abisweep.distance = distance  # also in the worker processes: they import this file again

if __name__ == '__main__':
    tool = sys.argv.pop(1)
    if not any(x.startswith('--prof') for x in sys.argv):
        sys.argv += ['--prof', '2.0/sp1p5']
    if tool == 'abisweep':
        sys.argv.append('--arm')
        abisweep.main()
    elif tool in ('typefix', 'rules'):
        opt = dict(zip(sys.argv[1::2], sys.argv[2::2]))
        ver, _, extra = opt['--prof'].partition(' ')
        {'typefix': typefix, 'rules': rules}[tool]((ver, extra), int(opt.get('-j', 8)))
    else:
        import bulkperm
        bulkperm.main()
