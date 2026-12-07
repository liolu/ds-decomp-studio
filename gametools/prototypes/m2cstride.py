"""m2cstride.py NAME FILE.c | --dir DIR... : fix m2c's byte offsets on `M2C_UNK` globals.

m2c declares unknown globals `extern M2C_UNK data_X;` (M2C_UNK = s32 in include/m2c.h) and writes a byte offset from
one as `&data_X + E`: C scales that by 4 (`ldr rX, [rY, r4, lsl #2]` where the target has `[rY, r4]`), so every
raw m2c draft that indexes a struct array that way is a size miss no tweak can fix. This writes `(s8 *)&data_X + E`
(and `&data_X - E`) for every M2C_UNK global, judged against the original and kept when better (old -> .prestride).

Origin: Heroes of Mana r55 (2026-12-07): lists 17 and 28 agents found it by hand (func_ov112_020e2b3c `lsl #4`
where the target has `lsl #2`; all 10 raw drafts of list 28). Technique id: m2c-stride."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

UNK = re.compile(r'^extern\s+M2C_UNK\s+([A-Za-z_]\w*)\s*;', re.M)


def convert(src):
    names = UNK.findall(src)
    if not names:
        return None
    s = src
    for g in names:
        s = re.sub(rf'(?<![\w)])&\s*{g}\s*([+-])(?!=)', rf'(s8 *)&{g} \1', s)
    return s if s != src else None


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    s = convert(ctx['src'])
    if s is None: return {'result': 'skip', 'note': 'no `&M2C_UNK + offset`'}
    sc = score(ctx['judge'](s))
    if sc == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': s, 'note': 'm2c-stride'}
    if sc < score(ctx['base']): return {'result': 'better', 'diffs': sc - 1, 'profile': ctx['profile'], 'src': s, 'note': 'm2c-stride'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'm2c-stride {sc}'}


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
        Path(f).replace(f + '.prestride')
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
                if UNK.search(f.read_text(encoding='utf-8-sig', errors='replace')):
                    print(one(f.stem, str(f)), flush=True)
    else:
        print(one(a[0], a[1]))
    import os; sys.stdout.flush(); os._exit(0)
