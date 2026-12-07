"""countcast.py NAME FILE.c | --dir DIR... : the type of a countdown loop test picks the branch.

mwcc picks the loop-closing branch from what it knows of the counter's range: `do {...} while (--k != 0);` with
`u32 k` gives `bhi`, with `s32 k` `bgt`; the target's `bne` only came from `while ((s32)--k != 0);` (HoM r56 list1
func_ov123_020ab624, 1 diff -> MATCH, technique id countdown-cast-ne). Every countdown test of FILE gets each form
in turn (m2c's `k -= 1; } while (k != 0);` too): `(s32)--k != 0`, `(u32)--k != 0`, `--k != 0`, `--k`, `(s32)k-- != 0`, `k-- != 0`, `k--`, `--k > 0`; the
best variant (judged) is kept when better (old -> .precount)."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

# `while (TEST)` / `for (...; TEST; ...)` where TEST decrements a plain variable
TEST = re.compile(r"(?<=while \()\s*(?:\((?:s32|u32|int)\)\s*)?(--\s*(\w+)|(\w+)\s*--)\s*(?:(!=|>)\s*0)?\s*(?=\))")


def variants(src):
    out = []
    for m in TEST.finditer(src):
        k = m.group(2) or m.group(3)
        pre = m.group(2) is not None
        forms = ([f"(s32)--{k} != 0", f"(u32)--{k} != 0", f"--{k} != 0", f"--{k}", f"--{k} > 0", f"(s32)--{k} > 0"]
                 if pre else [f"(s32){k}-- != 0", f"(u32){k}-- != 0", f"{k}-- != 0", f"{k}--", f"(s32){k}-- > 0"])
        for f in forms:
            v = src[:m.start()] + f + src[m.end():]
            if v != src:
                out.append(v)
    # m2c's form: `k -= 1; } while (k != 0);` -> `} while (FORM);` (10 HoM near misses had it, none had `--k`)
    for m in M2C.finditer(src):
        k = m.group(1)
        for f in (f"(s32)--{k} != 0", f"(u32)--{k} != 0", f"--{k} != 0", f"--{k} > 0", f"(s32)--{k} > 0"):
            out.append(src[:m.start()] + m.group(2) + f"while ({f})" + src[m.end():])
    return out


M2C = re.compile(r"[ \t]*(\w+) (?:-= 1|= \1 - 1);[ \t]*\n(\s*\}\s*)while \(\(?(?:\w+\) )?\1 != 0\)")


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    vs = variants(ctx['src'])
    if not vs: return {'result': 'skip', 'note': 'no countdown loop test'}
    best, bsrc = score(ctx['base']), None
    for v in vs:
        s = score(ctx['judge'](v))
        if s == 0: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'src': v, 'note': 'countdown-cast'}
        if s < best: best, bsrc = s, v
    if bsrc: return {'result': 'better', 'diffs': best - 1, 'profile': ctx['profile'], 'src': bsrc, 'note': 'countdown-cast'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'countdown-cast {len(vs)} forms'}


def one(name, f):
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    vs = variants(src)
    if not vs:
        return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    best, bsrc = a, None
    for v in vs:
        s = score(hunt._judge((name, v, prof)))
        if s < best:
            best, bsrc = s, v
        if s == 0:
            break
    if bsrc:
        Path(f).replace(f + '.precount')
        open(f, 'w', encoding='utf-8', newline='\n').write((f'/* compiler: {prof} */\n' if prof else '') + bsrc)
        return f'{name}: BETTER {a} -> {best}' + (' MATCH' if best == 0 else '')
    return f'{name}: {a}, {len(vs)} forms, none better'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    hunt._init()
    if a[0] == '--dir':
        for d in a[1:]:
            for f in sorted(Path(d).glob('*.c')):
                t = f.read_text(encoding='utf-8-sig', errors='replace')
                if TEST.search(t) or M2C.search(t):
                    print(one(f.stem, str(f)), flush=True)
    else:
        print(one(a[0], a[1]))
    import os; sys.stdout.flush(); os._exit(0)
