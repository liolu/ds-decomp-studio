"""abisweep.py - second pass after versionsweep.py: give m2c the real signatures, repair its usual errors, judge in bulk.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/abisweep.py [--overlays] [--drafts N] [--size N] [-j N] [--prof "2.0/sp1p6 -thumb"]

1. Signatures from the disassembly of every module, ARM and Thumb: liveness of r0-r3 through the whole flow graph, repeated
   until the callees' signatures no longer change what their callers need (`f(a) { g(); ... }` with r0 untouched = g(a)).
   The callers know more: a compiler never writes a register for nothing, so r0-r3 written before a call and not read in
   between are arguments, even when the callee ignores them.
   A function returns a value when a caller uses r0 after the call. Kept in build/hunt/abi.json (--fresh: again).
2. Drafts of each open function: with the callees in the m2c context, with its own signature too, and returning / not.
3. Repairs: `this` of the virtual calls, `*(a + b)` without a type (the width comes from the asm), stack slots declared
   twice, `*data_x(...)`.
4. Four rounds on the best draft of each function that is still wrong: real C++ virtual calls (cppsweep.py: another
   register holds the vtable), bitfields for the shift pairs (bitfield.py), stack buffers of the right size, `a + b` as
   `b + a`, `x = x op y` as `x op= y`, two words of one object as one 8-byte struct argument (a C++ pointer to member
   passed by value: the biggest family of GTA Chinatown Wars), loads put back where they are used, arguments the caller
   passes on although the callee does not read them.
--near: only step 4, on the near ones of the last run. --broken: only those that never compiled.
One function per family of twins is worked on: run famport.py after it.
Exact ones: build/hunt/versionsweep/found_abi[_ov].json, for sweepcommit.py. Near ones: build/hunt/abi_near[_ov].json.
Why (GTA Chinatown Wars, 2026-12-24): infer_signatures.py only reads ARM functions, so Thumb games had no context.
"""
import argparse, collections, difflib, json, random, re, struct, subprocess, sys, tempfile, time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import versionsweep as vs  # noqa: E402
from cppvcall import balanced, split_args  # noqa: E402
am, pc = vs.am, vs.pc
_c_flags = pc.BASE_FLAGS
import cppsweep as cs  # noqa: E402  (it switches the flags to C++ when imported)
CPP_FLAGS, pc.BASE_FLAGS = pc.BASE_FLAGS, _c_flags
cs.ALL, cs.DIV = True, ['_s32_div_f', '_u32_div_f']
HUNT = am.ROOT / 'build' / 'hunt'
REG = re.compile(r'\b(r\d+|ip|lr|sp|pc)\b')
COND = {'beq', 'bne', 'bhs', 'bcs', 'blo', 'bcc', 'bmi', 'bpl', 'bvs', 'bvc', 'bhi', 'bls', 'bge', 'blt', 'bgt', 'ble'}
CC = re.compile(r'^(.+?)(eq|ne|hs|cs|lo|cc|mi|pl|vs|vc|hi|ls|ge|lt|gt|le)$')
A = {'r0': 1, 'r1': 2, 'r2': 4, 'r3': 8}
MEM = re.compile(r'^(ldr|ldrb|ldrsb|ldrh|ldrsh|str|strb|strh)$')


def regs(text):
    m = 0
    for a, b in re.findall(r'\br(\d+)(?:\s*-\s*r(\d+))?', text):
        for k in range(int(a), int(b or a) + 1):
            m |= 1 << k if k < 4 else 0
    return m


def parse(body, tests=None):
    """-> [(use, def, successors, callee or None, is_return)] of the instructions; r0-r3 as bits.
    tests: gets the places of the cmp instructions."""
    ins, labels = [], {}
    for l in body.split('\n')[1:]:
        l = l.split(';')[0].strip()
        m = re.match(r'^(\.\w+|\w+):\s*(.*)$', l)
        if m:
            labels[m[1]] = len(ins)
            l = m[2]
        if not l or l.startswith('.') or '_func_' in l:
            continue
        w = l.split(None, 1)
        ins.append((w[0], w[1] if len(w) > 1 else ''))
    out, n = [], len(ins)
    for i, (op, arg) in enumerate(ins):
        use = de = 0
        succ, callee, ret = [i + 1] if i + 1 < n else [], None, False
        ops = arg.split(',', 1)
        c = CC.match(op) if op not in COND and op not in ('movs', 'lsls', 'muls', 'bls', 'teq', 'mls', 'smlals', 'umlals', 'bics') else None
        partial = bool(c) and op not in ('bl', 'svc')
        if c:
            op = c[1]
        if op in COND or op == 'b':
            t = labels.get(arg.strip())
            if t is None:  # a tail call
                callee, ret = arg.strip(), True
                succ = succ if op != 'b' else []
            else:
                succ = ([] if op == 'b' and not partial else succ) + [t]
        elif op in ('bl', 'blx') and not REG.fullmatch(arg.strip()):
            callee, de = arg.strip(), 15
        elif op == 'blx':
            use, de = regs(arg) | 1, 15  # a virtual call: at least `this`
        elif op == 'bx':
            use, ret, succ = regs(arg), True, []
        elif op in ('push', 'stmdb', 'stmfd') and (op == 'push' or 'sp!' in arg):
            r = regs(arg)
            use = r if r & 7 else 0  # {r3, lr}: r3 only pads the stack
        elif op in ('pop', 'ldm', 'ldmia', 'ldmfd') and (op == 'pop' or 'sp!' in arg):
            de = regs(arg)
            if re.search(r'\bpc\b', arg):
                ret, succ = True, succ if partial else []
        elif op.startswith('ldm'):
            use, de = regs(ops[0]), regs(ops[1])
        elif op.startswith(('str', 'stm', 'cmp', 'cmn', 'tst', 'teq')):
            use = regs(arg)
        elif op.startswith('ldr'):
            use, de = regs(ops[1]) if '[' in arg else 0, regs(ops[0])
        else:
            de, use = regs(ops[0]), regs(ops[1]) if len(ops) > 1 else 0
            if arg.count(',') == 1 and not op.startswith(('mov', 'mvn', 'rsb', 'neg', 'adr', 'clz', 'sxt', 'uxt')):
                use |= de
            if ops[0].strip() == 'pc':  # a jump table
                succ = sorted(set(labels.values()))
        if tests is not None and (op == 'cmp' or op == 'str' and '[sp' in arg):  # a small constant can be both an argument and a stack one
            tests.add(i)
        out.append((use, 0 if partial else de, [s for s in succ if s < n], callee, ret))
    return out


