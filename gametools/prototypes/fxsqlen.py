"""fxsqlen.py NAME DIM [--profile P] [--max N] : hand-rolled fx32 squared length, `f(sum hi*hi + (sum 2*lo*hi) >> 16)`,
rewritten with one static inline helper per term (hi2(a) = (s16)(a>>16)^2, lo2(a) = ((u16)a * (s16)(a>>16)) << 1)
and judged over every leaf order / tree shape, with the lo sum flat inside the call or first in a local.

Why: written as one flat expression (m2c draft), mwcc CSEs the (s16)(v>>16) of each component into one vreg and
colours it early (ldm / wrong smulbb-mla split, 16 diffs on 22 instructions). Each inline call gets fresh argument
vregs, which moves the colouring order and lets the hi terms split smulbb/mla like the target.
Result: HoM func_ov004_020b94fc 16 -> 6 diffs (`hi2(v[0]) + (hi2(v[1]) + ((lo2(v[1]) + lo2(v[0])) >> 16))`, profile
2.0/sp1p5 -flag no-opt_arithtransformation -flag no-opt_dead_assignments); not better on the 3D sibling
func_ov004_020b9554 (best 15 stays the s16/u16 locals version). Not a match: what is left is r0/r1 colouring of
the two partial sums. DIM = number of s32 components read from the pointer argument (2 or 3).
Writes build/hunt/r60/c11/t/fxsqlen_NAME.c (best). Run from the game dir.
"""
import itertools, json, subprocess, sys

a = sys.argv[1:]
NAME, DIM = a[0], int(a[1])
PROF = a[a.index('--profile') + 1] if '--profile' in a else \
    '2.0/sp1p5 -flag no-opt_arithtransformation -flag no-opt_dead_assignments'
MAXN = int(a[a.index('--max') + 1]) if '--max' in a else 100000
HELP = ('static inline s32 hi2(s32 a) { s16 h = a >> 16; return h * h; }\n'
        'static inline s32 lo2(s32 a) { return ((u16)a * (s16)(a >> 16)) << 1; }\n')


def trees(leaves):
    if len(leaves) == 1:
        yield leaves[0]
        return
    for k in range(1, len(leaves)):
        for l in trees(leaves[:k]):
            for r in trees(leaves[k:]):
                yield '(%s + %s)' % (l, r)


def judge(src):
    f = 'build/hunt/r60/c11/t/fxsqlen_try.c'
    open(f, 'w').write(src)
    out = subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', PROF,
                          NAME, f], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except Exception:
        return 9999
    return 0 if d.get('match') else (d.get('diffs') if d.get('status') == 'near' else 1000 + (d.get('diffs') or 0))


best = (9999, None)
n = 0
for lp in itertools.permutations(range(DIM)):
    lo = ' + '.join('lo2(v[%d])' % i for i in lp)
    for local in (False, True):
        lterm = '(lo >> 16)' if local else '((%s) >> 16)' % lo
        for hp in itertools.permutations(range(DIM)):
            leaves = ['hi2(v[%d])' % i for i in hp]
            for t in trees(leaves + [lterm]):
                body = ('    s32 lo = %s;\n' % lo if local else '') + '    return func_ov004_020b914c(%s);\n' % t
                src = '/* compiler: %s */\n#include "m2c.h"\ns32 func_ov004_020b914c(s32);\n%ss32 %s(s32 *v) {\n%s}\n' % (
                    PROF, HELP, NAME, body)
                s = judge(src)
                n += 1
                print(s, lp, local, t, flush=True)
                if s < best[0]:
                    best = (s, src)
                    open('build/hunt/r60/c11/t/fxsqlen_%s.c' % NAME, 'w').write(src)
                if s == 0 or n >= MAXN:
                    print('best', best[0]); sys.exit()
print('best', best[0])
