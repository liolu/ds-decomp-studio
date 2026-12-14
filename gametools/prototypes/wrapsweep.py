"""wrapsweep.py NAME FILE.c [OUT.c] [--profile P] [--min-calls 2] : route the calls of each callee through a
`static inline` wrapper (one callee at a time, then all the improving ones together) and judge each variant.

Why: an inlined wrapper call costs mwcc 2.0 extra RAW pcodes at code generation (argument copies that the optimizer
removes later), and a new scheduling block starts when a statement begins with > 100 raw pcodes in the current block.
Original code that calls an SDK inline (MI_CpuCopy16 -> MIi_CpuCopy16, MI_CpuFill16 -> MIi_CpuClear16, GX_LoadBGPltt
-> ..., FX_ ... helpers) therefore has its block cuts at other statements than a draft that calls the out-of-line
function directly: the misses look like one call setup (`ldr/add/mov` of one call) scheduled in the order of its
neighbours one statement too early or too late, and no form of the statement itself changes them. Wrapping the callee
moves every later cut. Names `MIi_X` get the SDK wrapper name `MI_X`; other callees get `NAME_inl`.

Besides the file's profile it also judges the bare compiler (`2.0/sp1p5`, `1.2/sp3` ...) when the profile has `-flag`
options: a flag found by an earlier sweep often only compensated the missing wrapper.

Closed: Heroes of Mana func_ov120_020eaa64 (5 -> 0, HoM r60 c5, 2026-12-14): the draft called MIi_CpuCopy16 32 times
under `-flag no-opt_dead_assignments`; the matched sibling func_ov117_020e1b48 used `static inline MI_CpuCopy16`.
With the wrapper and plain 2.0/sp1p5 it matches (the flag gives 15). Technique id: inline-wrapper-blockcut.
Run from the game dir.
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PROTO = re.compile(r'^((?:extern\s+)?)([A-Za-z_][\w \t]*?[\s*]+)([A-Za-z_]\w*)\s*\(([^;{)]*)\)\s*;[ \t]*$', re.M)
SKIP = {'return', 'typedef', 'struct', 'union', 'enum', 'static', 'else', 'if', 'while', 'for', 'switch'}


def judge(name, text, prof, fname):
    # the studio's workbench, found from the game dir (cwd) like the other gametools
    wb = Path.cwd().parents[3] / 'studio' / 'gametools' / 'workbench.py'
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / fname
        f.write_text(text, encoding='utf-8')
        r = subprocess.run([sys.executable, str(wb), 'judge', '--profile', prof, name, str(f)],
                           capture_output=True, text=True)
    try:
        j = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 10 ** 9
    return 0 if j.get('match') else j.get('diffs', 10 ** 8)


def params(argtxt):
    a = argtxt.strip()
    if a in ('', 'void'):
        return [], []
    types, names = [], []
    for k, p in enumerate(a.split(',')):
        p = p.strip()
        if p == '...':
            return None, None
        m = re.match(r'^(.*?)([A-Za-z_]\w*)\s*$', p)
        if m and m.group(1).strip() and m.group(1).strip()[-1] in '* ' + 'abcdefghijklmnopqrstuvwxyz0123456789_' \
                and m.group(1).strip() not in ('', 'const', 'struct', 'unsigned', 'signed'):
            t = m.group(1).strip()
        else:
            t = p
        types.append(t)
        names.append('a%d' % k)
    return types, names


def wrap(text, m):
    ret, fn, argtxt = m.group(2).strip(), m.group(3), m.group(4)
    if fn in SKIP or ret.split()[0] in SKIP:
        return None
    types, names = params(argtxt)
    if types is None:
        return None
    w = 'MI_' + fn[4:] if fn.startswith('MIi_') else fn + '_inl'
    if re.search(r'\b' + re.escape(w) + r'\b', text):
        return None
    sig = ', '.join('%s %s' % (t, n) for t, n in zip(types, names)) or 'void'
    call = '%s(%s)' % (fn, ', '.join(names))
    body = ('    %s;\n' % call) if ret == 'void' else ('    return %s;\n' % call)
    helper = 'static inline %s %s(%s) {\n%s}\n' % (ret, w, sig, body)
    head, tail = text[:m.end()], text[m.end():]
    tail2 = re.sub(r'\b' + re.escape(fn) + r'\s*\(', w + '(', tail)
    if tail2 == tail:
        return None
    return head + '\n' + helper + tail2


def main():
    args = sys.argv[1:]
    prof, minc = None, 2
    if '--profile' in args:
        i = args.index('--profile'); prof = args[i + 1]; del args[i:i + 2]
    if '--min-calls' in args:
        i = args.index('--min-calls'); minc = int(args[i + 1]); del args[i:i + 2]
    if len(args) < 2:
        raise SystemExit(__doc__)
    name, src = args[0], Path(args[1])
    out = Path(args[2]) if len(args) > 2 else None
    text = src.read_text(encoding='utf-8')
    first = text.split('\n', 1)[0]
    if prof is None:
        prof = first[len('/* compiler:'):].split('*/')[0].strip() if first.startswith('/* compiler:') else '2.0/sp1p5'
    profs = [prof]
    if '-flag' in prof:
        bare = ' '.join(t for t in re.sub(r'-flag\s+\S+', '', prof).split())
        profs.append(bare)
    base = {p: judge(name, text, p, src.name) for p in profs}
    print('base', base)
    best = (min(base.values()), text, min(base, key=base.get))
    good = []
    for m in PROTO.finditer(text):
        fn = m.group(3)
        n = len(re.findall(r'\b' + re.escape(fn) + r'\s*\(', text[m.end():]))
        if n < minc:
            continue
        v = wrap(text, m)
        if v is None:
            continue
        for p in profs:
            vv = v.replace(first, '/* compiler: %s */' % p, 1) if first.startswith('/* compiler:') else v
            d = judge(name, vv, p, src.name)
            print('  wrap %-28s %-45s %s (calls %d)' % (fn, p, d, n))
            if d < base[p]:
                good.append(fn)
            if d < best[0]:
                best = (d, vv, p)
    if len(set(good)) > 1:
        v = text
        for fn in dict.fromkeys(good):
            m = next((m for m in PROTO.finditer(v) if m.group(3) == fn), None)
            if m:
                v = wrap(v, m) or v
        for p in profs:
            vv = v.replace(first, '/* compiler: %s */' % p, 1)
            d = judge(name, vv, p, src.name)
            print('  wrap all improving %-45s %s' % (p, d))
            if d < best[0]:
                best = (d, vv, p)
    print('best: %s diffs (%s)' % (best[0], best[2]))
    if out and best[1] != text:
        out.write_text(best[1], encoding='utf-8')
        print('written', out)


if __name__ == '__main__':
    main()
