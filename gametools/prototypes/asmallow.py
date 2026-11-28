"""asmallow.py OUT [--itcm] [names...] : `asm void` files for functions written in assembly (run from the game dir).

For each name (or every function of the ITCM with --itcm) writes OUT/NAME.c from the dsd disassembly through
auto_match.asm_function_general(force=True): pool words -> `ldr rX, =value`, local labels kept, push/pop and shift
spellings mwcc's assembler knows. Only for functions listed in config/asm_allowed.txt (hand-written code: the judge
refuses `asm` for the others). Prints what could not be converted (directives inside the function, branches to a
label of another function) with the reason. Then judge with `fj.py OUT NAMES` and submit with `workbench.py
submit-many OUT`.
--evidence : print, for each ITCM function, the hand-asm clues found in it (for config/asm_allowed.txt)."""
import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import auto_match as am  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('out'); ap.add_argument('names', nargs='*'); ap.add_argument('--itcm', action='store_true')
ap.add_argument('--evidence', action='store_true')
a = ap.parse_args()

am.function_asm('')
ASM = am._ASM
FUNCS = re.findall(r'^(\w+): ; 0x([0-9a-f]+)\n', ASM, re.M)
names = list(a.names)
if a.itcm:
    names += [n for n, addr in FUNCS if 0x01ff8000 <= int(addr, 16) < 0x02000000 and n not in names]


def clues(asm: str) -> list[str]:
    body = asm.splitlines()[1:-1]
    c = []
    if am.ASM_ONLY.search(asm):
        c.append('instruction the compiler never emits')
    if re.search(r'\b(sub|add)\s+\w+,\s*pc\b', asm):
        c.append('pc-relative address')
    regs_read = re.findall(r'^\s+\w+\s+\w+,\s*(r[4-9]|r1[01]|fp|ip)\b', '\n'.join(body[:3]), re.M)
    if regs_read and not re.match(r'^\s+(push|stm)', body[0] if body else ''):
        c.append('reads callee-saved registers on entry (register arguments)')
    if re.search(r'^\s+(pop|ldm)\w*\s+.*\b(r11|fp|ip)\b.*pc', asm, re.M) and not re.search(r'^\s+(push|stm)', asm, re.M):
        c.append('returns through a frame it did not push (fragment of a shared epilogue)')
    if re.search(r'^\s+ldm\w*\s+lr!', asm, re.M):
        c.append('ldm lr! return (inline data after the call)')
    pushed = set()
    for m in re.finditer(r'^\s+(?:push|stm\w*\s+sp!,)\s*\{([^}]*)\}', asm, re.M):
        for part in m.group(1).split(','):
            part = part.strip()
            if '-' in part:
                lo, hi = (int(x.strip()[1:]) for x in part.split('-'))
                pushed |= {f'r{i}' for i in range(lo, hi + 1)}
            else:
                pushed.add(part)
    pushed |= {'r11'} if 'fp' in pushed else set()
    written = set(re.findall(r'^\s+(?!str|stm|push|cmp|cmn|tst|teq|b)\w+\s+(r[4-9]|r1[01]|fp)\b', asm, re.M))
    written = {'r11' if r == 'fp' else r for r in written}
    if written - pushed:
        c.append('writes callee-saved ' + ','.join(sorted(written - pushed)) + ' without saving them')
    if re.search(r'^\s+(pop|ldm\w*\s+sp!,)\s*\{[^}]*pc\}', asm, re.M) and 'lr' not in pushed:
        c.append('returns with pop {pc} without pushing lr (shares the caller frame)')
    if 'ip' in pushed:
        c.append('saves ip on the stack (the compiler never does)')
    return c


out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
bad = {}
for n in names:
    asm = am.function_asm(n)
    if asm is None:
        bad[n] = 'no disassembly'
        continue
    if a.evidence:
        print(n, '; '.join(clues(asm)) or '-')
        continue
    src = am.asm_function_general(n, asm, force=True)
    if src is None:
        bad[n] = 'directive inside the function'
        continue
    defined = set(re.findall(r'^L_(\w+):', src, re.M))
    used = set(re.findall(r'\bL_(\w+)\b', src)) - defined
    if used:
        bad[n] = 'branch to a label of another function: ' + ' '.join(sorted(used))[:80]
        continue
    (out / f'{n}.c').write_text(src, encoding='utf-8', newline='\n')
if not a.evidence:
    print(f'{len(names) - len(bad)} written, {len(bad)} not converted')
    for n, why in bad.items():
        print(f'  {n}: {why}')
