"""findfuncs.py - declare the ARM functions `dsd init` missed in the main module (holes of .text without any symbol).

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/findfuncs.py            # report only, changes nothing
    python ../../../../studio/gametools/prototypes/findfuncs.py --write    # symbols.txt + relocs.txt (main, itcm)

`dsd init` walks .text in a line, stops at the first function it cannot read, then only follows direct calls. Code
reached through pointers (menus, script commands, tasks) is lost, with everything it alone calls. The holes stay
`.byte` blocks in the `_dsd_gap` objects, so progress counts them as neither code nor functions: Higurashi 3
(2026-12-24) said 60.45 % of the code with 645 KB out of 791 KB undeclared.

Each hole is read from its start: branches inside the function push its end, pc-relative loads mark its literal pool,
`addls pc, pc, rX, lsl #2` is a jump table of branches. Checks printed: every `bl` of the module must land on the start of
a function (or a label), and no instruction may be undefined. A hole that cannot be read is resumed at the next known
address (call target or pointer) and reported.
Then configure.py, ninja, match.py verify: the ROM bytes do not depend on the symbols, a mistake shows up as a link error.
"""
import argparse
import bisect
import re
import struct
import sys
from pathlib import Path

import capstone

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import project  # noqa: E402
from pipeline_lock import pipeline_lock  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--write', action='store_true')
ap.add_argument('-v', action='store_true')
a = ap.parse_args()

SYM = project.SYMBOLS
CFG = SYM.parent
REL = CFG / 'relocs.txt'
CODE = (project.EXTRACT / 'arm9' / 'arm9.bin').read_bytes()
BASE = 0x02000000
head = (CFG / 'delinks.txt').read_text(encoding='utf-8').split('\n\n', 1)[0]
SECT = {m[1]: (int(m[2], 16), int(m[3], 16)) for m in re.finditer(r'(\.\w+)\s+start:0x(\w+) end:0x(\w+)', head)}
T0, T1 = SECT['.text']
MAIN_END = max(e for _, e in SECT.values())


def module_ranges():
    out = {}
    for name in ('itcm', 'dtcm'):
        f = CFG / name / 'delinks.txt'
        if f.exists():
            r = re.findall(r'start:0x(\w+) end:0x(\w+)', f.read_text(encoding='utf-8').split('\n\n', 1)[0])
            if r:
                out[name] = (min(int(x, 16) for x, _ in r), max(int(y, 16) for _, y in r))
    return out


MODS = module_ranges()


def w(x):
    return struct.unpack_from('<I', CODE, x - BASE)[0]


def simm(x, at):
    o = x & 0xFFFFFF
    return at + 8 + ((o - 0x1000000 if o & 0x800000 else o) << 2)


def is_bl(x):
    return x >> 28 != 15 and x & 0x0F000000 == 0x0B000000


def is_b(x):
    return x >> 28 != 15 and x & 0x0F000000 == 0x0A000000


def ends(x):
    """Unconditional instruction after which the next one is not reached."""
    return (x & 0x0FFFFFF0 == 0x012FFF10 or x & 0x0F000000 == 0x0A000000 or x & 0x0E108000 == 0x08108000
            or x & 0x0FFFFFF0 == 0x01A0F000 or x & 0x0F7FF000 == 0x051FF000
            or x & 0x0FFFF000 == 0x049DF000) and x >> 28 == 14


cs = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)


def valid(x):
    return next(cs.disasm_lite(struct.pack('<I', x), 0), None) is not None


funcs, others, lines = {}, {}, SYM.read_text(encoding='utf-8').splitlines()
for l in lines:
    m = re.match(r'(\S+) kind:(\w+)(?:\(([^)]*)\))?.*?addr:0x(\w+)', l)
    if not m:
        continue
    if m[2] == 'function':
        funcs[int(m[4], 16)] = (int(re.search(r'size=0x(\w+)', m[3])[1], 16), m[1], 'thumb' in m[3])
    else:
        others.setdefault(int(m[4], 16), (m[2], m[1]))
known = dict(funcs)
rel_lines = REL.read_text(encoding='utf-8').splitlines()
rel_at = {int(m[1], 16): l for l in rel_lines if (m := re.match(r'from:0x(\w+)', l))}


def holes():
    out, p = [], min(x for x, f in funcs.items() if not f[2] and x >= BASE + 0x800)
    for x in sorted(funcs):
        if x < p:
            continue
        if x > p:
            out.append((p, x))
        p = max(p, x + funcs[x][0])
    if p < T1:
        out.append((p, T1))
    return out


