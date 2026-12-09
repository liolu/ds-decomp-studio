"""voidsweep.py NAME FILE.c [OUT.c] [--profile P] : declare each non-void callee prototype `void` (one at a time, then
all of them) and each void callee `s32` (one at a time), judge each variant and keep the best.

An unused call result still costs one raw pcode in mwcc 2.0's code generator, and a new scheduling block starts when
a statement begins with more than 100 raw pcodes in the current one. So a callee declared with a return value
(`M2C_UNK f();`, `s32 f();`) whose result is never used can move a block cut by one statement: the misses look like
one misplaced `mov` or a swapped store, and no source form of the statement itself changes them
(technique void-callee-blockcut: HoM func_ov117_020ea064 7 -> 0, func_ov122_0205b384 2 -> 0, putOne_FlyArm needed the
same one-pcode saving).
A prototype is changed only when every call to it in FILE ignores the result (a call used as a value would not
compile as void). Runs `workbench.py judge` (FILE's profile by default); run from the game dir.
Technique id: void-callee-blockcut. Origin: Heroes of Mana r59 (2026-12-09).
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PROTO = re.compile(r'^([ \t]*(?:extern\s+)?)((?:M2C_UNK|s32|u32|int|s16|u16|u8|s8|void\s*\*|[A-Za-z_]\w*\s*\*)\s*)'
                   r'([A-Za-z_]\w*)(\s*\([^;{]*\)\s*;)', re.M)
VPROTO = re.compile(r'^([ \t]*(?:extern\s+)?)(void\s+)([A-Za-z_]\w*)(\s*\([^;{]*\)\s*;)', re.M)
KEEP = {'return', 'typedef', 'struct', 'union', 'enum', 'static', 'else'}


def unused_only(text: str, name: str, decl_end: int) -> bool:
    """Every call of NAME after its prototype is a statement of its own (`name(...);` at the start of a statement)."""
    body = text[decl_end:]
    calls = [m.start() for m in re.finditer(r'\b' + re.escape(name) + r'\s*\(', body)]
    if not calls:
        return False
    for c in calls:
        before = body[:c].rstrip()
        if before and before[-1] not in ';{}:)' and not before.endswith('else'):
            return False
        if before.endswith(')'):  # `if (x) f();` is fine, `(cast)f()` is not: look for a control keyword
            k = before.rfind('(')
            depth, i = 0, len(before) - 1
            while i >= 0:
                if before[i] == ')':
                    depth += 1
                elif before[i] == '(':
                    depth -= 1
                    if depth == 0:
                        break
                i -= 1
            if not re.search(r'\b(if|while|for)\s*$', before[:i]):
                return False
    return True


def judge(name: str, text: str, prof: str, fname: str) -> int:
    wb = Path(__file__).resolve().parent.parent / 'workbench.py'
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


def main() -> None:
    args = sys.argv[1:]
    prof = None
    if '--profile' in args:
        i = args.index('--profile')
        prof = args[i + 1]
        del args[i:i + 2]
    if len(args) < 2:
        raise SystemExit(__doc__)
    name, src = args[0], Path(args[1])
    text = src.read_text(encoding='utf-8')
    if prof is None:
        prof = text.split('\n', 1)[0][len('/* compiler:'):].split('*/')[0].strip() \
            if text.startswith('/* compiler:') else '2.0/sp1p5'
    cands = []
    for m in PROTO.finditer(text):
        ret, callee = m.group(2).strip(), m.group(3)
        if callee == name or ret.split()[0] in KEEP or ret == 'void':
            continue
        if unused_only(text, callee, m.end()):
            cands.append((m.start(2), m.end(2), callee, 'void '))
    # the inverse (HoM r59 b28 func_ov120_020ee458 8 -> 0): a void callee declared `s32` adds the one pcode of an
    # unused result per call, which moves a block cut the other way
    for m in VPROTO.finditer(text):
        callee = m.group(3)
        if callee != name and re.search(r'\b' + re.escape(callee) + r'\s*\(', text[m.end():]):
            cands.append((m.start(2), m.end(2), callee, 's32 '))
    if not cands:
        raise SystemExit('no callee prototype to retype')

    def variant(sel):
        out = text
        for a, b, _c, new in sorted(sel, reverse=True):
            out = out[:a] + new + out[b:]
        return out
    base = judge(name, text, prof, src.name)
    print(f'  as is: {base}', flush=True)
    best = (base, [])
    to_void = [c for c in cands if c[3] == 'void ']
    for c in cands + ([None] if len(to_void) > 1 else []):
        sel = to_void if c is None else [c]
        d = judge(name, variant(sel), prof, src.name)
        print(f'  {"all" if c is None else c[2] + " -> " + c[3].strip()}: {d}', flush=True)
        if d < best[0]:
            best = (d, sel)
    print(f'best: {", ".join(c[2] for c in best[1]) or "unchanged"} ({best[0]} diffs)')
    if len(args) > 2 and best[1]:
        Path(args[2]).write_text(variant(best[1]), encoding='utf-8')
        print(f'wrote {args[2]}')


if __name__ == '__main__':
    main()
