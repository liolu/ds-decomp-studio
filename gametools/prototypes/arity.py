"""arity.py NAME FILE.c|.cpp | --dir DIR... : calls whose argument count looks too small (hidden argument).

Two clues per call in FILE:
  decl  the largest parameter count any matched source (src/**) declares for that callee (build/hunt/arity.json,
        rebuilt when older than an hour)
  asm   in the target, the argument registers r0-r3 written between the previous `bl` (or the function start) and the
        `bl` to that callee: the highest one + 1 is a lower bound (r0 passed through untouched is not seen)
A call is reported when it passes fewer arguments than either clue. Report only: the value of the missing argument
must come from the target (the register it holds) or from a matched sibling's call.

Origin: Heroes of Mana r56 list21 (2026-12-08), func_ov112_020e4b44 had 25 register-rename diffs because
MIi_CpuCopy16 was declared with 2 arguments; with the third (`h.n`, as sibling func_ov113_020e3c0c passes) it
matched. Technique id: hidden-arg (r56 lever "hidden argument").
The asm clue also counts outgoing stack words (str to [sp, #k] k < 0x10, stmia sp) since HoM r59 b1b: 5th+ arguments."""
import json, os, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

IDX = Path('build/hunt/arity.json')
DECL = re.compile(r'^[ \t]*(?:extern\s+)?(?:static\s+)?(?:inline\s+)?[A-Za-z_][\w \t\*]*?[\s\*]([A-Za-z_]\w*)\s*\(([^()]*)\)\s*[;{]', re.M)
KW = {'if', 'while', 'for', 'switch', 'return', 'sizeof'}
CONDS = {'eq', 'ne', 'cs', 'cc', 'hs', 'lo', 'mi', 'pl', 'vs', 'vc', 'hi', 'ls', 'ge', 'lt', 'gt', 'le', 'al'}


def _nparams(s):
    s = s.strip()
    if not s or s == 'void':
        return 0
    if '...' in s:
        return None
    return s.count(',') + 1


def build():
    best = {}
    for p in list(Path('src').rglob('*.c')) + list(Path('src').rglob('*.cpp')):
        for m in DECL.finditer(p.read_text(encoding='utf-8', errors='replace')):
            if m.group(1) in KW:
                continue
            n = _nparams(m.group(2))
            if n is not None and n > best.get(m.group(1), -1):
                best[m.group(1)] = n
    IDX.parent.mkdir(parents=True, exist_ok=True)
    IDX.write_text(json.dumps(best), encoding='utf-8')
    return best


def load():
    if IDX.exists() and time.time() - IDX.stat().st_mtime < 3600:
        return json.loads(IDX.read_text(encoding='utf-8'))
    return build()


def _calls(src):
    """(callee, argc, line) of every call expression (declarations and definitions skipped)."""
    out = []
    for m in re.finditer(r'\b([A-Za-z_]\w*)\s*\(', src):
        name = m.group(1)
        if name in KW:
            continue
        line0 = src.rfind('\n', 0, m.start()) + 1
        before = src[line0:m.start()]
        if re.match(r'\s*(extern\s+|static\s+|inline\s+)*[A-Za-z_][\w\s\*]*[\s\*]$', before) and \
                not re.search(r'[=(,;]|return', before):
            continue  # declaration / definition
        depth, i, n, any_tok = 0, m.end(), 0, False
        while i < len(src):
            c = src[i]
            if c in '([{':
                depth += 1
            elif c in ')]}':
                if depth == 0:
                    break
                depth -= 1
            elif c == ',' and depth == 0:
                n += 1
            elif not c.isspace():
                any_tok = True
            i += 1
        out.append((name, n + 1 if any_tok else 0, src.count('\n', 0, m.start()) + 1))
    return out


