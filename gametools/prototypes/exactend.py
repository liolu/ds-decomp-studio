"""exactend.py VER [--write] : delinks ranges that stop at the real end of the object's section.

A -profile name record or an .exception table is not a multiple of 4 bytes long; the linker pads what follows with 1-3
zeros. A range rounded up to 4 links the same bytes, but objdiff then compares a padded section with an unpadded one:
never 100 %. This shortens such ranges (.data, .exception) to the size of the section in the built object, only when the
bytes cut off are zeros in the ROM, and gives the cut bytes a file of their own (src/data/MOD_pad_ADDR.c): left alone,
dsd makes a 4-aligned gap object of them, which shifts everything after it (profpadfix.py does this for the records of
profnames.json only). Run in the game folder after a build; then rebuild and verify (ROM identical).
"""
import re
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regionalign as R  # noqa: E402

ver, write = sys.argv[1], '--write' in sys.argv


def size_of(obj, name):
    d = obj.read_bytes()
    so, = struct.unpack_from('<I', d, 32)
    n, k = struct.unpack_from('<HH', d, 48)
    secs = [struct.unpack_from('<10I', d, so + 40 * i) for i in range(n)]
    base = secs[k][4]
    got = [s[5] for s in secs if d[base + s[0]:d.index(b'\0', base + s[0])].decode('latin-1') == name and s[5]]
    return got[0] if len(got) == 1 else None


ROW = re.compile(r'(    (\.data|\.exception)\s+start:0x(\w+) end:0x)(\w+)(.*)$')
todo, texts = [], {}
for mod, (cfg, base, img) in R.modules(Path('.'), ver).items():
    f = cfg / 'delinks.txt'
    lines = texts[f] = f.read_text(encoding='utf8').split('\n')
    rel = None
    for i, line in enumerate(lines):
        if line and not line[0].isspace():
            rel = line[:-1]
        m = ROW.match(line)
        # generated data files (src/data) already have exact arrays
        if m and rel and not rel.startswith('src/data/') and not img[int(m[4], 16) - base - 1]:
            todo.append((f, i, mod, rel, m, base, img))


def check(job):
    f, i, mod, rel, m, base, img = job
    obj = (Path('build') / ver / rel).with_suffix('.o')
    a, b = int(m[3], 16), int(m[4], 16)
    z = size_of(obj, m[2]) if obj.exists() else None
    return z and 0 < b - a - z < 4 and not any(img[a + z - base:b - base]) and a + z


total = 0
with ThreadPoolExecutor(12) as ex:
    for (f, i, mod, rel, m, *_), end in zip(todo, ex.map(check, todo)):
        if end:
            print(mod, rel, m[2], '0x' + m[4], '->', hex(end))
            texts[f][i] = f'{m[1]}{end:0{len(m[4])}x}{m[5]}'
            total += 1
# the 1-3 bytes after every range that is not a multiple of 4 and that no file covers
pads = 0
for mod, (cfg, base, img) in R.modules(Path('.'), ver).items():
    lines = texts[cfg / 'delinks.txt']
    rows, rel = [], None
    for line in lines:
        if line and not line[0].isspace():
            rel = line[:-1]
        m = re.match(r'    (\.\w+)\s+start:0x(\w+) end:0x(\w+)', line)
        if m and rel:
            rows.append((m[1], int(m[2], 16), int(m[3], 16)))
    starts = {a for _, a, _ in rows}
    for sec, a, b in rows:
        e = (b + 3) & ~3
        if sec not in ('.data', '.exception') or b == e or any(x in starts for x in range(b, e)) or any(img[b - base:e - base]):
            continue
        name = f'data_{"" if mod in ("main", "itcm", "dtcm") else mod + "_"}{b:08x}'
        src = Path('src/data') / f'{mod}_pad_{b:08x}.c'
        text = '/* compiler: 2.0/sp1p5 */\n#include "m2c.h"\n\n#pragma explicit_zero_data on\n'
        if sec == '.data':
            text += f'u8 {name}[{e - b}] = {{0}};\n'
        else:
            text += ('#pragma define_section TABLE ".exception"    \\\n                             ".exception" RW\n'
                     f'__declspec(TABLE) u8 {name}[{e - b}] = {{0}};\n')
        print('pad', src, sec, e - b)
        pads += 1
        while lines and not lines[-1]:
            lines.pop()
        lines += ['', f'{src.as_posix()}:', '    complete', f'    {sec:<11} start:0x{b:08x} end:0x{e:08x}', '']
        if write:
            src.write_text(text, encoding='utf8', newline='\n')
print(pads, 'padding files')
if write:
    for f, lines in texts.items():
        f.write_text('\n'.join(lines), encoding='utf8', newline='\n')
print(total, 'ranges of', len(todo))

# dsd takes a data(any) symbol up to the next one: the last symbol of a shortened range needs its real size
sized = 0
for f, lines in texts.items():
    p = f.with_name('symbols.txt')
    if not p.exists():
        continue
    odd = [(int(m[3], 16), int(m[4], 16)) for m in map(ROW.match, lines) if m and int(m[4], 16) % 4]
    syms = p.read_text(encoding='utf8').split('\n')
    at = {}
    for i, line in enumerate(syms):
        m = re.match(r'\S+ kind:(\S+) addr:0x(\w+)', line)
        if m and m[1].startswith('data('):
            at[int(m[2], 16)] = i, m[1]
    for a, b in odd:
        last = max((x for x in at if a <= x < b), default=None)
        if last is not None and at[last][1] == 'data(any)':
            syms[at[last][0]] = syms[at[last][0]].replace('data(any)', f'data(byte[{b - last}])')
            sized += 1
    if write:
        p.write_text('\n'.join(syms), encoding='utf8', newline='\n')
print(sized, 'symbols given their size')
