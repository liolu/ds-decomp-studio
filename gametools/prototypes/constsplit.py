"""constsplit.py FILE OUT [--judge NAME --profile P] : turn `(void *)0xHHHHHHHH` address constants that the target
builds as `mov rX,#hi ; add rX,rX,#lo` (not a pool load) into `(u8 *)CsN() + lo` where CsN is a static inline
returning the base constant. mwcc 2.0 folds `(u8 *)0x6400000 + 0x8000` into one pool word, but not an inlined
getter's result + offset: the add stays a real instruction, scheduled apart from the mov like in the target.
Found on func_ov119_020ea92c (HoM r60 c23): MIi_CpuCopy16(.., (u8 *)ObjA() + 0x8000, ..) fixed both 0x06408000 /
0x06608000 copies (size 956 -> 960). Base = constant with its low 16 bits cleared when both halves are ARM immediates.
Run from the game dir."""
import re
import subprocess
import sys


def armimm(v):
    for r in range(0, 32, 2):
        if ((v << r) | (v >> (32 - r))) & 0xFFFFFFFF < 256:
            return True
    return False


def main():
    a = sys.argv[1:]
    src, out = a[0], a[1]
    s = open(src, encoding='utf-8').read()
    bases = {}

    def rep(m):
        v = int(m.group(1), 16)
        hi, lo = v & 0xFFFF0000, v & 0xFFFF
        if lo == 0 or armimm(v) or not (armimm(hi) and armimm(lo)):
            return m.group(0)
        n = bases.setdefault(hi, 'Cs%d' % len(bases))
        return '(u8 *)%s() + 0x%X' % (n, lo)

    s = re.sub(r'\(\s*(?:void|u8|u16|u32)\s*\*\s*\)\s*0x([0-9A-Fa-f]{6,8})\b', rep, s)
    if bases:
        helpers = ''.join('static inline void *%s(void) { return (void *)0x%X; }\n' % (n, b) for b, n in bases.items())
        i = s.find('\n', s.find('#include')) + 1
        s = s[:i] + helpers + s[i:]
    open(out, 'w', encoding='utf-8').write(s)
    print('replaced bases:', {hex(b): n for b, n in bases.items()})
    if '--judge' in a:
        name = a[a.index('--judge') + 1]
        prof = a[a.index('--profile') + 1]
        subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', prof, name, out])


if __name__ == '__main__':
    main()