def live(code, arity, returns_r0):
    """-> (r0-r3 live at the entry, {callee: r0 used after the call})"""
    n = len(code)
    inn = [0] * (n + 1)
    changed, rounds = True, 0
    while changed and rounds < 40:
        changed, rounds = False, rounds + 1
        for i in range(n - 1, -1, -1):
            use, de, succ, callee, ret = code[i]
            o = 0
            for s in succ:
                o |= inn[s]
            if ret and returns_r0 and callee is None:
                o |= 1
            if callee is not None:
                use |= (1 << min(arity.get(callee, 0), 4)) - 1
            v = use | (o & ~de)
            if v != inn[i]:
                inn[i], changed = v, True
    used = {}
    for i, (use, de, succ, callee, ret) in enumerate(code):
        if callee is not None:
            o = 0
            for s in succ:
                o |= inn[s]
            used[callee] = used.get(callee, False) or bool(o & 1) or (ret and returns_r0)
    return inn[0] if n else 0, used


def passed(code, tests=()):
    """{callee: arguments some call site of this function sets up}. A value tested in r1-r3 (`ldr r1; cmp r1, #0; beq`)
    is an argument of the call after the test: a value that is only tested goes to r0."""
    targets, ev = {s for i, c in enumerate(code) for s in c[2] if s != i + 1}, {}
    fresh = 0  # r0-r3 written in this block and not read yet
    for i, (use, de, succ, callee, ret) in enumerate(code):
        if i in targets:
            fresh = 0
        if callee is not None:
            if fresh:
                ev[callee] = max(ev.get(callee, 0), fresh.bit_length())
            fresh = 0
            continue
        if de == 15:  # a call through a register
            fresh = 0
            continue
        fresh = fresh & ~(use & 1 if i in tests else use) | de
        if tests and len(succ) == 2 and succ[0] == i + 1:
            fresh &= 14
        elif len(succ) != 1 or succ[0] != i + 1:
            fresh = 0
    return ev


def _parse(x):
    tests = set()
    code = parse(x[1], tests)
    return x[0], (code, passed(code), passed(code, tests))


def abi(asm, jobs, fresh):
    path = HUNT / 'abi.json'
    if path.exists() and not fresh:
        d = json.loads(path.read_text(encoding='utf-8'))
        return d['arity'], d['returns'], d.get('maybe', {})
    with Pool(jobs) as p:
        both = dict(p.imap_unordered(_parse, asm.items(), chunksize=200))
    code = {n: x[0] for n, x in both.items()}
    arity, returns = {n: 0 for n in code}, dict.fromkeys(code, False)
    for _, ev, _ in both.values():
        for c, k in ev.items():
            if c in arity:
                arity[c] = max(arity[c], k)
    callers = collections.defaultdict(set)
    for n, c in code.items():
        for x in c:
            if x[3] is not None:
                callers[x[3]].add(n)
    todo, rounds = set(code), 0
    while todo and rounds < 12:
        rounds, nxt = rounds + 1, set()
        for n in todo:
            l, used = live(code[n], arity, returns[n])
            k = l.bit_length()
            if k > arity[n]:
                arity[n] = k
                nxt |= callers[n]
            for c, u in used.items():
                if u and not returns.get(c, True):
                    returns[c] = True
                    nxt.add(c)
        todo = nxt & set(code)
    HUNT.mkdir(parents=True, exist_ok=True)
    maybe = {}
    for _, _, ev in both.values():
        for c, k in ev.items():
            if k > arity.get(c, 4):
                maybe[c] = max(k, maybe.get(c, 0))
    path.write_text(json.dumps({'arity': arity, 'returns': returns, 'maybe': maybe}), encoding='utf-8')
    return arity, returns, maybe


def masked(code, addr):
    """Halfwords of Thumb code; calls and literal pools are blank."""
    w = list(struct.unpack(f'<{len(code) // 2}H', code[:len(code) & ~1]))
    for i, x in enumerate(w):
        if x is not None and x & 0xF800 == 0x4800:
            o = (((addr + i * 2 + 4) & ~3) + (x & 0xFF) * 4 - addr) // 2
            for k in (o, o + 1):
                if i < k < len(w):
                    w[k] = None
    return [-1 if x is None else 0xF000 if x & 0xF800 in (0xF000, 0xF800, 0xE800) else x for x in w]


def shape(w):
    """A Thumb halfword without its registers and branch offset, the immediate stays."""
    for lim, mask in ((0x1800, 0xFFC0), (0x1C00, 0xFE00), (0x2000, 0xFFC0), (0x4000, 0xF8FF), (0x4400, 0xFFC0), (0x4800, 0xFF00),
                      (0x5000, 0xF800), (0x6000, 0xFE00), (0x9000, 0xFFC0), (0xB000, 0xF8FF), (0xC000, 0xFFFF), (0xD000, 0xF800), (0xE000, 0xFF00)):
        if w < lim:
            return w & mask
    return w & 0xF800


def distance(t, c, addr):
    a, b = masked(t, addr), masked(c, addr)
    if a == b:
        return vs.wrong_constants(t, c, addr)
    lost = lambda x, y: max(len(x), len(y)) - sum(m.size for m in difflib.SequenceMatcher(None, x, y, False).get_matching_blocks())  # noqa: E731
    return 1 + lost(a, b) + 4 * lost([shape(x) for x in a], [shape(x) for x in b])


def judge_part(job):
    items, prof, flags, targets = job
    pc.BASE_FLAGS, vs.DISTANCE = flags, distance
    vs.TARGET.update(targets)
    try:
        return vs.compile_part((items, prof))
    finally:
        pc.BASE_FLAGS = _c_flags


ABI = None  # (arity, returns, types header, {function: arguments it may have too}), in every worker


def init(data):
    global ABI
    ABI = data


def proto(name, ret=None, more=False):
    arity, returns, _, maybe = ABI
    r = returns[name] if ret is None else ret
    return f'{"M2C_UNK" if r else "void"} {name}({", ".join(["M2C_UNK"] * (maybe.get(name, arity[name]) if more else arity[name])) or "void"});'


def this_fix(src):
    """`M2C_FIELD(*obj, T (**)(...), off)(...)` without its object -> `(obj, ...)`; any argument count in the type."""
    i = 0
    while (m := re.compile(r'M2C_FIELD\(').search(src, i)):
        i = m.end()
        e = balanced(src, m.end() - 1)
        if e < 0 or src[e:e + 1] != '(':
            continue
        a = split_args(src[m.end():e - 1])
        f = re.match(r'^(.*?)\s*\(\*\*\)\(', a[1]) if len(a) == 3 else None
        ce = balanced(src, e)
        if not f or ce < 0:
            continue
        args, b = split_args(src[e + 1:ce - 1]), a[0]
        if b.startswith('*'):
            this = b[1:]
        elif b.startswith('M2C_FIELD(') and balanced(b, 9) == len(b) and len(q := split_args(b[10:-1])) == 3:
            this = q[0]
        else:
            this = None
        args = [x for x in args if x.strip()]
        if this and this not in args[:1]:
            args.insert(0, this)
        src = f'{src[:m.end()]}{a[0]}, {f[1]} (**)(), {a[2]})({", ".join(args)}){src[ce:]}'
    return src


