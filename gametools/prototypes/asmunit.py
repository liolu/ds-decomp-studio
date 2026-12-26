"""asmunit.py - one `asm void` file for a range of hand-written code with several entry points (ARM).

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/asmunit.py OUT.c MODULE START END [NAME=ADDR ...] [--data A-B ...]

dsd cuts hand-written assembly at every push and leaves the branches between the pieces as `.L_` labels of another
function, which no single `asm void` can reach. Here the whole range becomes one file: one asm function per symbols.txt
function / label or NAME=ADDR entry, branches between them by name, the rest with local labels. Literal pools stay where
they are (`dcd`, loads as `[pc, #n]`), so the entry points can share one. --data: inline tables, written as `dcd`.
The file is compiled and compared with the ROM; prints the symbols.txt lines to use (each entry = a function).
Only for functions listed in config/asm_allowed.txt. Why: Heroes of Mana ITCM (video decoder), 2026-12-25.
"""
import re, struct, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import workbench as wb
am, pc = wb.am, wb.pc
CC = r'(eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le)'


def symbols(module):
    out = {}
    for p in am.project.CONFIG.rglob('symbols.txt'):
        for m in re.finditer(r'^([^.\s]\S*) kind:(?:function|label)\(\S+ addr:0x(\w+)', p.read_text(encoding='utf-8'), re.M):
            if module == p.parent.name or p.parent.name in ('arm9', 'itcm'):
                out.setdefault(int(m[2], 16), m[1])
    return out


def disasm(code, base):
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / 'x.bin'; f.write_bytes(code)
        o = subprocess.run(['arm-none-eabi-objdump', '-D', '-b', 'binary', '-marm', '-marmv5te', '-Mreg-names-std', f'--adjust-vma={base:#x}', str(f)],
                           capture_output=True, text=True).stdout
    return {int(m[1], 16): m[2].split('@')[0].split(';')[0].strip().replace('\t', ' ')
            for m in re.finditer(r'^\s*([0-9a-f]+):\t[0-9a-f]{8} \t(.*)$', o, re.M)}


def mwcc(s):
    s = re.sub(r'^push(\w*) ', r'stm\1fd sp!, ', s); s = re.sub(r'^pop(\w*) ', r'ldm\1fd sp!, ', s)
    s = re.sub(r'^(ldm|stm)%s? (?!sp!, \{)' % CC, lambda m: f'{m[1]}{m[2] or ""}ia ', s)
    s = re.sub(r'^(lsl|lsr|asr|ror)(s?)%s? (\w+), (\w+), (.+)$' % CC, lambda m: f'mov{m[3] or ""}{m[2]} {m[4]}, {m[5]}, {m[1]} {m[6]}', s)
    s = re.sub(r'^rrx(s?)%s? (\w+), (\w+)' % CC, lambda m: f'mov{m[2] or ""}{m[1]} {m[3]}, {m[4]}, rrx', s)
    s = re.sub(r'^(add|sub|rsb|adc|sbc|rsc|and|orr|eor|bic|mov|mvn|mul|mla|umull|smull)s%s ' % CC, r'\1\2s ', s)
    s = re.sub(r'^(ldr|str)(b|h|sb|sh|d)%s ' % CC, r'\1\3\2 ', s)
    return s


def main():
    a = sys.argv[1:]; data = []
    while '--data' in a:
        i = a.index('--data'); x, y = a[i + 1].split('-'); data.append((int(x, 16), int(y, 16))); del a[i:i + 2]
    out, module, start, end = a[0], a[1], int(a[2], 16), int(a[3], 16)
    sym = symbols(module)
    for x in a[4:]:
        n, v = x.split('='); sym[int(v, 16)] = n
    ent = sorted(x for x in sym if start <= x < end)
    assert ent and ent[0] == start, 'the range must start at a symbol'
    fns = re.findall(r'^(\S+) kind:function', next(p for p in am.project.CONFIG.rglob('symbols.txt') if p.parent.name == module).read_text(encoding='utf-8'), re.M)
    wb.select_module(fns[0])
    code = pc.target_bytes(start, end - start); ins = disasm(code, start)
    w = lambda x: struct.unpack_from('<I', code, x - start)[0]
    isdata = lambda x: any(p <= x < q for p, q in data)
    owner = lambda x: max(e for e in ent if e <= x)
    while True:  # a branch into the middle of another piece makes one more entry point
        new = set()
        for x in range(start, end, 4):
            m = not isdata(x) and re.match(r'bl?%s? 0x([0-9a-f]+)' % CC, ins[x])
            t = int(m[2], 16) if m else 0
            if start <= t < end and t not in sym and owner(t) != owner(x): new.add(t)
        if not new: break
        sym.update({t: f'lbl_{t:08x}' for t in new}); ent = sorted(set(ent) | new)
    for x in range(start, end, 4):  # literal pools
        m = not isdata(x) and re.match(r'ldr\w* \w+, \[pc(?:, #(-?\d+))?\]', ins[x])
        if m:
            t = x + 8 + int(m[1] or 0)
            if start <= t < end: data.append((t, t + 4))
    lab, ext, body = set(), set(), {}
    for x in range(start, end, 4):
        if isdata(x):
            body[x] = f'dcd 0x{w(x):08x}'; continue
        s = ins[x]; m = re.match(r'(b|bl)%s? 0x([0-9a-f]+)' % CC, s)
        if m:
            t = int(m[3], 16)
            if t in sym:
                s = f'{m[1]}{m[2] or ""} {sym[t]}'; ext.add(sym[t])
            elif start <= t < end and owner(t) == owner(x):
                s = f'{m[1]}{m[2] or ""} L_{t:08x}'; lab.add(t)
            else:
                sys.exit(f'{x:#x}: branch to {t:#x} in another function: give it a name (lbl_{t:08x}={t:#x})')
        body[x] = mwcc(s)
    fns = []
    for e, n in zip(ent, ent[1:] + [end]):
        L = [f'asm void {sym[e]}(void) {{']
        for x in range(e, n, 4):
            if x in lab: L.append(f'L_{x:08x}:')
            L.append('    ' + body[x])
        fns.append('\n'.join(L + ['}']))
    first = [sym[e] for e in ent]
    src = ('/* compiler: 2.0/sp1p5 */\n/* Hand-written assembly: registers outside the calling convention, shared epilogues. */\n' +
           ''.join(f'extern void {c}();\n' if c not in first else f'void {c}(void);\n' for c in sorted(ext)) +
           '// clang-format off\n' + '\n\n'.join(fns) + '\n// clang-format on\n')
    ob, msg, obj, tmp = wb.compile_one(src, '2.0/sp1p5')
    Path(out).write_text(src, encoding='utf-8', newline='\n')
    if ob is None: sys.exit(msg[:1500])
    got = b''.join(pc.compiled_function(obj, sym[e]) or b'' for e in ent)
    bad = []
    for i in range(0, max(len(got), len(code)), 4):
        p, q = got[i:i + 4], code[i:i + 4]
        if p != q and not (len(p) == len(q) == 4 and p[3] == q[3] and (q[3] & 0xe) == 0xa): bad.append(start + i)
    print('MATCH (branches left to the linker)' if not bad else f'{len(bad)} words differ, first {bad[0]:#x}: {body.get(bad[0])}')
    for e, n in zip(ent, ent[1:] + [end]): print(f'{sym[e]} kind:function(arm,size=0x{n - e:x}) addr:0x{e:08x}')


if __name__ == '__main__':
    main()
