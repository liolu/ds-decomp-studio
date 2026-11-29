"""protofix.py NAME SRC.c OUT.c [-p PROFILE] : repair the callee prototypes of an m2c draft from the compiler errors.

m2c guesses each callee's prototype from one call site: `void F(void)` for a function whose result another call site
uses, two arguments where another site passes three. Such a draft does not compile ("illegal use of type 'void'",
"cannot pass 'void' or 'function' parameter", "function call ... does not match"). Making every prototype
unprototyped (`s32 F();`) compiles, but changes the argument scheduling (the order r0-r3 are set before a call), so
only the callees named on the failing lines are changed, each with the smallest fix:
  void result used                -> return type s32, parameters kept
  argument count does not match   -> parameters dropped (`RET F();`, unprototyped)
Loops until the draft compiles or nothing more can be fixed (judge = workbench, the game's real compile).
Born 2026-11-28 on the HoM scene giants (scenefix output: 6 of 8 did not compile).
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import workbench as wb  # noqa: E402

DECL = re.compile(r"^(?P<ret>[A-Za-z_][\w ]*?[ *]+)(?P<name>[A-Za-z_]\w*)\((?P<params>[^;]*)\);(?P<tail>.*)$")


def decls(lines):
    out = {}
    for i, s in enumerate(lines):
        m = DECL.match(s)
        if m and '{' not in s and not s.startswith(('return', 'if', 'else')):
            out[m.group('name')] = i
    return out


def errors(text):
    """[(line_no, message)] from mwcc's output"""
    out = []
    for m in re.finditer(r"#\s+(\d+):[^\n]*\n#\s+Error:[^\n]*\n#\s+([^\n]+)", text):
        out.append((int(m.group(1)), m.group(2).strip()))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name'); ap.add_argument('src'); ap.add_argument('out'); ap.add_argument('-p', '--profile')
    ap.add_argument('--rounds', type=int, default=8)
    a = ap.parse_args()
    wb.select_module(a.name)
    lines = Path(a.src).read_text(encoding='utf-8', errors='replace').split('\n')
    r = None
    for rnd in range(a.rounds):
        src = '\n'.join(lines)
        r = wb.judge(a.name, src, a.profile)
        if r['status'] != 'compile':
            break
        errs = errors(r.get('errors') or '')
        d = decls(lines)
        changed = 0
        for ln, msg in errs:
            if not 1 <= ln <= len(lines):
                continue
            text = lines[ln - 1]
            names = [n for n in re.findall(r"\b([A-Za-z_]\w*)\s*\(", text) if n in d]
            m = re.search(r"'(\w+)\(", msg)  # "function call 'F(long)' does not match 'F(long, long)'"
            if m and m.group(1) in d:
                names = [m.group(1)]
            for n in names:
                i = d[n]
                dm = DECL.match(lines[i])
                ret, params, tail = dm.group('ret'), dm.group('params'), dm.group('tail')
                if 'void' in msg and ret.strip() == 'void':
                    lines[i] = f"s32 {n}({params});{tail}"; changed += 1
                elif 'does not match' in msg and params.strip():
                    lines[i] = f"{ret}{n}();{tail}"; changed += 1
        print(f'round {rnd + 1}: {len(errs)} errors, {changed} prototypes changed', flush=True)
        if not changed:
            break
    Path(a.out).write_text('\n'.join(lines), encoding='utf-8', newline='\n')
    print(a.name, r['status'], r.get('diffs'), r.get('size'), r.get('target_size'))


if __name__ == '__main__':
    main()