def widths(asm):
    """C types of the [rX, rY] accesses, in order of appearance."""
    t = {'ldr': 's32', 'ldrb': 'u8', 'ldrsb': 's8', 'ldrh': 'u16', 'ldrsh': 's16', 'str': 's32', 'strb': 's8', 'strh': 's16'}
    return list(dict.fromkeys(t[m[1]] for m in re.finditer(r'^\s+(ldrs?[bh]?|str[bh]?) \w+, \[\w+, r\d+\]', asm, re.M) if m[1] in t))


def slot0(src, temp=False):
    """The virtual call of the first slot, on an object inside another one or returned by a call: m2c writes
    `*M2C_FIELD(p, T (***)(), off)(...)` and `**(T (***)()) f(...)()`, which do not compile, without the object. temp: the address of the inner object in a variable."""
    i = 0
    while (m := re.compile(r'(?<![\w)*(])(?<!\(\*)\*M2C_FIELD\(').search(src, i)):
        i = m.end()
        e = balanced(src, m.end() - 1)
        a = split_args(src[m.end():e - 1]) if e > 0 else []
        if len(a) != 3 or not a[1].endswith('(***)()') or src[e:e + 1] != '(' or (ce := balanced(src, e)) < 0:
            continue
        args = src[e + 1:ce - 1].strip()
        this = f'(s8 *) {a[0]} + {a[2]}' if a[2] != '0' else a[0]
        if temp and a[2] != '0' and re.search(r'\n\s+(?:\w+ = |return )?$', src[:m.start()]):
            src = f'{src[:m.start()]}**({a[1]}) ({this})({args}){src[ce:]}'
            continue
        src = f'{src[:m.start()]}(*M2C_FIELD({", ".join(a)}))({this}{", " + args if args else ""}){src[ce:]}'
    out, k = [], 0
    for l in src.split('\n'):
        m = re.match(r'^(\s+)((?:[\w ]+ = |return )?)\*\*\(([\w ]+?) \(\*\*\*\)\(\)\) (.+)$', l)
        e = l.rfind('(') if m and l.endswith(');') else -1
        while e > 0 and balanced(l, e) != len(l) - 1:
            e = l.rfind('(', 0, e)
        if e > m.start(4) if m else False:
            obj, args = l[m.start(4):e], l[e + 1:-2].strip()
            if re.fullmatch(r'\w+', obj):
                l = f'{m[1]}{m[2]}(**({m[3]} (***)()) {obj})({obj}{", " + args if args else ""});'
            else:  # the object is used twice: a block with its own variable
                k += 1
                l = (f'{m[1]}{{\n{m[1]}    s32 *obj = (s32 *) {obj};\n{m[1]}    {m[2]}(**({m[3]} (***)()) obj)(obj{", " + args if args else ""});\n{m[1]}}}')
        out.append(l)
    return '\n'.join(out)


def sums(src, t):
    """`*(a + (b * c))` without a pointer type, parentheses inside: typed_deref only sees the flat ones."""
    i = 0
    while (m := re.compile(r'(?<![\w)*])\*\(').search(src, i)):
        i, e = m.end(), balanced(src, m.end() - 1)
        g = src[m.end():e - 1] if e > 0 else ''
        if re.match(r'\(*\s*[\w ]+\*+\)', g) or re.match(r'[\w ]+\(?\*', g) or '\n' in g:
            continue
        d = 0
        for c in range(len(g)):
            d += (g[c] in '([') - (g[c] in ')]')
            if not d and g[c:c + 3] == ' + ':
                src = f'{src[:m.start()]}*({t} *) ((s8 *) {src[m.end():]}'
                break
    return src


def plain(src):
    """What mwccarm refuses: a number compared with a pointer, `sp` itself, `&sp0[0]` of a single word."""
    src = re.sub(r'([!=]= )NULL\b', r'\g<1>0', src)
    src = re.sub(r'([!=]= )(&\w+)', r'\1(s32) \2', src)
    if re.search(r'\(s32\) sp\b', src):
        src = re.sub(r'\(s32\) sp\b', '(s32) &sp0', src)
        if not re.search(r'^    [\w ]+\**\s*\(?\**sp0\b', src, re.M):
            src = src.replace(') {\n', ') {\n    s32 sp0;\n', 1)
    single = set(re.findall(r'^    [\w ]+?[ *]+(sp[0-9A-F]+);', src, re.M))
    src = re.sub(r'&(sp[0-9A-F]+)\[0\]', lambda m: f'&{m[1]}' if m[1] in single else m[0], src)
    src = re.sub(r'(?<![\w)*] )(?<![\w)*])\*\*(\w+)\(\)', r'(**(s32 (***)()) \1)(\1)', src)
    return re.sub(r'(?<![\w)*] )(?<![\w)*])\*(\w+)\(\)', r'(*(s32 (**)()) \1)()', src)


def flat(src):
    """void * variables as numbers: the accesses cast them anyway."""
    return re.sub(r'\bvoid \*(?=(?:arg\d+|temp_\w+|var_\w+|sp\w+)[;,)])', 's32 ', src)


