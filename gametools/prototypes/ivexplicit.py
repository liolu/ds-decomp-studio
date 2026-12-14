"""ivexplicit.py NAME FILE.c [--n 300] [--no-perm] : write the compiler's strength-reduced induction variable by hand.

Run from the game dir. For each loop `for (V = 0; V < X; V++)` of FILE.c whose body uses `V * C` (C a literal),
it replaces every `V * C` in the body by a new local `k` (declared `s32 k;` right after V's declaration), rewrites
the header as `for (V = 0, k = 0; V < X; k += C, V++)` and as `... ; V++, k += C)`, judges both with the file's
`/* compiler: */` profile and then runs declperm.py (random orders, -j 1) on each, since the new local changes the
vreg numbering and the best declaration order with it. Files: FILE.ivN.c (+ FILE.ivN.best.c from declperm).

Why: mwcc 2.0 colours vregs by index; the strength-reduced `i*C` temp gets a late index and so a register the
target gave to another local (Put_MissionGameOver: k in r4, q in sl; target the other way round). A user local
`k` gets an early index; alone it was worse (32 diffs) because the other locals had to move too: declperm took
it to 4 and the increment order `k += C, i++` (add k before add i) closed it.
Closed: Put_MissionGameOver (HoM r60 c6, 2.0/sp1p5 -profile). Technique id: explicit-iv-declperm.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

GT = Path(__file__).resolve()
for up in GT.parents:
    if (up / 'studio' / 'gametools' / 'workbench.py').exists():
        GT = up / 'studio' / 'gametools'
        break
WB = GT / 'workbench.py'
DECLPERM = GT / 'prototypes' / 'declperm.py'


def judge(name, prof, fn):
    r = subprocess.run([sys.executable, str(WB), 'judge', '--profile', prof, name, fn], capture_output=True,
                       text=True, env=dict(os.environ, WB_FULL='0'), timeout=150)
    try:
        j = json.loads(r.stdout[r.stdout.index('{'):])
        return j.get('status'), j.get('diffs')
    except Exception:
        return 'ERR', None


def body_span(s, i):
    """index of the `{` after position i and of its matching `}`"""
    a = s.index('{', i)
    d = 0
    for j in range(a, len(s)):
        d += {'{': 1, '}': -1}.get(s[j], 0)
        if d == 0:
            return a, j
    raise ValueError('unbalanced')


def variants(s):
    out = []
    for m in re.finditer(r'for \((\w+) = 0; \1 < ([^;]+); \1\+\+\)', s):
        v = m.group(1)
        a, b = body_span(s, m.end())
        body = s[a:b]
        cs = set(re.findall(r'\b' + v + r' \* (0x[0-9a-fA-F]+|\d+)\b', body))
        for c in cs:
            nb = re.sub(r'\b' + v + r' \* ' + c + r'\b', 'k', body)
            for inc in (f'k += {c}, {v}++', f'{v}++, k += {c}'):
                hdr = f'for ({v} = 0, k = 0; {v} < {m.group(2)}; {inc})'
                t = s[:m.start()] + hdr + s[m.end():a] + nb + s[b:]
                t, n = re.subn(r'(\n\s+s32 ' + v + r';\n)', r'\1    s32 k;\n', t, count=1)
                if n:
                    out.append((f'{v}*{c} [{inc}]', t))
    return out


def main():
    args = sys.argv[1:]
    name, fn = args[0], args[1]
    nperm = args[args.index('--n') + 1] if '--n' in args else '300'
    s = Path(fn).read_text()
    m = re.search(r'/\* compiler: (.*?) \*/', s)
    prof = args[args.index('--profile') + 1] if '--profile' in args else (m.group(1) if m else '2.0/sp1p5')
    if not m:
        s = f'/* compiler: {prof} */\n' + s
    print('base', judge(name, prof, fn))
    for i, (tag, t) in enumerate(variants(s)):
        out = fn[:-2] + f'.iv{i}.c'
        Path(out).write_text(t)
        print(i, tag, judge(name, prof, out), flush=True)
        if '--no-perm' not in args:
            r = subprocess.run([sys.executable, str(DECLPERM), name, out, '--n', nperm, '-j', '1'],
                               capture_output=True, text=True)
            print('   declperm:', ' | '.join(r.stdout.strip().splitlines()[-2:]), flush=True)


if __name__ == '__main__':
    main()
