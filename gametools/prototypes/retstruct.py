"""retstruct.py - ARM functions that return a three-word struct by value (`struct Ret3 { s32 type; s16 id; s32 value; }`).

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/retstruct.py [-j N] [--prof "2.0/sp1p5"] [--show NAME]

mwcc passes the address of the result in r0 (the C arguments start in r1), builds the struct on the stack and copies it at
each return: `add rX, sp, #N; ldm rX, {r0, r1, r2}; stm rOUT, {r0, r1, r2}`, with rOUT = the r0 of the entry. m2c shows a
void function with a hidden first argument and three copied words, which never compiles to an ldm / stm pair.
Here the copy is replaced in the asm by a marker call that takes the address of the struct, so m2c keeps the three slots,
and the marker becomes `return ret;`. The second word is written with str or strh: a union when a function does both.
Exact ones: build/hunt/versionsweep/found_ret.json (sweepcommit.py); the others go to abi_near[_ov].json as the best
draft, for `armsweep.py abisweep --near` and `armsweep.py rules`.
Why: Hotel Dusk (2026-12-24): 110 open functions, the event handlers of every overlay (`if (event == 0x41) ...`).
"""
import itertools, json, re, sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import abisweep  # noqa: E402
import armsweep  # noqa: E402,F401  (sets abisweep.distance to the ARM one)

COPY = re.compile(r'^(\s+)ldm (r\d+|ip|lr), \{r0, r1, r2\}[^\n]*\n\s+stm (r\d+|ip|lr), \{r0, r1, r2\}[^\n]*$', re.M)
MARK = 'func_ret3_marker'
STRUCT = {'s32': 's32 w1;', 's16': 's16 w1;', 'u16': 'u16 w1;', 'union': 'union {\n        s32 w;\n        s16 h;\n        u16 u;\n    } w1;'}


def marked(asm):
    """-> (asm with the copies as marker calls, offset of the struct) or None"""
    out = re.search(r'^\s+mov (\w+), r0\s*(?:;.*)?$', asm, re.M)
    if not out:
        return None
    at = set()

    def one(m):
        if m[3] != out[1]:
            return m[0]
        a = list(re.finditer(rf'^\s+add {m[2]}, sp, #(\w+)', asm[:m.start()], re.M))
        if not a:
            return m[0]
        at.add(int(a[-1][1], 0))
        return f'{m[1]}add r0, sp, #{a[-1][1]}\n{m[1].strip(chr(10))}bl {MARK}'
    new = COPY.sub(one, asm)
    return (new, at.pop()) if len(at) == 1 else None


def finish(src, off):
    """The m2c text with the marker -> [sources that return the struct]"""
    src = re.sub(rf'^.*\b{MARK}\([^)]*\);[^\n]*\n', lambda m: '' if m[0][0] not in ' ' else m[0], src, flags=re.M)
    head = re.search(r'^(?:static )?[\w ]+?[ *]+(func_\w+|\w+)\(([^;\n]*)\) \{$', src, re.M)
    if not head or MARK not in src:
        return []
    args = abisweep.split_args(head[2])
    if not args or not re.search(r'\barg0$', args[0].strip()) or re.search(r'\barg0\b', re.sub(rf'{MARK}\([^;]*;', '', src[head.end():])):
        return []
    src = f'{src[:head.start()]}struct Ret3 {head[1]}({", ".join(x.strip() for x in args[1:]) or "void"}) {{{src[head.end():]}'
    slots = [f'sp{off + 4 * k:X}' for k in range(3)]
    src = re.sub(rf'^    [\w ]+?[ *]+(?:{"|".join(slots)})(?:\[\w+\])?;[^\n]*\n', '', src, flags=re.M)
    for a, b in zip(slots, ('ret.w0', 'ret.w1', 'ret.w2')):
        src = re.sub(rf'\b{a}\b(?!\w)', b, src)
    src = re.sub(rf'^( *)(?:\w+ = )?(?:return )?(?:\(\w+[ *]*\) )?{MARK}\([^;\n]*\);(?:\n\s*return[^;\n]*;)?', r'\1return ret;', src, flags=re.M)
    src = re.sub(r'(ret\.w[02] = )(?!\(s32\))(?=[^;\n]*(?:&|\barg|data_|func_|temp_|var_))', r'\1(s32) ', src)
    src = re.sub(r'(?<=\) \{\n)', '    struct Ret3 ret;\n', src, count=1) if 0 else re.sub(r'(^struct Ret3 [^\n]*\{\n)', r'\1    struct Ret3 ret;\n', src, count=1, flags=re.M)
    return [src]


