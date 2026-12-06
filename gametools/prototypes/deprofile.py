"""deprofile.py NAME FILE.c | --dir DIR... : turn m2c's explicit profiler calls into the -profile compiler option.

m2c decompiles the `-profile` prologue/epilogue (`push {r0,lr}; ldr r0,=X; bl __PROFILE_ENTRY; pop {r0,lr}` ...
`bl __PROFILE_EXIT`) as calls in the C: `temp_r0 = __PROFILE_ENTRY(&data_X);` and `__PROFILE_EXIT();`. Compiled
like that, the calls are emitted twice (or the profile is missing). This removes them: `V = __PROFILE_ENTRY(...);`
becomes `V = <first parameter>;` (pop {r0} gives r0 back), a bare call is deleted, their declarations too, and the
profile line gets `-profile`. Judged against the original; written back (old file -> .predp) only when better.

Origin: Heroes of Mana r55 (2026-12-06): 32 r55 dir files (raw m2c drafts of big functions) still called
__PROFILE_ENTRY; a list16 agent flagged SetOneFlyArmWork. Technique id: deprofile."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt  # noqa: E402

CALL = re.compile(r'__PROFILE_(?:ENTRY|EXIT)\s*\(')


def convert(src, name, prof):
    if not CALL.search(src):
        return None, prof
    sp = hunt.body_span(src, name)
    if not sp:
        return None, prof
    hs, bs = sp[0], sp[1]
    head = src[hs:bs]
    first = None
    pm = re.search(rf'\b{re.escape(name)}\s*\(([^)]*)\)', head)
    if pm and pm.group(1).strip() not in ('', 'void'):
        first = re.findall(r'([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*$', pm.group(1).split(',')[0].strip())
        first = first[0] if first else None
    s = src
    # declarations (prototypes) of the profiler functions
    s = re.sub(r'^[A-Za-z_][^\n;{}=]*\b__PROFILE_(?:ENTRY|EXIT)\s*\([^)]*\)\s*;[^\n]*\n', '', s, flags=re.M)
    # assignment of the entry call: r0 is the first argument again after `pop {r0, lr}`
    s = re.sub(r'^(\s*)([A-Za-z_]\w*)\s*=\s*(?:\([^)]*\)\s*)?__PROFILE_ENTRY\s*\([^;]*\)\s*;[^\n]*\n',
               lambda m: f'{m.group(1)}{m.group(2)} = {first};\n' if first else '', s, flags=re.M)
    s = re.sub(r'^\s*(?:\(void\)\s*)?__PROFILE_(?:ENTRY|EXIT)\s*\([^;]*\)\s*;[^\n]*\n', '', s, flags=re.M)
    if CALL.search(s):
        return None, prof
    p = prof or '2.0/sp1p5'
    if '-profile' not in p.split():
        v, _, rest = p.partition(' ')
        p = f'{v} -profile {rest}'.strip()
    return s, p


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def proto_run(ctx):
    s, p = convert(ctx['src'], ctx['name'], ctx['profile'])
    if s is None: return {'result': 'skip', 'note': 'no explicit __PROFILE_ calls'}
    r = ctx['judge'](s, p) if ctx['judge'].__code__.co_argcount > 1 else ctx['judge'](s)
    sc = score(r)
    if sc == 0: return {'result': 'ok', 'diffs': 0, 'profile': p, 'src': s, 'note': 'deprofile'}
    if sc < score(ctx['base']): return {'result': 'better', 'diffs': sc - 1, 'profile': p, 'src': s, 'note': 'deprofile'}
    return {'result': 'fail', 'diffs': ctx['base'].get('diffs'), 'profile': ctx['profile'], 'note': f'deprofile {sc}'}


def one(name, f):
    raw = open(f, encoding='utf-8-sig', errors='replace').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    prof, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    s, p = convert(src, name, prof)
    if s is None:
        return f'{name}: skip'
    a = score(hunt._judge((name, src, prof)))
    b = score(hunt._judge((name, s, p)))
    if b < a:
        Path(f).replace(f + '.predp')
        open(f, 'w', encoding='utf-8', newline='\n').write(f'/* compiler: {p} */\n' + s)
        return f'{name}: BETTER {a} -> {b} ({p})'
    return f'{name}: {a} -> {b} kept old'


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    hunt._init()
    if a[0] == '--dir':
        for d in a[1:]:
            for f in sorted(Path(d).glob('*.c')):
                if CALL.search(f.read_text(encoding='utf-8-sig', errors='replace')):
                    print(one(f.stem, str(f)), flush=True)
    else:
        print(one(a[0], a[1]))
    import os; sys.stdout.flush(); os._exit(0)