def parse(s, stop, seeds):
    """End of the function at `s` (pool included), its calls, outside branches and pool words; None = unreadable."""
    far, i, pool, calls, outs = s, s, set(), [], []
    while True:
        if i >= stop:
            return None
        if i in pool:
            i += 4
            continue
        x = w(i)
        if not valid(x):
            return None
        if x & 0x0F7F0000 == 0x051F0000:
            t = i + 8 + ((x & 0xFFF) if x & 0x00800000 else -(x & 0xFFF))
            if s <= t < stop:
                pool.add(t & ~3)
        elif x & 0x0F7F0F00 == 0x0D1F0B00 or x & 0x0FFF0000 == 0x028F0000:
            pass
        elif is_bl(x) or x >> 25 == 0x7D:
            calls.append((i, simm(x, i) + (x >> 23 & 2 if x >> 28 == 15 else 0), x))  # blx: bit 24 = +2
        elif is_b(x):
            t = simm(x, i)
            tail = t in seeds and t > i or t < s or t >= stop
            if tail:
                outs.append((i, t, x))
            else:
                far = max(far, t)
        elif x & 0x0FFFF0F0 == 0x008FF000 or x & 0x0FFFFFF0 == 0x008FF100:  # add<cc> pc, pc, rX, lsl #2
            n = next((w(k) & 0xFF for k in range(i - 4, max(s, i - 24) - 1, -4) if w(k) & 0x0FF00F00 == 0x03500000), None)
            low = next((w(k) & 0xFF for k in range(i - 4, max(s, i - 12) - 1, -4) if w(k) & 0x0FF00F00 == 0x02500000), 0)
            if n is not None:  # `cmp r0, #78; bgt; subs r1, r0, #71; addpl pc, pc, r1, lsl #2`: 8 cases, not 79
                far = max(far, i + 8 + 4 * (n - low if low <= n else n))
        i += 4
        if ends(x) and i > far:
            # pool words of this function further on: what lies between is a dead tail (`b .` then the epilogue's pop)
            last = max(pool, default=0)
            if not (i < last <= i + 32 and i not in pool and not any(k in seeds for k in range(i, last + 4, 4))):
                break
    while i in pool:
        i += 4
    return i, calls, outs, sorted(p for p in pool if p < i)


def bl_targets(lo, hi):
    return {simm(w(x), x) for x in range(lo, hi, 4) if is_bl(w(x)) and T0 <= simm(w(x), x) < T1}


# .text can also end too early (dsd took the rest for .rodata): calls beyond its end, then functions one after the other
OLD1, fake = T1, []
if any(OLD1 <= t < MAIN_END for lo, hi in holes() for t in (simm(w(x), x) for x in range(lo, hi, 4) if is_bl(w(x)))
       if t in range(OLD1, SECT['.rodata'][1], 4) and w(t) & 0xFFFF4000 == 0xE92D4000):
    more, p = set(funcs), OLD1
    for _ in range(4):
        p = OLD1
        while (r := parse(p, SECT['.rodata'][1], more)) is not None:
            more |= {t for _, t, _ in r[1]}
            p = r[0]
    T1 = p
    SECT['.text'], SECT['.rodata'] = (T0, T1), (T1, SECT['.rodata'][1])
    fake = sorted(x for x in others if OLD1 <= x < T1)
    print(f'.text really ends at {T1:#x}, not {OLD1:#x}: {len(fake)} data symbols there are code')
    for x in fake:
        del others[x]
HO = holes()
inside = lambda x: (k := bisect.bisect_right([h[0] for h in HO], x) - 1) >= 0 and x < HO[k][1]  # noqa: E731
# addresses known to start something: targets of the calls of declared functions, pointers of the data sections
seeds = set(known)
for s, (n, _, thumb) in known.items():
    if not thumb:
        seeds |= {t for t in bl_targets(s, s + n & ~3) if inside(t)}
itcm = project.EXTRACT / 'arm9' / 'itcm.bin'
ITCM_REL = CFG / 'itcm' / 'relocs.txt'
if ITCM_REL.exists():
    seeds |= {t for t in (int(m, 16) for m in re.findall(r'to:0x(\w+)', ITCM_REL.read_text())) if inside(t)}

new, bad, calls, outs, pools = {}, [], [], [], []
for rnd in range(6):  # each round knows more call targets than the one before
    new, bad, calls, outs, pools = {}, [], [], [], []
    for lo, hi in HO:
        p = lo
        while p < hi:
            if w(p) == 0:
                p += 4
                continue
            r = parse(p, hi, seeds)
            if r is None:
                q = min((s for s in seeds if p < s < hi), default=hi)
                bad.append((p, q))
                p = q
                continue
            new[p] = r[0] - p
            calls += r[1]
            outs += r[2]
            pools += r[3]
            p = r[0]
    more = {t for _, t, _ in calls if inside(t)} - seeds
    # code after an endless loop (`b .`, then the pop of the epilogue) belongs to the function before it
    if not more:
        break
    seeds |= more
