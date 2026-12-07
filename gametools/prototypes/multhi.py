"""multhi.py NAME FILE.c | --dir DIR... : rewrite m2c's MULTU_HI / MULT_HI (high word of a 64-bit product).

m2c writes a division by a constant and a fixed-point product with MULTU_HI(a, b) / MULT_HI(a, b), which are defined
nowhere: mwcc compiles them as calls to an unknown function. auto_match._mult_hi rewrites
  `MULTU_HI(x, M) >> S`                                    -> `(u32) (x) / K`
  `(x >> 0x1F) + ((s32) (x + MULT_HI(M, x)) >> S)`         -> `(s32) x / K`    (and the form without `x +`)
  `((u32) (a * b) >> N) | (MULT_HI(a, b) << 32-N)`         -> `(s32) (((s64) a * b) >> N)`
  any other MULTU_HI / MULT_HI                             -> the 64-bit product written out
each K checked numerically. Judged against the original, kept when better (old -> .premulthi): as an unconditional
compile_fixes step it took 15 of 109 HoM drafts closer (one 32083 -> 81) but 9 further away.

Origin: Heroes of Mana r56 (2026-12-07), errfix triage: 109 drafts used them. Technique id: m2c-multhi."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

USES = re.compile(r'\bMULTU?_HI\(')


def convert(src):
    import auto_match as am
    if not USES.search(src):
        return None
    s = am._mult_hi(src)
    return s if s != src else None


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    s = convert(ctx['src'])
    if s is None: return {'result': 'skip', 'note': 'no MULTU_HI / MULT_HI'}
    sc = score(ctx['judge'](s))
    if sc == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': s, 'note': 'm2c-multhi'}
    if sc < score(ctx['base']): return {'result': 'better', 'diffs': sc - 1, 'profile': ctx['profile'], 'src': s, 'note': 'm2c-multhi'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'm2c-multhi {sc}'}


def one(name, f):
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    s = convert(src)
    if s is None:
        return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    b = score(hunt._judge((name, s, prof)))
    if b < a:
        Path(f).replace(f + '.premulthi')
        open(f, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + s)
        return f'{name}: BETTER {a} -> {b}'
    return f'{name}: {a} -> {b} kept old'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    hunt._init()
    if a[0] == '--dir':
        for d in a[1:]:
            for f in sorted(Path(d).glob('*.c')):
                if USES.search(f.read_text(encoding='utf-8-sig', errors='replace')):
                    print(one(f.stem, str(f)), flush=True)
    else:
        print(one(a[0], a[1]))
    import os; sys.stdout.flush(); os._exit(0)
