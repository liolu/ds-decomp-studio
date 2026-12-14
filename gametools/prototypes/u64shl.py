"""u64shl.py NAME FILE.c OUT.c [--profile P] [--lines A-B]

Rewrites each `OPERAND >> K` (0 < K < 32) as `(OPERAND << (32 - K)) >> 32` (and each `(OPERAND << K) >> 32` back as
`OPERAND >> (32 - K)`), one site at a time then all sites together, judges every variant with workbench.py judge and
writes the best to OUT.c.

Why: on a u64 value (e.g. an LCG `x >> 32` result) mwcc expands `v >> K` low word as
    lsr rD, lo, #K ; orr rD, rD, hi, lsl #(32-K)          (lo first, the hi shift fused into the orr)
but the high word of `v << (32-K)` (same bits once you take >> 32) as
    lsl rD, hi, #(32-K) ; orr rD, rD, lo, lsr #K          (hi first, separate lsl the scheduler can hoist)
The expansion happens after CSE, so the lsl is not merged between two uses either (the explicit C
`(hi << 16) | (lo >> 16)` gets its lsl CSEd). When the target has the separate `lsl rX, rHI, #n` + `orr .., lsr #m`
shape, the source was a left shift + >> 32.
Closed: HoM func_ov123_0206b2e0 (r60 c9: `val = (rnd() << 16) >> 32;`, 9 diffs -> match, 1.2/sp2p3).
Harmless on 32-bit operands (the variant just fails to judge better). Run from the game dir.
"""
import argparse, json, re, subprocess, sys
from pathlib import Path

WB = str(Path('../../../../studio/gametools/workbench.py'))


def judge(name, prof, path):
    out = subprocess.run([sys.executable, WB, 'judge', '--profile', prof, name, str(path)],
                         capture_output=True, text=True).stdout
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except Exception:
        return 99999
    if d.get('match'):
        return 0
    return d.get('diffs', 999) + (0 if d.get('status') == 'near' else 1000)


def operand_start(s, end):
    """start index of the primary expression ending at s[end-1] (identifier, call, [], (), ->, .)."""
    i = end
    while i > 0 and s[i - 1] == ' ':
        i -= 1
    while True:
        if i > 0 and s[i - 1] in ')]':
            close = s[i - 1]; open_ = '(' if close == ')' else '['
            depth = 0; j = i - 1
            while j >= 0:
                if s[j] == close: depth += 1
                elif s[j] == open_:
                    depth -= 1
                    if depth == 0: break
                j -= 1
            i = j
            continue
        m = re.search(r'[A-Za-z_0-9]+$', s[:i])
        if m:
            i = m.start()
            if i >= 2 and s[i - 2:i] == '->': i -= 2; continue
            if i >= 1 and s[i - 1] == '.': i -= 1; continue
        break
    return i


def sites(lines, lo, hi):
    out = []
    for n in range(lo, hi + 1):
        s = lines[n]
        for m in re.finditer(r'>>\s*(\d+)\b', s):
            k = int(m.group(1))
            if 0 < k < 32 and not re.search(r'<<\s*\d+\s*\)\s*$', s[:m.start()]):
                st = operand_start(s, m.start())
                if st < m.start() and s[st:m.start()].strip():
                    out.append((n, st, m.end(), f'({s[st:m.start()].strip()} << {32 - k}) >> 32'))
        for m in re.finditer(r'\(([^()]+(?:\([^()]*\))*)\s*<<\s*(\d+)\)\s*>>\s*32\b', s):
            out.append((n, m.start(), m.end(), f'{m.group(1).strip()} >> {32 - int(m.group(2))}'))
    return out


def apply(lines, chosen):
    L = list(lines)
    for n, a, b, rep in sorted(chosen, key=lambda t: (t[0], -t[1])):
        L[n] = L[n][:a] + rep + L[n][b:]
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name'); ap.add_argument('file'); ap.add_argument('out')
    ap.add_argument('--profile'); ap.add_argument('--lines')
    a = ap.parse_args()
    lines = Path(a.file).read_text().splitlines(keepends=True)
    prof = a.profile or lines[0].split('compiler:')[1].split('*/')[0].strip()
    lo, hi = 1, len(lines) - 1
    if a.lines:
        lo, hi = [int(x) - 1 for x in a.lines.split('-')]
    S = sites(lines, lo, hi)
    tmp = Path(a.out).with_suffix('.u64tmp' + Path(a.file).suffix)
    base = judge(a.name, prof, a.file)
    best = (base, lines, 'original')
    print(f'base {base}, {len(S)} sites')
    trials = [([s], f'line {s[0] + 1}: {s[3]}') for s in S]
    if len(S) > 1:
        trials.append((S, 'all sites'))
    for chosen, label in trials:
        L = apply(lines, chosen)
        tmp.write_text(''.join(L))
        d = judge(a.name, prof, tmp)
        print(f'{d:6d}  {label}')
        if d < best[0]:
            best = (d, L, label)
    tmp.unlink(missing_ok=True)
    Path(a.out).write_text(''.join(best[1]))
    print(f'best {best[0]} ({best[2]}) -> {a.out}')


if __name__ == '__main__':
    main()
