"""u64scan.py: list functions in build/eu/asm (unmatched gaps) whose asm has an umull/adc LCG followed (within 25
lines) by `lsl rA, rB, #n` + `orr rD, rA, rC, lsr #(32-n)` = the hi-first u64 shift shape that u64shl.py fixes."""
import re, glob
for f in glob.glob('build/eu/asm/*.s'):
    L = open(f, errors='replace').read().splitlines()
    fn = None; last_umull = -999
    for i, s in enumerate(L):
        m = re.match(r'\s*(?:arm_func_start|thumb_func_start|\.global)\s+(\w+)', s) or re.match(r'^(\w+):', s)
        if m: fn = m.group(1)
        if 'umull' in s: last_umull = i
        m = re.search(r'lsl (r\d+|ip|lr), (r\d+|ip|lr|sl|fp), #0x(\w+)', s)
        if m and i - last_umull < 25:
            n = int(m.group(3), 16)
            for t in L[i + 1:i + 8]:
                if re.search(r'orr \S+, %s, \S+, lsr #0x%x\b' % (m.group(1), 32 - n), t):
                    print(f, fn, i + 1); break
