"""protoargs.py FILE.c [--src src] : compare the prototypes declared in FILE.c with the definitions of the same
functions already matched in src/ (src/**/NAME.c, NAME.cpp), and print every callee whose parameter COUNT differs.

Why (HoM r60 c37, LeaveTouchPanelActionInShip, 19 diffs -> MATCH): the draft declared
`s32 checkMakeUnitKazuByRace(void)` but the matched definition is `checkMakeUnitKazuByRace(u32 idx)`. The target
kept the GetShisetuNo() result in r0 through a whole call-free block (copy propagation of q into the later call
argument), so every temp of that block was shifted up one register (r1/r2/r3 instead of r0/r1/r2): a
"register-swap" near miss whose cause is a missing argument. Symptom to look for: the target never touches r0 (or
r1..r3) in a block without calls, then calls a function without setting that register first.
Run from the game dir. Read-only: prints the suggested prototype; apply it by hand (the argument is often the
value the target leaves in that register, here the copy-propagated local).
"""
import re, sys
from pathlib import Path

DECL = re.compile(r'^\s*(?:extern\s+)?[A-Za-z_][\w\s\*]*?\b(\w+)\s*\(([^()]*)\)\s*;', re.M)


def nparams(p):
    p = p.strip()
    if p in ('', 'void'):
        return 0
    return len([x for x in p.split(',') if x.strip()])


def main():
    f = Path(sys.argv[1])
    src = Path(sys.argv[sys.argv.index('--src') + 1]) if '--src' in sys.argv else Path('src')
    text = f.read_text(errors='replace')
    index = {}
    for p in list(src.rglob('*.c')) + list(src.rglob('*.cpp')):
        index.setdefault(p.stem, p)
    found = 0
    for m in DECL.finditer(text):
        name, params = m.group(1), m.group(2)
        p = index.get(name)
        if not p:
            continue
        body = p.read_text(errors='replace')
        d = re.search(r'^[A-Za-z_][\w\s\*]*?\b' + re.escape(name) + r'\s*\(([^()]*)\)\s*\{', body, re.M)
        if not d:
            continue
        if nparams(d.group(1)) != nparams(params):
            found += 1
            print('%-40s draft (%s)  src (%s)  [%s]' % (name, params.strip(), d.group(1).strip(), p))
    print('%d mismatching prototype(s)' % found)


if __name__ == '__main__':
    main()
