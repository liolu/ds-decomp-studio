"""runtimeport.py - the hand-written assembly of the compiler's runtime and the BIOS calls, taken from Tom and Jerry Tales.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/runtimeport.py [--write]

_dadd / _dsub, _fadd / _fsub, _ll_mod, _ll_udiv, _u32_div_f have two or three entries and jump into each other: dsd (and
donor_match) see one function, the branch then lands inside a symbol and objdiff refuses the file. Tom and Jerry Tales
(100 %) has the right split: when a function here has the size of the whole group there, its symbols, relocations and
file are copied, addresses moved. The bytes are compared first (calls and branches masked). The BIOS calls are Thumb
functions of two or three instructions (`swi`) in the secure area, one file each. Origin: Higurashi 3 (2026-12-24).
Then configure.py, ninja, match.py verify.
"""
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import project  # noqa: E402
from pipeline_lock import pipeline_lock  # noqa: E402

DON = next(p for p in Path(project.ROOT).parents if (p / 'games').is_dir()) / 'games/T/tom-and-jerry-tales'
GROUPS = ['_dadd', '_dsub', '_fadd', '_fsub', '_ddiv', '_ll_mod', '_ll_udiv', '_u32_div_f']
FN = re.compile(r'^(\S+) kind:function\((\w+),size=0x(\w+)[^)]*\) addr:0x(\w+)', re.M)


# _ddiv has a 256-byte table in its code: objdiff only accepts it when dsd marks it as data (`$d`), which takes the patched dsd that
# Tom and Jerry Tales keeps in its folder. The ROM is right without it, `match.py verify` is not: left out by default (--ddiv).
if '--ddiv' not in sys.argv:
    GROUPS.remove('_ddiv')


def load(cfg):
    t = (cfg / 'symbols.txt').read_text(encoding='utf-8')
    return {m[1]: (int(m[4], 16), int(m[3], 16), m[2]) for m in FN.finditer(t)}


def code(rom, a, n):
    return rom[a - 0x02000000:a - 0x02000000 + n]


def masked(b, table=()):
    out = []
    for (x,) in struct.iter_unpack('<I', b):
        out.append(x & 0xFF000000 if x & 0x0E000000 == 0x0A000000 else x)
    return out


def main():
    dcfg, cfg = DON / 'config/eu/arm9', project.SYMBOLS.parent
    ds, hs = load(dcfg), load(cfg)
    drom = next((DON / 'extract').glob('*/arm9/arm9.bin')).read_bytes()
    hrom = (project.EXTRACT / 'arm9' / 'arm9.bin').read_bytes()
    dat, hat = {v[0]: k for k, v in ds.items()}, {v[0]: k for k, v in hs.items()}
    dl = (dcfg / 'delinks.txt').read_text(encoding='utf-8')
    hd = (cfg / 'delinks.txt').read_text(encoding='utf-8')
    comp = dict(re.findall(r'^(src/\S+) (.+)$', (DON / 'config/eu/compilers.txt').read_text(encoding='utf-8'), re.M))
    covered = [(int(x, 16), int(y, 16)) for x, y in re.findall(r'^\s+\.text\s+start:0x(\w+) end:0x(\w+)', hd.split('\n\n', 1)[1], re.M)]
    drel = {int(m[1], 16): m[0] for m in re.finditer(r'^from:0x(\w+) .*$', (dcfg / 'relocs.txt').read_text(encoding='utf-8'), re.M)}
    todo, renames = [], {}
    for m in re.finditer(r'^(src/\S+/(\w+)\.c):\n\s+complete\n\s+\.text\s+start:0x(\w+) end:0x(\w+)', dl, re.M):
        path, n, a, e = m[1], m[2], int(m[3], 16), int(m[4], 16)
        if n in GROUPS and n not in hs:  # not named yet here: _dadd jumps into _dsub, one without the other does not link
            twin = [k for k, (x, z, _) in hs.items() if z == e - a and masked(code(hrom, x, z)) == masked(code(drom, a, z))]
            if len(twin) == 1:
                hs[n] = hs.pop(twin[0])
                renames[twin[0]] = n
        if n not in hs or not (n in GROUPS or ds.get(n, (0, 0, ''))[2] == 'thumb' and e - a <= 8):
            continue
        h, size, mode = hs[n]
        if any(x < h + size and h < y for x, y in covered):
            continue
        A, B = code(drom, a, e - a), code(hrom, h, e - a)
        same = A == B if mode == 'thumb' else masked(A) == masked(B)
        print(f'{n}: {size:#x} here, {e - a:#x} there, bytes {"same" if same else "DIFFERENT"}')
        if same and size == e - a:
            todo.append((path, n, a, e, h))
    if '--write' not in sys.argv:
        return
    with pipeline_lock('runtimeport'):
        sym = (cfg / 'symbols.txt').read_text(encoding='utf-8').splitlines()
        rel = {int(l[5:15], 16): l for l in (cfg / 'relocs.txt').read_text(encoding='utf-8').splitlines() if l}
        hd = (cfg / 'delinks.txt').read_text(encoding='utf-8').rstrip('\n')
        ct = project.COMPILERS_TXT.read_text(encoding='utf-8').rstrip('\n')
        where = {}
        for _, _, a, e, h in todo:
            where.update({x: x - a + h for x in range(a, e)})
        for path, n, a, e, h in todo:
            new = [(k, v) for k, v in ds.items() if a <= v[0] < e]
            names = {k for k, _ in new}
            sym = [l for l in sym if not (m := re.search(r'addr:0x(\w+)', l)) or not (h <= int(m[1], 16) < h + e - a)
                   and l.split(' ', 1)[0] not in names]
            sym += [f'{k} kind:function({v[2]},size={v[1]:#x}) addr:{v[0] - a + h:#010x}' for k, v in new]
            for x in [x for x in rel if h <= x < h + e - a]:
                del rel[x]
            for x, l in drel.items():
                if a <= x < e:
                    t = int(re.search(r'to:0x(\w+)', l)[1], 16)
                    to = where.get(t) or (hs.get(dat.get(t, ''), (None,))[0])
                    if to is None:
                        print('  ?', n, l)
                        continue
                    rel[x - a + h] = f'from:{x - a + h:#010x} {l.split()[1]} to:{to:#010x} module:main'
            src = (DON / path).read_text(encoding='utf-8')
            f = project.ROOT / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(src, encoding='utf-8', newline='\n')
            hd += f'\n\n{path}:\n    complete\n    .text       start:{h:#010x} end:{h + e - a:#010x}'
            if path in comp and not re.search(rf'^{re.escape(path)} ', ct, re.M):
                ct += f'\n{path} {comp[path]}'
        (cfg / 'symbols.txt').write_text('\n'.join(sorted((l for l in sym if 'addr:' in l), key=lambda l: int(re.search(r'addr:0x(\w+)', l)[1], 16))) + '\n', encoding='utf-8', newline='\n')
        (cfg / 'relocs.txt').write_text('\n'.join(rel[x] for x in sorted(rel)) + '\n', encoding='utf-8', newline='\n')
        (cfg / 'delinks.txt').write_text(hd + '\n', encoding='utf-8', newline='\n')
        project.COMPILERS_TXT.write_text(ct + '\n', encoding='utf-8', newline='\n')
        for old, n in renames.items():  # sources that already call it by its address
            for f in (project.ROOT / 'src').rglob('*.c*'):
                if old in (t := f.read_text(encoding='utf-8')):
                    f.write_text(re.sub(rf'\b{old}\b', n, t), encoding='utf-8', newline='\n')
        print(len(todo), 'files written', renames)


main()