ptrs = {w(x) for n in ('.rodata', '.data', '.ctor') if n in SECT for x in range(*SECT[n], 4) if x - BASE + 4 <= len(CODE)}
ptrs |= {w(x) for x in pools}
order = sorted(new)
glued = 0
for k in range(len(order) - 1, 0, -1):
    s, q = order[k], order[k - 1]
    x = w(s)
    odd = x >> 28 != 14 or x & 0x0FFF0000 == 0x08BD0000 or x & 0x0FFFF000 == 0x028DD000 or x & 0x0FFF0FFF == 0x049D0004
    if s not in seeds and s not in ptrs and odd and q + new[q] == s:
        new[q] += new.pop(s)
        glued += 1

starts = set(known) | set(new)
al = sorted(starts)
miss = {}
for i, t, x in calls:
    if T0 <= t < T1 and t not in starts:
        miss.setdefault(t, []).append(i)
labels = {t for t in miss if others.get(t, ('',))[0] != 'label'}
size = sum(new.values())
print(f'.text {T1 - T0} bytes, {len(known)} functions declared ({sum(f[0] for f in known.values())} bytes)')
print(f'{len(HO)} holes, {sum(y - x for x, y in HO)} bytes: {len(new)} functions found ({size} bytes), {glued} dead tails glued')
print(f'unreadable: {len(bad)} pieces, {sum(y - x for x, y in bad)} bytes', [f'{x:#x}+{y - x:#x}' for x, y in bad][:12])
print(f'calls: {len(calls)}, landing inside a function: {len(miss)} targets', [f'{t:#x}' for t in sorted(miss)][:12])
ref = {t for _, t, _ in calls} | {t for _, t, _ in outs} | seeds | ptrs
push = sum(w(s) & 0xFFFF4000 == 0xE92D4000 for s in new)
print(f'starts: {push} with a push {{.., lr}}, {sum(s in ref for s in new)} referenced, '
      f'{sum(s not in ref and w(s) & 0xFFFF4000 != 0xE92D4000 for s in new)} neither')
if a.v:
    for s in sorted(new):
        if s not in ref and w(s) & 0xFFFF4000 != 0xE92D4000:
            print(f'  ? {s:#x} size {new[s]:#x} first {w(s):08x}')

# ------------------------------------------------------------------ relocations
files = []  # C files of delinks.txt: what they hold is already compared, their relocations stay as they are
for b in (CFG / 'delinks.txt').read_text(encoding='utf-8').split('\n\n')[1:]:
    files += [(int(x, 16), int(y, 16)) for x, y in re.findall(r'start:0x(\w+) end:0x(\w+)', b)]
files.sort()
blocks = (CFG / 'delinks.txt').read_text(encoding='utf-8').split('\n\n')
wrong = [b for b in blocks[1:] if any(OLD1 <= int(x, 16) < T1 for x in re.findall(r'start:0x(\w+)', b))]
if wrong:
    print('data files that hold code, to remove:', [b.split(':', 1)[0].strip() for b in wrong])
in_file = lambda x: (k := bisect.bisect_right(files, (x, 1 << 40)) - 1) >= 0 and x < files[k][1]  # noqa: E731
add, newdata, drop = {}, {}, set()


def owner(t):
    """Module and kind of an address a relocation may point to."""
    if T0 <= t < MAIN_END:
        return 'main'
    return next((n for n, (x, y) in MODS.items() if x <= t < y), None)


for i, t, x in calls:
    mod = owner(t)
    if x >> 28 == 14 or x >> 28 == 15:
        add[i] = f'from:{i:#010x} kind:arm_call{"_thumb" if x >> 28 == 15 else ""} to:{t:#010x} module:{mod or "none"}'
for i, t, x in outs:
    if t in starts and x >> 28 == 14:
        add[i] = f'from:{i:#010x} kind:arm_branch to:{t:#010x} module:main'
thumbs = {x for x, f in known.items() if f[2]}
dsyms = sorted(x for x in others if x >= T1)
for p in pools:
    t = w(p)
    mod = owner(t)
    if not mod or p in rel_at and ('add:' in rel_at[p] or t in others or t in starts or mod != 'main' or t < T1):
        continue
    if mod == 'main' and t < T1:
        if t in starts and t not in thumbs or t & 1 and t - 1 in thumbs:
            add[p] = f'from:{p:#010x} kind:load to:{t:#010x} module:main'
    elif mod == 'main':
        if t not in others:
            if in_file(t):
                k = dsyms[bisect.bisect_right(dsyms, t) - 1]
                add[p] = f'from:{p:#010x} kind:load to:{k:#010x} add:{t - k:#x} module:main'
                continue
            newdata[t] = 1
        add[p] = f'from:{p:#010x} kind:load to:{t:#010x} module:main'
    else:
        s = CFG / mod / 'symbols.txt'
        if re.search(rf'addr:{t:#010x}\b', s.read_text(encoding='utf-8')):
            add[p] = f'from:{p:#010x} kind:load to:{t:#010x} module:{mod}'
