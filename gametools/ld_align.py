"""ld_align.py LINKER_CMD... : linker wrapper for objects that start on a halfword (addr % 4 == 2).

dsd writes `ALIGNALL(4);` in every lcf section and mwcc/dsd objects declare `.text` alignment 4, so an
object whose `.text` starts at an address = 2 mod 4 (Thumb BIOS stubs in the secure area, odd-sized
Thumb functions) is padded by 2 bytes at link time and the ROM differs, although the function matches.

For every `config/**/delinks.txt` entry whose .text range starts at 2 mod 4, and for the object that follows
(in lcf order) an entry ending at 2 mod 4, this wrapper:
  * copies the object to <lcf dir>/ld_align/ with the .text section alignment set to 2,
  * writes <lcf dir>/ld_align/<lcf name> where those object lines are wrapped in ALIGNALL(2); ... ALIGNALL(4);
  * writes an objects file pointing at the copies,
It also injects absolute linker symbols listed in config/<version>/arm9/lcf_symbols.txt (`NAME = VALUE;` per line,
e.g. the NitroSDK `SDK_IRQ_STACKSIZE = 0x320;` / `SDK_SYS_STACKSIZE = 0xe60;` that the original lcf defined and
OS code loads from its literal pool) right after `SECTIONS {`.
It also drops dead out-of-line copies (deadstrip): mwcc always emits an inline C++ member function (a destructor
inlined at every return) as an extra `.text` section of its own, which the original link dead-stripped and our
`-nodead` link keeps (HoM func_ov123_020d4b78: `Vec::~Vec`, 0x18 bytes, the overlay shifts). When a source
object's `.text` sections are larger than its delinks range and removing the ones nothing references makes it
exactly that size, the copy is linked with those sections emptied. Objects that already fit are never touched.
The same goes for library functions the game never calls, when the source keeps them because they decide how mwcc lays
out the variables of the file (HoM mb_wm_base_2.c: MB_SetLifeTime, MB_SetPowerSaveMode): unreferenced, and no symbol of
that name in the config.
`merge_objects = true` in game.toml: ld_merge.py joins the objects first (games with thousands of files: the link of
GTA Chinatown Wars, 21,441 files, went from more than 10 minutes to 8 seconds). Off by default.
Then it runs the linker command with the lcf / @objects arguments replaced. Nothing to do -> runs it unchanged.
With --drop-exception-table (game.toml: drop_exception_table) the lcf `EXCEPTION` directive is left out.
Inputs are never modified (no ninja dirty loop).
"""
import bisect, re, shutil, struct, subprocess, sys
from pathlib import Path


def ranges(section='.text'):
    """{object basename: (start, end)} of one section's ranges from every delinks.txt (sources only)."""
    out = {}
    for d in Path('config').glob('**/delinks.txt'):
        cur = None
        for line in d.read_text(encoding='utf-8').splitlines():
            if line and not line.startswith((' ', '\t')) and line.rstrip().endswith(':'):
                cur = Path(line.rstrip()[:-1]).stem + '.o'
            m = re.match(r'\s+' + re.escape(section) + r'\s+start:0x([0-9a-fA-F]+)\s+end:0x([0-9a-fA-F]+)', line)
            if m and cur:
                out[cur] = (int(m.group(1), 16), int(m.group(2), 16))
    return out


