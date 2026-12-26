"""renamedata.py HOME VER [--dry] : gives the data files (src/data/<module>_<section>_<address>.c) the address they have here.

A project made from another region's keeps that region's addresses in the names of its data files. Two steps (a
temporary name first), since the new name of one file is often the old name of another."""
import os
import re
import sys
from pathlib import Path

NAME = re.compile(r'^(src/data/\w+?_[a-z]+_)([0-9a-f]{8})(_\w+)?(\.\w+)$')
ENTRY = re.compile(r'(?m)^(src/data/\S+):\n((?:    .*\n)+)')


def main():
    home, ver, dry = Path(sys.argv[1]), sys.argv[2], '--dry' in sys.argv
    files = list((home / 'config' / ver).rglob('delinks.txt'))
    new, used = {}, set()
    for f in files:
        for m in ENTRY.finditer(f.read_text(encoding='utf8') + '\n'):
            n = NAME.match(m[1])
            starts = re.findall(r'start:0x(\w+)', m[2])
            if not n or not starts:
                used.add(m[1])
                continue
            to = n[1] + min(starts) + n[4]
            k = 2
            while to in used:
                to, k = f'{n[1]}{min(starts)}_{k}{n[4]}', k + 1
            used.add(to)
            if to != m[1]:
                new[m[1]] = to
    print(len(new), 'to rename', list(new.items())[:3])
    clash = [b for b in new.values() if b not in new and (home / b).exists()]
    if clash:
        raise SystemExit(f'files not declared in delinks.txt have these names: {clash[:5]}')
    if dry:
        return
    for a in new:
        (home / a).rename(home / (a + '.moving'))
    for a, b in new.items():
        (home / (a + '.moving')).rename(home / b)
        os.utime(home / b)  # else ninja keeps the object of the file that had this name before
    for f in [*files, *(home / 'config').glob('*.txt'), *(home / 'config' / ver).glob('*.txt')]:
        t = f.read_text(encoding='utf8')
        u = re.sub(r'src/data/\w+\.\w+', lambda m: new.get(m[0], m[0]), t)
        if u != t:
            f.write_text(u, encoding='utf8', newline='\n')


if __name__ == '__main__':
    main()