def typed(src, asm, off):
    """The second word: s32, s16, u16 or both."""
    out = []
    o = rf'\[sp, #0x{off + 4:x}\]'
    wide, half = re.findall(rf'\bstr(\w\w)? \w+, {o}', asm), re.findall(rf'\bstrh(\w\w)? \w+, {o}', asm)
    order = [m[1] for m in re.finditer(rf'\b(str|strh)(?:eq|ne|hs|lo|mi|pl|hi|ls|ge|lt|gt|le)? \w+, {o}', asm)]
    sets = list(re.finditer(r'\bret\.w1\b', src))
    head = lambda k: f'struct Ret3 {{\n    s32 w0;\n    {STRUCT[k]}\n    s32 w2;\n}};\n'  # noqa: E731
    put = lambda k, s: s.replace('#include "m2c.h"\n', '#include "m2c.h"\n' + head(k), 1)  # noqa: E731
    if not (wide and half):
        return [put(k, src) for k in (('s16', 'u16') if half else ('s32', 's16'))]
    kinds = [dict(str='.w', strh='.h')[x] for x in order]
    tries = [kinds] if len(kinds) == len(sets) else []
    if len(sets) <= 6:
        tries += [list(x) for x in itertools.product(('.w', '.h'), repeat=len(sets))]
    for k in tries[:65]:
        s = src
        for m, x in reversed(list(zip(sets, k))):
            s = s[:m.end()] + x + s[m.end():]
        out.append(put('union', s))
    return list(dict.fromkeys(out))


def draft(job):
    """(function, asm) -> [(name, size, addr, source)]"""
    f, asm = job
    x = marked(asm)
    if not x:
        return f[0], []
    new, off = x
    arity, returns, _, maybe, stack = abisweep.ABI
    arity[MARK], returns[MARK] = 1, False
    out = []
    try:
        for s in [v[3] for v in abisweep.variants((f, new, None))]:
            for t in finish(s, off):
                out += typed(t, asm, off)
    except Exception as e:  # noqa: BLE001 - one odd function must not end the run
        print('draft', f[0], repr(e)[:200], flush=True)
    return f[0], [(*f, s) for s in dict.fromkeys(out)]


def main():
    import subprocess
    import workbench as wb
    opt = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    ver, _, extra = opt.get('--prof', '2.0/sp1p5').partition(' ')
    am, vs, jobs = abisweep.am, abisweep.vs, int(opt.get('-j', 8))
    tags = {f[0]: (f, '') for f in vs.candidates()}
    tags.update({f[0]: (f, '_ov') for f in vs.overlay_candidates()})
    asm = {n: a for n, a in vs.asm_index(tags).items() if marked(a)}
    done = {x[0] for x in json.loads((vs.OUT / 'found_ret.json').read_text(encoding='utf-8'))} if (vs.OUT / 'found_ret.json').exists() else set()
    todo = [(tags[n][0], a) for n, a in asm.items() if n not in done and opt.get('--show', n) == n]
    print(len(todo), 'functions return a struct', sum(f[1] for f, _ in todo), 'bytes', flush=True)
    whole = {}
    d = json.loads((abisweep.HUNT / 'abi.json').read_text(encoding='utf-8'))
    pre = subprocess.run(['gcc', '-E', '-P', '-I', str(am.ROOT / 'include'), '-x', 'c', str(am.ROOT / 'include' / 'm2c.h')],
                         capture_output=True, text=True, check=True).stdout
    with Pool(jobs, initializer=abisweep.init, initargs=((d['arity'], d['returns'], pre, d.get('maybe', {}), d['stack']),)) as p:
        whole = dict(p.imap_unordered(draft, todo))
        if '--show' in opt:
            n = opt['--show']
            print(marked(asm[n])[0], *[x[3] for x in whole[n][:2]], sep='\n----\n')
        targets = {}
        for f, _ in todo:
            if f[0] in vs.TARGET:
                targets[f[0]] = vs.TARGET[f[0]]
        items = [x for v in whole.values() for x in v]
        parts = [items[i:i + 80] for i in range(0, len(items), 80)]
        best = {}
        for part, res in zip(parts, p.imap(abisweep.judge_part, [(q, (ver, extra), abisweep._c_flags, {k: targets[k] for k in {y[0] for y in q} if k in targets}) for q in parts])):
            for it, (bad, _) in zip(part, res):
                if bad is not None and bad < best.get(it[0], (99999,))[0]:
                    best[it[0]] = (bad, it)
    print(f'{len(items)} variants, no draft {[n for n, v in whole.items() if not v]}, does not compile {[n for n, v in whole.items() if v and n not in best]}')
    print('distances', sorted(b[0] for b in best.values()))
    if '--show' in opt:
        return
    found = [b[1] for b in best.values() if not b[0]]
    out = vs.OUT / 'found_ret.json'
    old = json.loads(out.read_text(encoding='utf-8')) if out.exists() else []
    out.write_text(json.dumps(old + found), encoding='utf-8')
    for tag in ('', '_ov'):
        near = abisweep.HUNT / f'abi_near{tag}.json'
        mine = {n: b for n, b in best.items() if tags[n][1] == tag}
        rows = json.loads(near.read_text(encoding='utf-8')) if near.exists() else []
        have = {x[0]: x[1] for x in rows}
        mine = {n: b for n, b in mine.items() if not b[0] or b[0] < have.get(n, 99999)}
        near.write_text(json.dumps([x for x in rows if x[0] not in mine] + [(n, b[0], b[1][1], b[1][2], b[1][3], False) for n, b in mine.items() if b[0]]), encoding='utf-8')
    print(f'{len(found)} exact, {sum(x[1] for x in found)} bytes')


if __name__ == '__main__':
    main()
