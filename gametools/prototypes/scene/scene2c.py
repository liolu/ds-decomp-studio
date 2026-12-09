"""scene2c.py NAME [--out DIR] : first C body of a per-overlay scene state machine, straight from the target asm.

Run from the game's folder. Writes DIR/NAME.s (target asm), DIR/protos.h (callee prototypes taken from src/auto and
include/), DIR/NAME.a2c (one C call per `bl`, arguments read from r0-r3 and the stack slots) and DIR/NAME.body (step
dispatch turned into exact `case` labels, common idioms rewritten). The body still holds `// asm` lines for what is
left to write by hand (battle checks, loops, 7-argument calls); `ifconv.py DIR/NAME.body` folds the simple skip
blocks into `if`s. About 75 % of each function comes out generated (HoM r59 d13: func_ov026_020d0fa0,
func_ov014_020d08e8 matched from it, where m2c drafts and scenefix.py failed). DIR defaults to build/hunt/scene2c.

The idiom rewrites in scenegen.py name HoM's scene work area (data_ov000_02051548, step at +0xd4, b0 at +0x760):
for another game, adapt those regexes."""
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent)]


def main():
    a = sys.argv[1:]
    if not a or a[0].startswith('-'):
        print(__doc__)
        sys.exit(1)
    name = a[0]
    out = Path(a[a.index('--out') + 1]) if '--out' in a else Path('build/hunt/scene2c')
    out.mkdir(parents=True, exist_ok=True)
    import auto_match as am
    asm = am.function_asm(name)
    if not asm:
        sys.exit(f'{name}: no target asm')
    (out / f'{name}.s').write_text(asm + '\n', encoding='utf-8')
    callees = sorted(set(re.findall(r'^\s*blx?\s+([A-Za-z_]\w*)\s*$', asm, re.M)))
    (out / 'callees.txt').write_text('\n'.join(callees) + '\n', encoding='utf-8')
    py = sys.executable
    # protos.py globs src/auto and include/ from the current folder: the game's
    subprocess.run([py, str(HERE / 'protos.py'), str(out / 'callees.txt'), str(out / 'protos.h')], check=True)
    for f in ('a2c.py', 'cases.py'):
        (out / f).write_bytes((HERE / f).read_bytes())
    r = subprocess.run([py, str(HERE / 'scenegen.py'), name], cwd=out, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    for f in ('a2c.py', 'cases.py'):
        os.remove(out / f)
    if r.returncode == 0:
        print(f'-> {out / (name + ".body")}  (then: python {HERE / "ifconv.py"} {out / (name + ".body")})')
    sys.exit(r.returncode)


if __name__ == '__main__':
    main()