def asm_args(name):
    """callee -> highest number of argument registers set before any of its `bl`s in the target."""
    import workbench as wb
    import auto_match as am
    try:
        wb.select_module(name)
    except (Exception, SystemExit):
        pass
    asm = am.function_asm(name) or ''
    # per window (previous call .. this call): ops as (written regs, read regs). An argument register is one whose
    # last write in the window is never read again before the call: a scratch r3 is written then read.
    res, win, stk = {}, [], set()
    for l in asm.splitlines():
        m = re.match(r'\s*(?:[0-9a-f]+:\s+)?(?:[0-9a-f]{8}\s+)?(\w+)\s+([^;@]*)', l)
        if not m:
            continue
        op, args = m.group(1), m.group(2)
        # a call is bl / blx / bl<cond> (4 letters); ble / blt / bls are plain branches
        if op in ('bl', 'blx') or (len(op) == 4 and op[:2] == 'bl' and op[2:] in CONDS):
            t = args.split()[-1] if args.split() else ''
            live = set()
            for r in range(4):
                for k in range(len(win) - 1, -1, -1):
                    w, rd = win[k]
                    if r in w:
                        if not any(r in rd2 for _, rd2 in win[k + 1:]):
                            live.add(r)
                        break
            n = max([r + 1 for r in live], default=0)
            if stk:  # stack arguments: 4 in registers + one per word up to the highest [sp, #k] stored
                n = max(n, 4 + max(stk) // 4 + 1)
            res[t] = max(res.get(t, 0), n)
            win, stk = [], set()
            continue
        # outgoing stack arguments: str/strh/strb to [sp] / [sp, #k] (k < 0x10), stmia sp / stmea sp (HoM r59 b1b:
        # m2c dropped the 5th/6th arguments of seven ov122 calls)
        ms = re.match(r'str\w*$', op) and re.search(r'\[sp(?:,\s*#(0x[0-9a-f]+|\d+))?\]', args)
        if ms:
            k = int(ms.group(1), 0) if ms.group(1) else 0
            if k < 0x10:
                stk.add(k)
        elif re.match(r'stm(?:ia|ea)?$', op) and re.match(r'\s*sp\s*,', args):
            nr = len(re.findall(r'r(?:\d+)|(?:ip|lr|fp)', args.split('{', 1)[-1]))
            stk.update(range(0, 4 * nr, 4))
        regs = [int(x) for x in re.findall(r'\br([0-3])\b', args)]
        if op.startswith(('str', 'cmp', 'cmn', 'tst', 'teq', 'push', 'stm')) or \
                (op.startswith('b') and not op.startswith('bic')):
            win.append((set(), set(regs)))
        elif op.startswith(('ldm', 'pop')):
            win.append((set(int(x) for x in re.findall(r'\br([0-3])\b', args.split('{', 1)[-1])), set()))
        else:
            d = re.match(r'\s*r([0-3])\b', args)
            rest = args[d.end():] if d else args
            win.append(({int(d.group(1))} if d else set(), set(int(x) for x in re.findall(r'\br([0-3])\b', rest))))
    return res


def check(name, f, decl=None):
    decl = decl if decl is not None else load()
    src = open(f, encoding='utf-8-sig', errors='replace').read()
    try:
        aa = asm_args(name)
    except Exception:
        aa = {}
    out = []
    for callee, n, line in _calls(src):
        d, a = decl.get(callee), aa.get(callee)
        why = []
        if d is not None and n < d:
            why.append(f'matched sources declare {d}')
        if a is not None and n < a:
            why.append(f'target sets r0-r{a - 1} before bl' if a <= 4 else f'target passes {a} (stack words) before bl')
        if why:
            out.append(f'{name}:{line}: {callee}() called with {n} args; ' + ', '.join(why))
    return out


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    decl = load()
    files = []
    if a[0] == '--dir':
        for d in a[1:]:
            files += [(p.stem, str(p)) for p in sorted(list(Path(d).glob('*.c')) + list(Path(d).glob('*.cpp')))]
    else:
        files = [(a[0], a[1])]
    for n, f in files:
        for l in check(n, f, decl):
            print(l, flush=True)
    sys.stdout.flush(); os._exit(0)
