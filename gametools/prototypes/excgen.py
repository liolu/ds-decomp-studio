"""excgen.py HOME VER : gives the free parts of main's .exception and .exceptix (C++ exception tables) to C files.

The functions compiled from C++ bring their own entries; what is left belongs to library code. One file per free range:
src/data/main_exception_<address>.c / main_exceptix_<address>.c, words, with `(u32) &symbol` where there is a reference."""
import re
import struct
import sys
from pathlib import Path


def main():
    home, ver = Path(sys.argv[1]), sys.argv[2]
    cfg = home / 'config' / ver / 'arm9'
    img = (home / 'extract' / ver / 'arm9' / 'arm9.bin').read_bytes()
    f = cfg / 'delinks.txt'
    head, body = f.read_text(encoding='utf8').split('\n\n', 1)
    sec = lambda t: [(s, int(a, 16), int(b, 16)) for s, a, b in re.findall(r'(\.\w+)\s+start:0x(\w+)\s+end:0x(\w+)', t)]
    base = min(a for _, a, _ in sec(head))
    name = {}
    for m in re.finditer(r'(?m)^(\S+) kind:\S+ addr:0x(\w+)', (cfg / 'symbols.txt').read_text(encoding='utf8')):
        name.setdefault(int(m[2], 16), m[1])
    ref = {int(a, 16): int(b, 16) for a, b in re.findall(r'from:0x(\w+) kind:load to:0x(\w+)', (cfg / 'relocs.txt').read_text(encoding='utf8'))}
    for s, a, b in sec(head):
        if s not in ('.exception', '.exceptix'):
            continue
        p = a
        for x, y in [q[1:] for q in sorted(sec(body), key=lambda q: q[1]) if q[0] == s] + [(b, b)]:
            if x > p:
                w = struct.unpack_from('<%dI' % ((x - p) // 4), img, p - base)
                use = sorted({name[ref[p + 4 * i]] for i in range(len(w)) if p + 4 * i in ref})
                rel = f'src/data/main_{s[1:]}_{p:08x}.c'
                t = '/* compiler: 2.0/sp1p5 */\n#include "m2c.h"\n\n' + ''.join(f'extern u8 {n}[];\n' for n in use) + ('\n' if use else '')
                t += f'#pragma define_section TABLE "{s}"    \\\n                             "{s}" RW\n'
                t += f'__declspec(TABLE) u32 {name.get(p, "data_%08x" % p)}[{len(w)}] = {{\n    '
                t += ', '.join(f'(u32) &{name[ref[p + 4 * i]]}' if p + 4 * i in ref else f'0x{v:08X}' for i, v in enumerate(w)) + '};\n'
                (home / rel).write_text(t, encoding='utf8', newline='\n')
                body = body.rstrip('\n') + f'\n\n{rel}:\n    complete\n    {s:<11} start:{p:#010x} end:{x:#010x}\n'
                print(rel, len(w), 'words')
            p = max(p, y)
    f.write_text(head + '\n\n' + body, encoding='utf8', newline='\n')


if __name__ == '__main__':
    main()
