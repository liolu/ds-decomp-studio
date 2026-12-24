"""sinitgen.py - C++ static initializers (`__sinit_*`) that are only calls: C straight from the disassembly, no m2c.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/sinitgen.py ASM_DIR [--prof "2.0/sp1p5 -O1,s"]

Every register set before a `bl` (address, constant, `mov rX, rY`, `result + n`, stack word) is an argument of that call.
Exact ones: build/hunt/sinit/*.c + results.json, integrated in `.init` with their `.ctor` pointer by
`workbench.py submit-many build/hunt/sinit`. The other tools skip them (outside .text).
Why: Toy Shop Tycoon (2026-12-24), 75 of them, one per C++ file: `ctor(&obj); __register_global_object(&obj, dtor, &node)`.
"""
import argparse, json, re, sys
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(GT / 'prototypes'), str(GT)]
_argv, sys.argv = sys.argv, sys.argv[:1]
import versionsweep as vs  # noqa: E402
sys.argv = _argv
am = vs.am


def source(name, body):
    """C source of one initializer, or None when an instruction is not in the table."""
    pool = {m[1]: m[2] for m in re.finditer(r'^(\.L_\w+): \.word (\S+)', body, re.M)}
    data, funcs, lines, regs, fresh, temps, stack = set(), {}, [], {}, set(), 0, {}

    def value(sym):
        if re.fullmatch(r'0x\w+|\d+', sym):
            return sym
        m = re.fullmatch(r'(\w+)(?:\s*\+\s*(0x\w+|\d+))?', sym)
        if not m:
            return None
        if re.match(r'func_|_Z|__', m[1]):
            funcs.setdefault(m[1], 'void')
            return m[1]
        data.add(m[1])
        return f'({m[1]} + {m[2]})' if m[2] else m[1]

    for line in body.splitlines()[1:]:
        t = line.split(';')[0].strip()
        if not t or t.startswith(('.L_', 'arm_func_end', 'push', 'pop', 'bx lr')) or re.match(r'(add|sub) sp, sp', t):
            continue
        if m := re.fullmatch(r'ldr (r\d+), (\.L_\w+)', t):
            v = value(pool.get(m[2], '?'))
            if v is None:
                return None
            regs[m[1]] = v
            fresh.add(m[1])
        elif m := re.fullmatch(r'mov (r\d+), (?:#(\w+)|(r\d+))', t):
            if m[3] and m[3] not in regs:
                return None
            regs[m[1]] = m[2] or regs[m[3]]
            fresh.add(m[1])
        elif m := re.fullmatch(r'add (r\d+), (r\d+), #(\w+)', t):
            if m[2] not in regs:
                return None
            regs[m[1]] = f'({regs[m[2]]} + {m[3]})'
            fresh.add(m[1])
        elif m := re.fullmatch(r'str (r\d+), \[sp, #(\w+)\]', t):
            stack[int(m[2], 0)] = regs.get(m[1], '0')
            fresh.discard(m[1])
        elif m := re.fullmatch(r'str(b|h|) (r\d+), \[(r\d+)(?:, #(\w+))?\]', t):
            ty = {'b': 's8', 'h': 's16', '': 's32'}[m[1]]
            if m[2] not in regs or m[3] not in regs:
                return None
            lines.append(f'*({ty} *) ({regs[m[3]]} + {m[4] or 0}) = (s32) {regs[m[2]]};')
            fresh -= {m[2], m[3]}
        elif m := re.fullmatch(r'bl (\w+)', t):
            n = max([int(r[1:]) for r in fresh if int(r[1:]) < 4], default=-1) + 1
            args = [regs.get(f'r{i}') for i in range(n)] + [stack[k] for k in sorted(stack)]
            if None in args:
                return None
            temps += 1
            funcs[m[1]] = 's32'
            lines.append(f'r{temps} = {m[1]}({", ".join(args)});')
            regs, fresh, stack = {'r0': f'r{temps}'}, set(), {}
        else:
            return None
    text = '\n'.join(lines)
    for i in range(1, temps + 1):  # results nobody reads
        if len(re.findall(rf'\br{i}\b', text)) == 1:
            text = re.sub(rf'\br{i} = ', '', text)
    used = [f'r{i}' for i in range(1, temps + 1) if re.search(rf'\br{i}\b', text)]
    return ('#include "m2c.h"\n\n' + ''.join(f'extern u8 {d}[];\n' for d in sorted(data)) +
            ''.join(f'{t} {f}();\n' for f, t in sorted(funcs.items())) +
            f'\nvoid {name}(void) {{\n' + ''.join(f'    s32 {u};\n' for u in used) +
            ''.join(f'    {x}\n' for x in text.splitlines()) + '}\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('asm', type=Path)
    ap.add_argument('--prof', default='2.0/sp1p5')
    a = ap.parse_args()
    addr = {m[1]: (int(m[2], 16), int(m[3], 16)) for p in am.project.CONFIG.rglob('symbols.txt') for m in
            re.finditer(r'^(__sinit\S+) kind:function\(\w+,size=0x(\w+)\S* addr:0x(\w+)', p.read_text(encoding='utf-8'), re.M)}
    taken = ''.join(p.read_text(encoding='utf-8') for p in am.project.CONFIG.rglob('delinks.txt'))
    items, no = [], []
    for p in sorted(a.asm.rglob('*.s')):
        for m in re.finditer(r'^(__sinit\S+): .*?arm_func_end', p.read_text(encoding='utf-8'), re.S | re.M):
            if m[1] not in addr or re.search(rf'\.init\s+start:0x{addr[m[1]][1]:08x}\b', taken.split('\nsrc/', 1)[-1]):
                continue
            src = source(m[1], m[0])
            (items if src else no).append((m[1], *addr[m[1]], src))
    ver, _, extra = a.prof.partition(' ')
    out = am.ROOT / 'build/hunt/sinit'
    out.mkdir(parents=True, exist_ok=True)
    res, bad = {}, []
    for it, (d, _) in zip(items, vs.compile_part((items, (ver, extra)))):
        if d == 0:
            (out / f'{it[0]}.c').write_text(f'{am.MARKER}{am.prof_str((ver, extra))} */\n{it[3]}', encoding='utf-8', newline='\n')
            res[it[0]] = {'size': it[1], 'status': 'match', 'match': True, 'profile': am.prof_str((ver, extra))}
        else:
            bad.append((it[0], d))
            (out / f'{it[0]}.near').write_text(it[3], encoding='utf-8', newline='\n')
    (out / 'results.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    print(f'{len(res)} exact, {sum(r["size"] for r in res.values())} bytes; wrong: {bad}; not read: {[x[0] for x in no]}')


if __name__ == '__main__':
    main()