# pointers to the new functions kept in data and in the pools of the functions already declared
left_c = 0
for lo, hi in [SECT[n] for n in ('.rodata', '.data', '.ctor') if n in SECT] + [(s, s + f[0]) for s, f in known.items() if not f[2]]:
    for x in range(lo + 3 & ~3, min(hi, BASE + len(CODE)) - 3, 4):
        if w(x) in new and x not in rel_at:
            if in_file(x):
                left_c += 1
            else:
                add[x] = f'from:{x:#010x} kind:load to:{w(x):#010x} module:main'
# relocations dsd read out of the holes as if they were data: only the pool words are real
pset, cset = set(pools), {i for i, _, _ in calls} | {i for i, _, _ in outs}
for x in rel_at:
    if inside(x) and x not in pset and x not in cset and any(True for k in [bisect.bisect_right(order, x) - 1] if k >= 0
                                                             and x < order[k] + new.get(order[k], 0)):
        drop.add(x)
fk = set(fake)
drop |= {x for x, l in rel_at.items() if 'module:main' in l and int(re.search(r'to:0x(\w+)', l)[1], 16) in fk - set(new)}
print(f'relocations: {len(add)} to add, {len(drop)} false ones to drop, {len(newdata)} new data symbols, '
      f'{left_c} pointers left alone in C files')

if a.write:
  with pipeline_lock('findfuncs'):
    if [SYM.read_text(encoding='utf-8').splitlines(), REL.read_text(encoding='utf-8').splitlines()] != [lines, rel_lines]:
        sys.exit('symbols.txt or relocs.txt changed while waiting for the lock: run again')
    def at(l):
        return int(re.search(r'addr:0x(\w+)', l)[1], 16)
    out = [l for l in lines if re.search(r'addr:0x', l) and (at(l) not in fk or 'kind:function' in l)]
    if T1 != OLD1:
        h = re.sub(rf'(\.text\s+start:\S+ end:){OLD1:#010x}', rf'\g<1>{T1:#010x}', blocks[0])
        h = re.sub(rf'(\.rodata\s+start:){OLD1:#010x}', rf'\g<1>{T1:#010x}', h)
        (CFG / 'delinks.txt').write_text('\n\n'.join([h] + [b for b in blocks[1:] if b not in wrong]), encoding='utf-8', newline='\n')
        for f in (project.ROOT / 'src').rglob('*.c*'):  # tables of pointers written with the false data names
            t = f.read_text(encoding='utf-8')
            u = re.sub(r'\bdata_([0-9a-f]{8})\b', lambda m: f'func_{m[1]}' if int(m[1], 16) in fk & set(new) else m[0], t)
            if u != t:
                u = re.sub(r'extern u8 (func_\w+)\[\];', r'extern void \1(void);', u)
                f.write_text(re.sub(r'^(extern void func_\w+\(void\);\n)(?=(?:.*\n)*?\1)', '', u, flags=re.M), encoding='utf-8', newline='\n')
                print('renamed in', f.name)
        for b in wrong:
            (project.ROOT / b.split(':', 1)[0].strip()).unlink(missing_ok=True)
    out += [f'func_{s:08x} kind:function(arm,size={n:#x}) addr:{s:#010x}' for s, n in new.items()]
    out += [f'lbl_{t:08x} kind:label(arm) addr:{t:#010x}' for t in sorted(labels)]
    bss = SECT.get('.bss', (MAIN_END, MAIN_END))
    out += [f'data_{t:08x} kind:{"bss" if bss[0] <= t < bss[1] else "data(any)"} addr:{t:#010x}' for t in newdata]
    SYM.write_text('\n'.join(sorted(out, key=at)) + '\n', encoding='utf-8', newline='\n')
    keep = {x: l for x, l in rel_at.items() if x not in drop}
    keep.update({x: l for x, l in add.items()})
    REL.write_text('\n'.join(keep[x] for x in sorted(keep)) + '\n', encoding='utf-8', newline='\n')
    if ITCM_REL.exists():
        t = ITCM_REL.read_text(encoding='utf-8')
        fix = lambda m: m[0].replace('module:none', 'module:main') if int(m[1], 16) in new else m[0]  # noqa: E731
        ITCM_REL.write_text(re.sub(r'to:0x(\w+).*?module:none', fix, t), encoding='utf-8', newline='\n')
    print('written: symbols.txt, relocs.txt')