def stack_args(src, name, asm):
    """`M2C_FIELD(&sp8, u8 *, 0x18)` above the frame: a small fifth, sixth... argument, which m2c does not know."""
    f, q = re.search(r'^\s+sub sp, sp, #(\w+)', asm, re.M), re.search(r'^\s+push \{([^}]*)\}', asm, re.M)
    if not q or len(re.findall(r'^\s+sub sp, sp, #', asm, re.M)) > 1:
        return src
    saved = sum(int(m[2] or m[1]) - int(m[1]) + 1 for m in re.finditer(r'r(\d+)(?:-r(\d+))?', q[1])) + ('lr' in q[1])
    top, types = (int(f[1], 0) if f else 0) + 4 * saved, {}

    def arg(m):
        o = int(m[1], 16) + int(m[3], 0)
        if o < top or o % 4 or o > top + 48:
            return m[0]
        types[4 + (o - top) // 4] = m[2]
        return f'arg{4 + (o - top) // 4}'
    new = re.sub(r'M2C_FIELD\(&(?:unk)?sp([0-9A-F]+), (\w+) \*, (\w+)\)', arg, src)
    m = re.search(rf'^(.*\b{name}\()([^)]*)(\) \{{)$', new, re.M)
    if not types or not m:
        return src
    par = [] if m[2].strip() in ('', 'void') else m[2].split(', ')
    for k in range(len(par), max(types) + 1):
        par.append(f's32 arg{k}')
    for k, t in types.items():
        if t in SIZE:
            par[k] = f'{t} arg{k}'
    new = f'{new[:m.start()]}{m[1]}{", ".join(par)}{m[3]}{new[m.end():]}'
    for v in re.findall(r'^    [\w ]+?\**\s*((?:unk)?sp[0-9A-F]+);$', new, re.M):
        if len(re.findall(rf'\b{v}\b', new)) == 1:
            new = re.sub(rf'^    [\w ]+?\**\s*{v};\n', '', new, flags=re.M)
    return re.sub(r'/\* extra\? \*/ ', '', new)


def repair(src, temp=False):
    seen, out = set(), []
    for l in src.split('\n'):
        m = re.match(r'^    [\w ]+?\**\s*(?:\(\*+)?\b(sp[0-9A-F]+)(?:\[\w+\])?(?:\)\([^;]*\))?;', l)
        if m and m[1] in seen:
            continue
        if m:
            seen.add(m[1])
        out.append(l)
    src = plain(slot0('\n'.join(out), temp))
    src = re.sub(r'\n\s*default:[^\n]*(?=\n\s*\})', '', src)
    return re.sub(r'(?<![\w)] )\*(data_\w+)\(', r'(*(s32 (**)()) &\1)(', src)


def typed_deref(src, t):
    """`*(a + b)` -> `*(t *) ((s8 *) a + b)`: m2c leaves out the type it does not know."""
    i = 0
    while (m := re.compile(r'(?<![\w)])\*\((?=[^)]* [+-] )').search(src, i)):
        i = m.end()
        if re.match(r'[us](?:8|16|32) \*|void \*|M2C_UNK \*', src[m.end():]) or balanced(src, m.end() - 1) < 0:
            continue
        src = f'{src[:m.start()]}*({t} *) ((s8 *) {src[m.end():]}'
    return src


def m2c(name, asm, ctx):
    with tempfile.TemporaryDirectory() as t:
        p, c = Path(t) / 'f.s', Path(t) / 'c.c'
        p.write_text(asm + '\n')
        c.write_text(ABI[2] + '\n'.join(ctx) + '\n')
        r = am.m2c_run([sys.executable, str(am.M2C), '-t', 'arm-mwcc-c', '--valid-syntax', '--no-cache', '--context', str(c), str(p)])
    if r.returncode or 'M2C_ERROR' in r.stdout:
        return None
    src = '#include "m2c.h"\n\n' + am.fix_byte_offsets(am.restore_leading_args(r.stdout, name))
    declared = set(re.findall(r'^\w[\w ]*?[ *]+(\w+)\([^;{\n]*\);', src, re.M))
    used = [x for x in ctx if (n := re.search(r'(\w+)\(', x)[1]) != name and n not in declared and re.search(rf'\b{n}\b', src)]
    # old-style declarations: m2c may still give a pointer where the context says M2C_UNK
    head = ''.join(f'{"s32" if x.startswith("M2C") else "void"} {re.search(r"(\w+)\(", x)[1]}();\n' for x in used)
    return am.compile_fixes(src.replace('\n\n', '\n\n' + head, 1))


def variants(job):
    f, asm, base = job
    name, (arity, returns, _, maybe) = f[0], ABI
    callees = [c for c in dict.fromkeys(re.findall(r'^\s+(?:blx?|b\w*)\s+([A-Za-z_]\w+)\s*$', asm, re.M)) if c in arity and c != name]
    ctx, out = [proto(c) for c in callees], []
    try:
        for own in ([], [proto(name, True)], [proto(name, False)]):
            s = m2c(name, asm, ctx + own)
            if s:
                out.append(s)
        if any(c in maybe for c in callees):
            for own in ([], [proto(name, True)]):
                s = m2c(name, asm, [proto(c, None, True) for c in callees] + own)
                if s:
                    out.append(s)
    except Exception as e:  # noqa: BLE001 - one odd function must not end the run
        print('draft', name, repr(e)[:200], flush=True)
    if base:
        out.append(base)
    res = []
    for s in out:
        s = stack_args(s, name, asm)
        s1, s2 = repair(s), repair(s, True)
        for s in dict.fromkeys((s1, s2, flat(s1))):
            for k in (s, this_fix(s)):
                ts = widths(asm) if re.search(r'(?<![\w)])\*\(', k) else []
                res += [k] + [f(k, t) for t in ts[:3] for f in (typed_deref, sums)]
    return [(name, f[1], f[2], s) for s in dict.fromkeys(res)]


def swaps(src):
    """Each `(a + b)` as `(b + a)`, one at a time, then all of them."""
    out, i, spots = [], src.find(') {\n'), []
    while (m := re.compile(r'\(').search(src, i)):
        i = m.end()
        e = balanced(src, m.start())
        g, depth, plus = src[m.end():e - 1] if e > 0 else '', 0, []
        if '\n' in g or len(g) > 200:
            continue
        for k, c in enumerate(g):
            depth += (c in '([') - (c in ')]')
            if not depth and g[k:k + 3] == ' + ':
                plus.append(k)
            elif not depth and (c in ',?|&=<>^' or g[k:k + 3] == ' - '):
                plus = []
                break
        if len(plus) == 1:
            spots.append((m.end(), e - 1, f'{g[plus[0] + 3:]} + {g[:plus[0]]}'))
    for a, b, new in spots[:6]:
        out.append(src[:a] + new + src[b:])
    return out


def decl_orders(src):
    """The locals in other orders (the order decides registers and stack places): backwards, then each one first / last."""
    m = re.search(r'\) \{\n((?:    [\w ]+?[ *]+\w+(?:\[\w+\])*;\n){2,})', src)
    if not m:
        return []
    d = m[1].splitlines(True)
    local = [i for i in range(len(d) - 1) if re.search(r'\b(?:var|temp)_', d[i]) and re.search(r'\b(?:var|temp)_', d[i + 1])]
    first = {l: src.find(f' {re.search(r"(\w+)(?:\[|;)", l)[1]} = ', m.end()) for l in d}
    reg = lambda l: k[1] if (k := re.search(r'\b(?:var|temp)_(r\d+)', l)) else ''  # noqa: E731
    rest = [l for l in d if not reg(l)]
    named = [l for l in d if reg(l)]
    whole = [rest + sorted(named, key=first.get), rest + sorted(named, key=first.get, reverse=True),
             rest + sorted(named, key=reg), rest + sorted(named, key=reg, reverse=True)] if len(named) > 2 else []
    new = whole + [d[:i] + [d[i + 1], d[i]] + d[i + 2:] for i in local[:10]] + [d[::-1]] + [[l] + d[:i] + d[i + 1:] for i, l in enumerate(d) if i][:6] + [d[:i] + d[i + 1:] + [l] for i, l in enumerate(d[:-1])][:6]
    return [src[:m.start(1)] + ''.join(x) + src[m.end(1):] for x in new]


def bit_swaps(src):
    """`a | b` as `b | a`, `a & 1` as `1 & a`, one line at a time."""
    out, lines = [], src.split('\n')
    for i, l in enumerate(lines):
        m = re.match(r'^(\s+(?:return |[^=]+ = (?:\(\w+\) )?))\(?(.+?)\)?;$', l)
        for op in (' | ', ' & '):
            if m and m[2].count(op) == 1:
                a, b = m[2].split(op)
                if a.count('(') == a.count(')') and b.count('(') == b.count(')'):
                    out.append('\n'.join(lines[:i] + [f'{m[1]}({b}{op}{a});'] + lines[i + 1:]))
    return out[:6]


def bitfields(src, name):
    """Shift pairs -> bitfield members; a local that only holds the word they read is put back in the pairs."""
    import bitfield
    for m in re.finditer(r'^    +(\w+) = (M2C_FIELD\([^;\n]*, [su]32 \*, \w+\));\n', src, re.M):
        v, uses = m[1], len(re.findall(rf'\b{m[1]}\b', src)) - 2  # minus the declaration and this line
        if uses > 0 and len(re.findall(rf'\({v} << \w+\) >> ', src)) == uses:
            new = src.replace(m[0], '', 1)
            src = re.sub(rf'^    [\w ]+?\**\s*{v};\n', '', new, flags=re.M)
            src = re.sub(rf'\({v} <<', lambda _: f'({m[2]} <<', src)
            break
    return [v for _, v in bitfield.variants(src, name)]


PAIR = 'typedef struct { s32 a; s32 b; } PAIR8;'


def pairs(src):
    """`f(.., M2C_FIELD(P, s32 *, N), M2C_FIELD(P, s32 *, N + 4))` -> `f(.., *(PAIR8 *) ((s8 *) P + N))`."""
    i, hit = 0, False
    while (m := re.compile(r'M2C_FIELD\(').search(src, i)):
        i = m.end()
        e = balanced(src, m.end() - 1)
        if e < 0 or not src.startswith(', M2C_FIELD(', e):
            continue
        e2 = balanced(src, e + 11)
        a, b = split_args(src[m.end():e - 1]), split_args(src[e + 12:e2 - 1])
        if len(a) == 3 and len(b) == 3 and a[0] == b[0] and int(b[2], 0) == int(a[2], 0) + 4 and '(' not in a[1] + b[1]:
            at = f'(s8 *) ({a[0]}) + {a[2]}' if int(a[2], 0) else a[0]
            rest = src[e2:]  # the pointer after the ldm, taken for one more argument
            if x := re.match(rf', (?:\(\w+ \**\) )?\(?(?:\(s8 \*\) )?{re.escape(a[0])} \+ (0x\w+|\d+)\)?(?=[,)])', rest):
                if int(x[1], 0) == int(a[2], 0) + 8:
                    rest = rest[x.end():]
            src, hit = f'{src[:m.start()]}*(PAIR8 *) ({at}){rest}', True
    return src.replace('\n\n', f'\n\n{PAIR}\n', 1) if hit else None


def inline_loads(src):
    """Each local set once from memory -> the load at each use, one local at a time, then all."""
    out, every = [], src
    for m in re.finditer(r'^ +((?:temp|var)_\w+) = ((?:\([\w ]+\**\) )?(?:M2C_FIELD\([^;\n]*\)|\*\w+));\n', src, re.M):
        v = m[1]
        if len(re.findall(rf'\b{v} [-+*/|&^]?=[^=]', src)) != 1 or re.search(rf'&{v}\b', src):
            continue

        def put(t):
            t = t.replace(m[0], '', 1)
            t = re.sub(rf'^    [\w ]+?\**\s*\b{v};\n', '', t, flags=re.M)
            return re.sub(rf'\b{v}\b', lambda _: m[2] if m[2].startswith('M2C') else f'({m[2]})', t)
        out.append(put(src))
        every = put(every)
    return out[:4] + ([every] if len(out) > 1 else [])


def more_args(src, name):
    """Calls that pass on the next parameters of the function, which the callee does not read."""
    h = re.search(rf'^([\w ]+\**\s*{name})\((.*?)\) \{{', src, re.M)
    if not h:
        return []
    par, out = [] if h[2].strip() in ('', 'void') else split_args(h[2]), []
    if any(not re.search(rf'\barg{i}$', x) for i, x in enumerate(par)):
        return []
    calls = [m for m in re.compile(r'\b(?:func_\w+|\)\)?)\(').finditer(src, h.end())][:4]
    for m in calls:
        e = balanced(src, m.end() - 1)
        a = [x for x in split_args(src[m.end():e - 1]) if x]
        for n in range(len(a) + 1, 5):
            args, top = a + [f'arg{k}' for k in range(len(a), n)], max(len(par), n)
            body = src[h.end():m.end()] + ', '.join(args) + src[e - 1:]
            sig = par + [f's32 arg{k}' for k in range(len(par), top)]
            out.append(f'{src[:h.start()]}{h[1]}({", ".join(sig)}) {{{body}')
    return out


SIZE = {'s8': 1, 'u8': 1, 's16': 2, 'u16': 2, 's32': 4, 'u32': 4}


def arrays(src):
    """`M2C_FIELD((A + (I * 2)), u16 *, 0x6DA)` -> an array member at 0x6DA of A, indexed by I (and with A, I swapped)."""
    out = []
    for flip in (False, True):
        t, i, n = src, 0, 0
        while (m := re.compile(r'M2C_FIELD\(\((?!\()').search(t, i)):
            i = m.end()
            e = balanced(t, m.start() + 9)
            a = split_args(t[m.start() + 10:e - 1]) if e > 0 else []
            if len(a) != 3 or not (y := re.fullmatch(r'(\w+) \*', a[1])) or y[1] not in SIZE or balanced(a[0], 0) != len(a[0]):
                continue
            g, depth, plus = a[0][1:-1], 0, []
            for k, c in enumerate(g):
                depth += (c in '([') - (c in ')]')
                if not depth and g[k:k + 3] == ' + ':
                    plus.append(k)
            if len(plus) != 1:
                continue
            x, z = g[:plus[0]], g[plus[0] + 3:]
            if flip:
                x, z = z, x
            if SIZE[y[1]] > 1:
                q = re.fullmatch(r'\((.+) \* (\w+)\)', z)
                if not q or not re.fullmatch(r'0x\w+|\d+', q[2]) or int(q[2], 0) != SIZE[y[1]]:
                    continue
                z = q[1]
            pad = f'u8 p[{a[2]}]; ' if int(a[2], 0) else ''
            t, n = f'{t[:m.start()]}((struct {{ {pad}{y[1]} v[1]; }} *) ({x}))->v[{z}]{t[e:]}', n + 1
        if n:
            out.append(t)
    return out


def byte_steps(src):
    """m2c counts bytes in `p + 0x38` even when p has a type: `(s8 *) p + 0x38`, `p += 2` too."""
    t = src
    for m in re.finditer(r'(?:^    |[(,] ?)((?:M2C_UNK|void|[su](?:8|16|32)) \*+)(\w+)(?=;|,|\) \{)', src, re.M):
        ty, v = m[1], m[2]
        if ty in ('s8 *', 'u8 *', 'void *') or v == 'data':
            continue
        t = re.sub(rf'(?<![\w&*.)] )(?<![\w&*.)]){v} \+ (?=0x|\d|\()', f'(s8 *) {v} + ', t)
        t = re.sub(rf'^( +){v} \+= (\w+);', rf'\1{v} = ({ty}) ((s8 *) {v} + \2);', t, flags=re.M)
    return [t] if t != src else []


def byte_pointers(src):
    """A pointer that walks by bytes (`p += 0xC`): an s8 * variable, with the type where it is read."""
    t = src
    for v in dict.fromkeys(re.findall(r'^ +(\w+) \+= \w+;', src, re.M)):
        m = re.search(rf'^    ((?:M2C_UNK|void|[su](?:8|16|32)) \*+){v};$', t, re.M)
        f = re.search(rf'^    (\w+ )\((\*+){v}\)\(\);$', t, re.M)
        if m and m[1] not in ('s8 *', 'void *'):
            ty = m[1].replace('M2C_UNK', 's32')
            t = re.sub(rf'(?<![\w)*] )(?<![\w)*])\*{v}\b', f'*({ty}) {v}', t.replace(m[0], f'    s8 *{v};'))
        elif f:
            t = re.sub(rf'(?<![\w)*])(\*+){v}\b', rf'\1({f[1]}({f[2]})()) {v}', t.replace(f[0], '    \0')).replace('\0', f's8 *{v};')
        else:
            continue
        t = re.sub(rf'^( +){v} = (?!\(s8 \*\))(.+);$', rf'\1{v} = (s8 *) (\2);', t, flags=re.M)
    return t


def first_test(src):
    """`if (n > 0U) { loop while (i < n) }` with i = 0 before it -> `if (i < n)`: the original `for`."""
    t = src
    for m in re.finditer(r'\((\([us]32\) )?([^()]+|M2C_FIELD\([^()]*\)) > 0U?\)', src):
        lim = re.escape(m[2])
        k = re.search(rf'((?:\([us]32\) )?((?:var|temp)_\w+)) < (?:\([us]32\) )?{lim}(?!\w)', src[m.end():])
        if k and re.search(rf'\b{k[2]} = 0;', src[:m.start()]):
            t = t.replace(m[0], f'({k[0]})', 1)
    return [t] if t != src else []


def tidy(src):
    """The layout of the permuter (bulkperm.py) as m2c's, which the rules read."""
    if not re.search(r'^  \S', src, re.M):
        return src
    src = re.sub(r'^(  )+', lambda m: m[0] * 2, src, flags=re.M)
    src = re.sub(r'(\)|\belse|\bdo)\n\s*\{\n', r'\1 {\n', src)
    src = re.sub(r'\}\n\s*(else\b|while \([^\n]*\);)', r'} \1', src)
    return re.sub(r'\n\s*\n(?=    )', '\n', src)


def stack_structs(src, frame):
    """cppsweep.stack_objects() with structs: mwcc keeps the address of an array in a register, that of a struct is
    computed again for each call (`add r0, sp, #0`), as in the games."""
    t = cs.stack_objects(src.replace('unksp', 'sp'), frame)
    for v, n in re.findall(r'^    s32 (sp[0-9A-F]+)\[(\d+)\];$', t, re.M):
        t = re.sub(rf'(?<![\w&]){v}\b(?!\[)', f'&{v}', t)
        t = t.replace(f'    s32 {v}[{n}];\n', f'    struct {{ s32 w[{n}]; }} {v};\n')
    return t


def vectors(t):
    """&sp0, &sp4, &sp8 declared one by one after stack_objects() / stack_structs(): one object of three words. Each
    place where it could be, then all of them."""
    return [x for x in dict.fromkeys([vector(t, k) for k in range(4)] + [vector(t)]) if x != t]


def vector(t, only=None):
    decl = {}
    for m in re.finditer(r'^    (?:struct \{ s32 w\[(\d+)\]; \} (sp[0-9A-F]+)|s32 (sp[0-9A-F]+)\[(\d+)\]);\n', t, re.M):
        v = m[2] or m[3]
        decl[int(v[2:], 16)] = (v, int(m[1] or m[4]), bool(m[2]), m[0])
    used, n = set(), -1
    for o in sorted(decl, reverse=True):
        two = decl[o][1] == 2 and o + 8 in decl  # &sp0 of two words, then &sp8
        if {o, o + 4, o + 8} & used or not two and (decl[o][1] != 1 or decl.get(o + 4, ('', 0))[1] != 1 or o + 8 not in decl):
            continue
        n += 1
        if only is not None and n != only:
            continue
        used |= {o, o + 4, o + 8}
        v, _, st, line = decl[o]
        t = t.replace(line, line.replace('[2]' if two else '[1]', f'[{decl[o + 8][1] + 2}]'))
        for k in (2,) if two else (1, 2):
            w = decl[o + 4 * k]
            t = t.replace(w[3], '')
            t = re.sub(rf'&{w[0]}\b' if st else rf'\b{w[0]}\b', f'&{v}.w[{k}]' if st else f'&{v}[{k}]', t)
    return t


def negated(cond):
    c = re.fullmatch(r'((?:[^()&|<>=!]|\([^()]*\)|\((?:[^()]|\([^()]*\))*\))+) (==|!=|<=|>=|<|>) ((?:[^()&|<>=!]|\([^()]*\)|\((?:[^()]|\([^()]*\))*\))+)', cond)
    inv = {'==': '!=', '!=': '==', '<=': '>', '>=': '<', '<': '>=', '>': '<='}
    return f'{c[1]} {inv[c[2]]} {c[3]}' if c else f'!({cond})'


def one_exit(src):
    """`if (c) { return R; } REST return R;` -> `if (!c) { REST } return R;` (the compiler does not share the epilogue)."""
    m = re.search(r'\n    (return[^;\n]*;)\n\}\s*$', src)
    last = m[1] if m else 'return;'
    end = m.start() + 1 if m else src.rstrip().rfind('}')
    for k in re.finditer(r'^    if \((.+)\) \{\n        ' + re.escape(last) + r'\n    \}\n', src, re.M):
        rest = src[k.end():end]
        body = ''.join('    ' + l if l.strip() else l for l in rest.splitlines(True))
        return f'{src[:k.start()]}    if ({negated(k[1])}) {{\n{body}    }}\n{src[end:]}'
    return src


def loop_returns(src):
    """`if (c) { return R; } goto loop_1;` before the last `return R;` -> `if (!c) { goto loop_1; }`"""
    m = re.search(r'\n    (return[^;\n]*;)\n\}\s*$', src)
    return re.sub(r'^( *)if \((.+)\) \{\n\s*' + re.escape(m[1] if m else 'return;') + r'\n\s*\}\n\s*goto (loop_\d+);\n',
                  lambda k: f'{k[1]}if ({negated(k[2])}) {{\n{k[1]}    goto {k[3]};\n{k[1]}}}\n', src, flags=re.M)


def do_loops(src):
    """`loop_1: ... if (c) { goto block_2; } goto loop_1; block_2:` and `... if (c) { goto loop_1; }` -> do / while."""
    for n in re.findall(r'^\s*(loop_\d+):', src, re.M):
        if len(re.findall(rf'\bgoto {n};', src)) != 1:
            continue
        a = re.search(rf'^( *){n}:\n', src, re.M)
        z = re.search(rf'^( *)if \((.+)\) \{{\n\s*goto (block_\d+);\n\s*\}}\n\s*goto {n};\n(?=[\s}}]*\3:)', src, re.M)
        y = re.search(rf'^( *)if \((.+)\) \{{\n\s*goto {n};\n\s*\}}\n', src, re.M)
        q = z or y
        if not q or q.start() < a.end():
            continue
        cond = negated(q[2]) if z else q[2]
        body = ''.join('    ' + l for l in src[a.end():q.start()].splitlines(True))
        src = f'{src[:a.start()]}{q[1]}do {{\n{body}{q[1]}}} while ({cond});\n{src[q.end():]}'
        if z and not re.search(rf'goto {z[3]};', src):
            src = re.sub(rf'^\s*{z[3]}:\n', '', src, flags=re.M)
    return src


def shared_tail(src):
    """`if (a) { ... T; return; } T; }` -> `if (a) { ... } T; }`: the compiler does not merge two equal ends, m2c splits one."""
    e = src.rstrip().rfind('\n}')
    tail = src[src.rfind('\n    }\n', 0, e) + 7:e + 1]
    if e < 0 or not tail.strip() or len(tail) > 3000:
        return src
    last = re.search(r'\n?    (return[^;\n]*;)\n$', tail)
    lines = tail.splitlines(True)
    for d in (4, 8, 12, 16):
        t = ''.join(' ' * d + l for l in lines) + ('' if last else ' ' * (d + 4) + 'return;\n')
        src = src.replace(t, '')
    return src


def normal(src, asm, frame):
    """The repairs that only pay together: byte offsets, stack objects of their real size, 8-byte structs (also when
    m2c dropped the second word because the callee does not read it: the asm loads both with one ldm)."""
    t = (byte_steps(src) or [src])[0]
    t = re.sub(r'(?<![\w*)] )(?<![\w)])&(data_\w+) \+ (?=0x|\d)', r'(s8 *) &\1 + ', t)
    out = []
    if (u := re.sub(r'(?<![\w*)] )(?<![\w)])&(data_\w+) \+ (?=\w|\()', r'(s8 *) &\1 + ', t)) != t:  # an index already in bytes
        out += [u, *([stack_structs(u, frame)] if '&sp' in u else [])]
    for half in (False, True) if re.search(r'^\s+ldm', asm, re.M) else (False,):
        u = pairs(t) or t
        if half:
            v = re.sub(r'(?<=, )M2C_FIELD\((&data_\w+), s32 \*, (0x\w+|\d+)\)(?=\)|, )',
                       lambda m: f'*(PAIR8 *) ((s8 *) {m[1]} + {m[2]})' if int(m[2], 0) else f'*(PAIR8 *) ({m[1]})', u)
            if v == u:
                continue
            u = v if PAIR in v else v.replace('\n\n', f'\n\n{PAIR}\n', 1)
        if '&sp' in u or '&unksp' in u:
            out.append(cs.stack_objects(u.replace('unksp', 'sp'), frame))
            u = stack_structs(u, frame)
            out += vectors(out[-1]) + vectors(u)
        else:
            out += vectors(u)  # a draft of an earlier run: its stack objects are there already
        out.append(u)
    return [x for x in out if x != src]


def slot0_vcalls(src):
    """The calls slot0() repaired, in the form cppsweep.vcalls() turns into real virtual calls: mwccarm then computes
    `this` first and loads the vtable from it, as the games do; in C it loads first."""
    i = 0
    while (m := re.compile(r'\(\*M2C_FIELD\(').search(src, i)):
        i = m.end()
        e = balanced(src, m.end() - 1)
        a = split_args(src[m.end():e - 1]) if e > 0 else []
        if len(a) != 3 or not a[1].endswith('(***)()') or src[e:e + 2] != ')(' or (ce := balanced(src, e + 1)) < 0:
            continue
        this = split_args(src[e + 2:ce - 1])[0]
        src = f'{src[:m.start()]}M2C_FIELD(*({this}), {a[1][:-7]}(**)(void *), 0){src[e + 1:]}'
    return re.sub(r'\(\*\*\(([\w ]+?) \(\*\*\*\)\(\)\) (\w+)\)(?=\()', r'M2C_FIELD(*\2, \1 (**)(void *), 0)', src)


def cplus(src, name, frame):
    src = slot0_vcalls(src)
    src = re.sub(r'\(\*\*\)\(\), ', '(**)(void *), ', src)  # this_fix() already put the object first
    c = cs.convert(name, src, frame)
    if not c:
        return []
    c = c.replace('(*(s32 (**)()) &', '(*(s32 (**)(...)) &')
    return [c, cs.compound(c)]


def improve(job):
    """(function, asm, source, C++?) -> [(name, size, addr, source)] of C variants, the same of C++ ones"""
    f, asm, src, cpp, spots = job
    src = re.sub(r'\n\s*/\* Duplicate return node [^\n]*', '', src)
    old, src = src, stack_args(src, f[0], asm) if not cpp else src
    m = re.search(r'^\s+sub sp, sp, #(\w+)', asm, re.M)
    frame, c, cc = int(m[1], 0) if m else 0, [], []
    for fn in (lambda: swaps(src), lambda: decl_orders(src), lambda: bit_swaps(src), lambda: inline_loads(src),
               lambda: more_args(src, f[0]), lambda: bitfields(src, f[0]) if '>>' in src else [], lambda: first_test(src)) if spots else (
               lambda: [cs.compound(src)], lambda: bitfields(src, f[0]) if '>>' in src else [], lambda: [pairs(src)],
               lambda: inline_loads(src)[-1:], lambda: arrays(src), lambda: byte_steps(src)):
        try:
            (cc if cpp else c).extend(fn())
        except Exception:  # noqa: BLE001 - a rule that trips on an odd draft gives nothing
            pass
    try:
        whole = [x for b in dict.fromkeys((src, byte_pointers(src), shared_tail(src), one_exit(src), do_loops(src), one_exit(do_loops(shared_tail(src))),
                                         do_loops(loop_returns(src)), one_exit(do_loops(loop_returns(src))))) for x in ([b] + normal(b, asm, frame))] if not cpp and not spots else []
    except Exception:  # noqa: BLE001
        whole = []
    c += whole
    for s in whole:
        try:
            c += inline_loads(s)[-1:]
        except Exception:  # noqa: BLE001
            pass
    if not cpp and not spots:
        for s in dict.fromkeys([src] + whole[:6]):
            try:
                cc += cplus(s, f[0], frame)
            except Exception:  # noqa: BLE001
                pass
    if src != old:
        c.append(src)
    pack = lambda l: [(*f, s) for s in dict.fromkeys(l) if s and s != old]
    return pack(c), pack(cc)


def draft_all(job):
    f, asm = job
    d = vs.draft(job)
    return variants((f, asm, d[3] if d else None))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--overlays', action='store_true')
    ap.add_argument('--arm', action='store_true', help='ARM functions (default: Thumb)')
    ap.add_argument('--drafts', type=int, default=0, help='only this many random functions')
    ap.add_argument('--size', type=int, default=1600)
    ap.add_argument('--prof', default='2.0/sp1p6 -thumb')
    ap.add_argument('--fresh', action='store_true', help='infer the signatures again')
    ap.add_argument('--near', action='store_true', help='only step 4, from abi_near[_ov].json')
    ap.add_argument('--broken', action='store_true', help='only the functions without a draft that compiles')
    ap.add_argument('-j', type=int, default=8)
    a = ap.parse_args()
    vs.THUMB = not a.arm
    t0, tag = time.time(), '_ov' if a.overlays else ''
    prof = tuple((a.prof + ' ').split(' ', 1))
    prof = (prof[0], prof[1].strip())
    cand = vs.overlay_candidates() if a.overlays else vs.candidates()
    done = set()
    for r in vs.OUT.glob('found*.json'):
        done |= {x[0] for x in json.loads(r.read_text(encoding='utf-8'))}
    cand = [f for f in cand if 2 <= f[1] <= a.size and f[0] not in done]
    if a.drafts and len(cand) > a.drafts:
        cand = random.Random(3).sample(cand, a.drafts)
    asm = {}
    for p in sorted(am.ASM_DIR.glob('*.s')):
        for m in re.finditer(r'^(\S+): .*?^\s+(?:arm|thumb)_func_end \1$', p.read_text(encoding='utf-8'), re.S | re.M):
            asm.setdefault(m[1], m[0])
    arity, returns, maybe = abi(asm, a.j, a.fresh)
    print(f'{len(arity)} signatures, {time.time() - t0:.0f}s; arguments {sorted(collections.Counter(arity.values()).items())}, '
          f'{sum(returns.values())} return a value', flush=True)
    pre = subprocess.run(['gcc', '-E', '-P', '-I', str(am.ROOT / 'include'), '-x', 'c', str(am.ROOT / 'include' / 'm2c.h')],
                         capture_output=True, text=True, check=True).stdout
    best, tried, found = {}, 0, {}
    near = HUNT / f'abi_near{tag}.json'
    if near.exists() and not a.drafts:  # the best of the runs before, to start from
        keep = {f[0] for f in cand}
        best = {x[0]: (*x[1:4], tidy(x[4]), *x[5:]) for x in json.loads(near.read_text(encoding='utf-8')) if x[0] in keep and x[1] < 99999}
    if a.near:
        cand = [f for f in cand if f[0] in best]
    if not a.drafts:  # one function per family: famport.py does its twins
        import famport
        open_, rep = {f[0] for f in cand}, set()
        for v in famport.families().values():
            if (w := [x[0] for x in v if x[0] in open_]):
                rep.add(next((n for n in w if n in best and not best[n][4]), w[0]))
        cand = [f for f in cand if f[0] in rep]
        best = {n: (99998, *b[1:]) if n in rep else b for n, b in best.items()}  # judged again, the measure may have changed
    if a.broken:
        cand = [f for f in cand if f[0] not in best]
    old = best if a.broken else {}
    best = {} if a.broken else best
    jobs = [(f, asm[f[0]]) for f in cand if f[0] in asm and not am.ASM_ONLY.search(asm[f[0]])]
    del asm

    top = collections.defaultdict(dict)  # the different codes seen: a better shape may first look worse

    def judge(items, cpp=False):
        pr = (prof[0], f'{prof[1]} {cs.CPP}') if cpp else prof
        parts = [items[i:i + 100] for i in range(0, len(items), 100)]
        parts = [(x, pr, CPP_FLAGS if cpp else _c_flags, {n: vs.TARGET[n] for n in {i[0] for i in x} if n in vs.TARGET}) for x in parts]
        for it, (bad, code) in zip(items, (y for x in p.imap(judge_part, parts) for y in x)):
            b = 99999 if bad is None else bad
            if bad:
                top[it[0]].setdefault(code, (b, it[3], cpp))
            if b < best.get(it[0], (100000,))[0]:
                best[it[0]] = (b, it[1], it[2], it[3], cpp)

    with Pool(a.j, initializer=init, initargs=((arity, returns, pre, maybe),)) as p:
        if not a.drafts:
            for cpp in (False, True):
                seeds = [(n, *b[1:4]) for n, b in best.items() if b[4] == cpp and n in rep]
                if seeds:
                    judge(seeds, cpp)
        buf = []
        for i, vv in enumerate(p.imap_unordered(draft_all, [] if a.near else jobs, chunksize=8), 1):
            buf += vv
            tried += len(vv)
            if len(buf) >= 12000 or i == len(jobs):
                judge(buf)
                buf = []
                print(f'{i} of {len(jobs)}: {sum(b[0] == 0 for b in best.values())} exact, {tried} variants, {time.time() - t0:.0f}s', flush=True)
        text, last = dict((j[0][0], j) for j in jobs), {}
        for rnd in (1, 2, 3, 4):  # the shape of the code, then the places one by one
            todo = [(*text[n], b[3], b[4], rnd > 1) for n, b in best.items() if n in text and b[0] and (rnd == 2 or last.get(n) != b[3])]
            last = {j[0][0]: j[2] for j in todo}
            if rnd < 3:
                todo = [(*text[n], x[1], x[2], rnd > 1) for n, b in best.items() if n in text and b[0]
                        for x in sorted(top[n].values(), key=lambda x: x[0])[:6 - 2 * rnd]]
            top.clear()
            bufs = ([], [])
            for i, two in enumerate(p.imap_unordered(improve, todo, chunksize=16), 1):
                for k in (0, 1):
                    bufs[k].extend(two[k])
                    tried += len(two[k])
                    if len(bufs[k]) >= 12000 or i == len(todo):
                        judge(bufs[k], bool(k))
                        bufs[k].clear()
            print(f'round {rnd}: {len(todo)} drafts, {sum(b[0] == 0 for b in best.values())} exact ({sum(b[0] == 0 and b[4] for b in best.values())} C++), '
                  f'{tried} variants, {time.time() - t0:.0f}s', flush=True)
    mark = '' if prof == tuple(am.COMPILERS[0]) else f'{am.MARKER}{am.prof_str(prof)} */\n'
    found = [(n, b[1], b[2], mark + b[3]) for n, b in best.items() if b[0] == 0]
    if not a.drafts:
        vs.OUT.mkdir(parents=True, exist_ok=True)
        out = vs.OUT / f'found_abi{tag}.json'
        if out.exists():  # what the runs before found stays in the report
            have = {x[0] for x in found}
            found += [x for x in json.loads(out.read_text(encoding='utf-8')) if x[0] not in have]
        out.write_text(json.dumps(found), encoding='utf-8')
        best = {**best, **old}
        near.write_text(json.dumps([(n, *b) for n, b in best.items() if b[0]]), encoding='utf-8')
    c = collections.Counter('exact' if b[0] == 0 else 'near <= 8' if b[0] <= 8 else 'near <= 30' if b[0] <= 30 else 'far' if b[0] < 99999 else 'does not compile' for b in best.values())
    print(f'{len(jobs)} functions, {dict(c)}, {sum(f[1] for f in found)} bytes, {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
