"""memcpyhint.py NAME... | --all [--min 2] : find, in the TARGET asm, the byte copies that mwcc emits for a small
`__memcpy(dst, src, N)` (MEMCPY-SMALL), so they are written as one call instead of field-by-field stores.

  unrolled   ldrb r2,[r3,#1]; ldrb r1,[r3,#2]; strb r2,[ip,#1]; strb r1,[ip,#2]  ->  __memcpy(ip + 1, r3 + 1, 2)
  loop       mov rK,#6 ... ldrb r1,[r3],#1; ldrb r0,[r3],#1; strb r1,[ip],#1; strb r0,[ip],#1; subs/bne
             + ldrb r0,[r3,#0]; strb r0,[ip,#0]                                    ->  __memcpy(ip, r3, 6*2 + 1)

Why: HoM r59 list6 func_ov123_0208e11c (82 -> 0) and func_ov123_0208cbd8 (88 -> 0): the agent saw the `[rX],#1` pairs
and the 2-byte `base+len` copy by eye; 1.2/sp3 expands __memcpy of 13/8/4/2 bytes inline like this. --all lists every
unmatched function (build/eu/report.json) with such a copy, most bytes first. Technique id: memcpy-small.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auto_match as am  # noqa: E402

MEM = re.compile(r'^\s*(ldrb|strb)\s+(\w+),\s*\[(\w+)(?:,\s*(?:#(-?0x[0-9a-f]+|-?\d+)|\w+))?\](?:,\s*#(0x1|1))?\s*$', re.I)
MOV = re.compile(r'^\s*mov\s+(\w+),\s*#(0x[0-9a-f]+|\d+)\s*$', re.I)


def _int(s):
    return int(s, 0) if s else 0


def hints(asm: str, mn: int = 2):
    lines = asm.split('\n')
    ops = []
    for i, l in enumerate(lines):
        m = MEM.match(l)
        if m:
            ops.append((i, m.group(1).lower(), m.group(2), m.group(3), _int(m.group(4)), bool(m.group(5))))
    out = []
    # unrolled: each ldrb paired with the next strb of the same register (within 6 lines)
    pairs = []
    for k, (i, op, rt, b, off, post) in enumerate(ops):
        if op != 'ldrb' or post:
            continue
        for (i2, op2, rt2, b2, off2, post2) in ops[k + 1:]:
            if i2 - i > 6:
                break
            if op2 == 'strb' and rt2 == rt and not post2:
                pairs.append((i, b, off, b2, off2))
                break
    # runs of consecutive source offsets; the destination may change register (`strb r1,[r9,r2]; strb r0,[r3,#1]`
    # for `base + len`, func_ov123_0208cbd8)
    pairs.sort(key=lambda p: (p[1], p[2], p[0]))
    run = []
    for p in pairs + [None]:
        if run and p and p[1] == run[-1][1] and p[2] == run[-1][2] + 1 and abs(p[0] - run[-1][0]) <= 8:
            run.append(p)
            continue
        if len(run) >= mn:
            r0 = run[0]
            out.append((len(run), r0[0] + 1, f'unrolled {len(run)} bytes: __memcpy({r0[3]} + {r0[4]:#x}, {r0[1]} + {r0[2]:#x}, {len(run)})'))
        run = [p] if p else []
    # post-increment loop
    posts = [o for o in ops if o[5]]
    seen = set()
    for (i, op, rt, b, off, post) in posts:
        if op != 'ldrb' or i in seen:
            continue
        grp = [o for o in posts if o[0] - i in range(0, 12)]
        ld = [o for o in grp if o[1] == 'ldrb' and o[3] == b]
        st = [o for o in grp if o[1] == 'strb']
        if not st:
            continue
        seen |= {o[0] for o in grp}
        dst = st[0][3]
        per = len(ld)
        cnt = None
        for j in range(i - 1, max(-1, i - 10), -1):
            m = MOV.match(lines[j])
            if m:
                cnt = _int(m.group(2))
                break
        last = max(o[0] for o in grp)
        tail = sum(1 for o in ops if o[1] == 'ldrb' and o[3] == b and not o[5] and last < o[0] <= last + 8)
        n = f'{cnt}*{per}+{tail} = {cnt * per + tail}' if cnt else f'?*{per}+{tail}'
        out.append(((cnt or 1) * per + tail, i + 1, f'loop {per} bytes/pass: __memcpy({dst}, {b}, {n})'))
    return [x for x in out if x[0] >= mn]


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    mn = int(a[a.index('--min') + 1]) if '--min' in a else 2
    if a[0] == '--all':
        r = json.load(open('build/eu/report.json'))
        names = sorted({f['name'] for u in r['units'] for f in u.get('functions', [])
                        if f.get('fuzzy_match_percent', 0) < 100})
        rows = []
        for n in names:
            h = hints(am.function_asm(n) or '', mn)
            if h:
                rows.append((sum(x[0] for x in h), n, h))
        for tot, n, h in sorted(rows, reverse=True):
            print(f'{n}: {tot} bytes  ' + ' | '.join(x[2] for x in h))
        print(len(rows), 'functions with byte copies')
        return
    for n in [x for x in a if not x.startswith('--') and not x.isdigit()]:
        h = hints(am.function_asm(n) or '', mn)
        print(n + ':' + ('' if h else ' none'))
        for b, ln, t in h:
            print(f'  line {ln}: {t}')


if __name__ == '__main__':
    main()