def set_align(src: Path, dst: Path, aligns: dict):
    """Copy an ELF object with the alignment of some sections changed ({section name: alignment})."""
    b = bytearray(src.read_bytes())
    if b[:4] != b'\x7fELF' or b[4] != 1:
        raise SystemExit(f'ld_align: {src} is not a 32-bit ELF')
    shoff, = struct.unpack_from('<I', b, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from('<HHH', b, 0x2E)
    stroff = struct.unpack_from('<I', b, shoff + shstrndx * shentsize + 16)[0]
    for i in range(shnum):
        h = shoff + i * shentsize
        name_off = struct.unpack_from('<I', b, h)[0]
        name = bytes(b[stroff + name_off:b.index(0, stroff + name_off)]).decode()
        if name in aligns:
            struct.pack_into('<I', b, h + 32, aligns[name])
    dst.write_bytes(bytes(b))


def set_text_align(src: Path, dst: Path, align: int):
    b = bytearray(src.read_bytes())
    if b[:4] != b'\x7fELF' or b[4] != 1:
        raise SystemExit(f'ld_align: {src} is not a 32-bit ELF')
    shoff, = struct.unpack_from('<I', b, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from('<HHH', b, 0x2E)
    stroff = struct.unpack_from('<I', b, shoff + shstrndx * shentsize + 16)[0]
    for i in range(shnum):
        h = shoff + i * shentsize
        name_off = struct.unpack_from('<I', b, h)[0]
        name = bytes(b[stroff + name_off:b.index(0, stroff + name_off)]).decode()
        if name == '.text':
            struct.pack_into('<I', b, h + 32, align)
    dst.write_bytes(bytes(b))


def elf(b):
    shoff, = struct.unpack_from('<I', b, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from('<HHH', b, 0x2E)
    secs = []
    for i in range(shnum):
        h = shoff + i * shentsize
        name, typ, flags, _a, off, size, link, info, align, entsize = struct.unpack_from('<10I', b, h)
        secs.append({'h': h, 'name_off': name, 'type': typ, 'flags': flags, 'off': off, 'size': size, 'link': link,
                     'info': info, 'align': align, 'entsize': entsize})
    st = secs[shstrndx]['off']
    for x in secs:
        x['name'] = bytes(b[st + x['name_off']:b.index(0, st + x['name_off'])]).decode('latin-1')
    return secs


def known_symbols():
    """Every symbol name of the game's config, read once and only when an object is too large."""
    if not hasattr(known_symbols, 'names'):
        known_symbols.names = {l.split(' ', 1)[0] for f in Path('config').glob('*/arm9/**/symbols.txt')
                               for l in f.read_text(encoding='utf-8').splitlines()}
    return known_symbols.names


def dead_sections(path: Path, want: int):
    """Indexes of extra code sections to empty so that the object's code is `want` bytes, or None."""
    b = path.read_bytes()
    if b[:4] != b'\x7fELF':
        return None
    secs = elf(b)
    code = [i for i, x in enumerate(secs) if x['type'] == 1 and x['flags'] & 4 and x['name'] == '.text']

    def total(idx):
        t = 0
        for i in idx:
            a = max(secs[i]['align'], 1)
            t = (t + a - 1) // a * a + secs[i]['size']
        return t
    if len(code) < 2 or total(code) <= want:
        return None
    symtab = next((x for x in secs if x['type'] == 2), None)
    if symtab is None:
        return None
    nsym = symtab['size'] // 16
    sym_sec = [struct.unpack_from('<IIIBBH', b, symtab['off'] + k * 16)[5] for k in range(nsym)]
    referenced = set()
    for x in secs:
        if x['type'] not in (4, 9) or x['info'] >= len(secs):
            continue
        target = secs[x['info']]
        if target['name'].startswith('.debug') or not target['flags'] & 2:  # debug info does not keep code alive
            continue
        ent = 12 if x['type'] == 4 else 8
        for o in range(x['off'], x['off'] + x['size'], ent):
            k = struct.unpack_from('<I', b, o + 4)[0] >> 8
            if k < nsym and sym_sec[k] != x['info']:
                referenced.add(sym_sec[k])
    dead = [i for i in code[1:] if i not in referenced]
    keep = [i for i in code if i not in dead]
    if dead and total(keep) == want:
        return dead
    # library functions of the source that the game never calls: unreferenced, and unknown to its symbols
    names = {}
    for k in range(nsym):
        name_off, _v, _s, info = struct.unpack_from('<IIIB', b, symtab['off'] + k * 16)
        if info & 15 == 2:
            o = secs[symtab['link']]['off'] + name_off
            names.setdefault(sym_sec[k], []).append(bytes(b[o:b.index(0, o)]).decode('latin-1'))
    dead = [i for i in code if i not in referenced and names.get(i) and not known_symbols() & set(names[i])]
    keep = [i for i in code if i not in dead]
    return dead if dead and total(keep) == want else None


def strip_sections(src: Path, dst: Path, dead: list):
    """Copy an object with some sections (and their relocations) emptied: size 0, symbols in them size 0."""
    b = bytearray(src.read_bytes())
    secs = elf(b)
    for i in dead:
        struct.pack_into('<I', b, secs[i]['h'] + 20, 0)
    for x in secs:
        if x['type'] in (4, 9) and x['info'] in dead:
            struct.pack_into('<I', b, x['h'] + 20, 0)
        if x['type'] == 2:
            for o in range(x['off'], x['off'] + x['size'], 16):
                if struct.unpack_from('<H', b, o + 14)[0] in dead:
                    struct.pack_into('<II', b, o + 4, 0, 0)  # st_value, st_size
    dst.write_bytes(bytes(b))


def main():
    cmd = sys.argv[1:]
    drop_eh = cmd[:1] == ['--drop-exception-table']
    if drop_eh:
        del cmd[0]
    lcf_i = next((i for i, a in enumerate(cmd) if a.endswith('.lcf')), None)
    obj_i = next((i for i, a in enumerate(cmd) if a.startswith('@')), None)
    if lcf_i is None or obj_i is None:
        sys.exit(subprocess.call(cmd))
    lcf = Path(cmd[lcf_i]); objfile = Path(cmd[obj_i][1:])
    rng = ranges()
    lcf_lines = lcf.read_text(encoding='utf-8').splitlines()
    text_objs = [m.group(1) for l in lcf_lines for m in [re.match(r'\s*(\S+\.o)\(\.text\)\s*$', l)] if m]
    need = set()
    for k, o in enumerate(text_objs):
        s, e = rng.get(o, (0, 0))
        if s % 4 == 2:
            need.add(o)
        if e % 4 == 2 and k + 1 < len(text_objs):
            need.add(text_objs[k + 1])
    # {object: {section: alignment}}: .text halfword objects above, plus data objects (one object per odd/halfword
    # .bss/.data/.rodata symbol, e.g. a `struct { u8 b[N]; }` at an odd address) whose range starts off 4
    aligns = {o: {'.text': 2} for o in need}
    for sec in ('.data', '.rodata', '.bss', '.sbss', '.exception', '.exceptix', '.ctor'):
        for o, (s, e) in ranges(sec).items():
            if s % 4:
                aligns.setdefault(o, {})[sec] = 2 if s % 2 == 0 else 1
    symfile = Path('config') / lcf.parent.name / 'arm9' / 'lcf_symbols.txt'
    extra = [l.strip() for l in symfile.read_text(encoding='utf-8').splitlines()
             if l.strip() and not l.strip().startswith('#')] if symfile.exists() else []
    paths0 = [p.strip().strip('"') for p in objfile.read_text(encoding='utf-8').splitlines() if p.strip()]
    dead = {}
    for p in paths0:
        name = Path(p).name
        if name in rng and Path(p).exists():
            d = dead_sections(Path(p), rng[name][1] - rng[name][0])
            if d:
                dead[name] = d
    toml = Path('game.toml')
    merge = toml.exists() and re.search(r'^merge_objects\s*=\s*true', toml.read_text(encoding='utf-8'), re.M)
    if not aligns and not extra and not dead and not merge and not drop_eh:
        sys.exit(subprocess.call(cmd))
    # a symbol inside a data object (struct field named by matched C, prototypes/fieldgap.py) goes right after that
    # object in the lcf: mwld binds an absolute symbol set outside a section to an arbitrary one (dsd check symbols)
    # overlays share addresses: only the objects of the symbol's overlay (ovNNN_data_X.o, data_ovNNN_X) are looked at
    inner, spans = {}, {}
    for sec in ('.data', '.rodata', '.bss', '.sbss', '.exception', '.exceptix', '.ctor'):
        for o, (s, e) in ranges(sec).items():
            tag = re.match(r'ov\d+(?=_)', o)
            spans.setdefault(tag[0] if tag else '', []).append((s, e, o, sec))
    for v in spans.values():
        v.sort()
    outer = []
    for x in extra:
        v = re.fullmatch(r'(\S+)\s*=\s*0x([0-9a-fA-F]+);', x)
        hit = None
        if v:
            ad, tag = int(v.group(2), 16), re.search(r'_(ov\d+)_', v.group(1))
            sp = spans.get(tag[1] if tag else '', [])
            i = bisect.bisect_right(sp, (ad, 1 << 32)) - 1
            hit = sp[i] if i >= 0 and sp[i][0] <= ad < sp[i][1] else None
        if hit:
            inner.setdefault((hit[2], hit[3]), []).append(x)
        else:
            outer.append(x)
    extra = outer
    out = lcf.parent / 'ld_align'; out.mkdir(exist_ok=True)
    paths = [p.strip() for p in objfile.read_text(encoding='utf-8').splitlines() if p.strip()]
    new_paths = []
    for p in paths:
        name = Path(p.strip('"')).name
        if name in aligns or name in dead:
            dst = out / name
            src = Path(p.strip('"'))
            if name in dead:
                strip_sections(src, dst, dead[name])
                src = dst
            if name in aligns:
                set_align(src, dst, aligns[name])
            new_paths.append(f'"{dst}"')
        else:
            new_paths.append(p)
    new_lcf = []
    for l in lcf_lines:
        if drop_eh and l.strip() == 'EXCEPTION':
            continue
        m = re.match(r'(\s*)(\S+\.o)\((\.\w+)\)\s*$', l)
        a = aligns.get(m.group(2), {}).get(m.group(3)) if m else None
        if a:
            new_lcf += [f'{m.group(1)}ALIGNALL({a});', l, f'{m.group(1)}ALIGNALL(4);']
        else:
            new_lcf.append(l)
        if m and (m.group(2), m.group(3)) in inner:
            new_lcf += [m.group(1) + x for x in inner[(m.group(2), m.group(3))]]
        if extra and l.strip() == 'SECTIONS {':
            new_lcf += ['    ' + x for x in extra]
            extra = []
    if merge:
        import ld_merge
        for old in out.glob('_merged_*.o'):
            old.unlink()
        new_lcf, new_paths = ld_merge.merge(new_lcf, new_paths, rng, out)
    (out / lcf.name).write_text('\n'.join(new_lcf) + '\n', encoding='utf-8')
    (out / objfile.name).write_text('\n'.join(new_paths) + '\n', encoding='utf-8')
    cmd[lcf_i] = str(out / lcf.name)
    cmd[obj_i] = '@' + str(out / objfile.name)
    if dead:
        print(f'ld_align: dead out-of-line copies emptied in {" ".join(sorted(dead))}', file=sys.stderr)
    if need:
        print(f'ld_align: {len(need)} object(s) at halfword alignment: {" ".join(sorted(need))}', file=sys.stderr)
    sys.exit(subprocess.call(cmd))


if __name__ == '__main__':
    main()
