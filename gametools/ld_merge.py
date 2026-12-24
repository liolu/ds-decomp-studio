"""ld_merge.py : fewer objects for mwldarm, which looks every lcf line up in the whole object list (quadratic time).

Used by ld_align.py when game.toml says `merge_objects = true` (off by default). GTA Chinatown Wars, 2026-12-24: 21,441
one-function files in 192 overlays, over 10 minutes for one link.

Objects that follow each other in the lcf, that only hold one .text and that no other lcf line names, become one object:
the code one after the other, relocations and symbols moved, debug sections left out. The addresses do not change, and
the byte comparison of the modules checks the result like any other link. The objects ninja and objdiff use are untouched.
An object of another size than its delinks range is reported and stays alone, so that the linker map still names it.
"""
import re, struct
from pathlib import Path

LINE = re.compile(r'^\s*"?([^\s"]+\.o)"?\((\.\w+)\)\s*$')
ALIGN = re.compile(r'^\s*ALIGNALL\((\d+)\);\s*$')
CSTR = lambda b, o: b[o:b.index(0, o)]


def load(path):
    """-> (text, relocs [(offset, type, symbol index, addend)], symbols [(name, value, size, info, defined)]) or None"""
    b = Path(path).read_bytes()
    if b[:4] != b'\x7fELF' or b[4] != 1:
        return None
    shoff, = struct.unpack_from('<I', b, 0x20)
    ent, n, strndx = struct.unpack_from('<HHH', b, 0x2E)
    secs = [struct.unpack_from('<10I', b, shoff + i * ent) for i in range(n)]
    alloc = [i for i, s in enumerate(secs) if s[2] & 2 and s[5]]
    if len(alloc) != 1 or not secs[alloc[0]][2] & 4 or CSTR(b, secs[strndx][4] + secs[alloc[0]][0]) != b'.text':
        return None
    ti = alloc[0]
    symtab = next((s for s in secs if s[1] == 2), None)
    if symtab is None:
        return None
    stroff, syms = secs[symtab[6]][4], []
    for o in range(symtab[4], symtab[4] + symtab[5], 16):
        name, value, size, info, _other, shndx = struct.unpack_from('<IIIBBH', b, o)
        if shndx not in (0, ti) and shndx < 0xff00:
            syms.append(None)  # debug sections, empty sections
        elif shndx >= 0xff00 and info & 15 != 4:
            return None  # common / absolute symbols: leave the object alone
        else:
            syms.append((CSTR(b, stroff + name), value, size, info, shndx == ti) if shndx < 0xff00 else None)
    rel = []
    for s in secs:
        if s[1] in (4, 9) and s[7] == ti and s[5]:
            if s[1] == 9:
                return None  # REL: the addends are in the code, never seen from mwcc or dsd
            for o in range(s[4], s[4] + s[5], 12):
                off, inf, add = struct.unpack_from('<IIi', b, o)
                if syms[inf >> 8] is None:
                    return None
                rel.append((off, inf & 255, inf >> 8, add))
    text = b[secs[ti][4]:secs[ti][4] + secs[ti][5]]
    return text, rel, syms


def write(path, parts):
    """parts: [(loaded object, alignment)] -> False when two of them define the same global symbol."""
    text, rel, local, glob, index = bytearray(), [], [], [], {}
    names, defined = bytearray(b'\0'), set()
    placed = []
    phase = 2 if parts[0][1] == 2 else 0  # ld_align gives alignment 2 to what starts at 2 mod 4
    for (code, r, syms), al in parts:
        text += bytes(-(phase + len(text)) % al if placed else 0)
        placed.append((len(text), r, syms))
        text += code
    sym = lambda name, value, size, info, shndx: struct.pack('<IIIBBH', name, value, size, info, 0, shndx)

    def string(s):
        o = len(names)
        names.extend(s + b'\0')
        return o if s else 0
    maps = []
    for base, r, syms in placed:
        used, m = {x[2] for x in r}, {}
        for k, s in enumerate(syms):
            if s is None or k == 0:
                continue
            name, value, size, info, here = s
            if info >> 4 == 0:
                if not here and k not in used:
                    continue
                m[k] = ('l', len(local) + 1)
                local.append(sym(string(name), value + base if here else 0, size, info, 1 if here else 0))
            else:
                if here and name in defined:
                    return False
                if name not in index:
                    index[name] = len(glob)
                    glob.append(None)
                if here:
                    defined.add(name)
                    glob[index[name]] = (name, value + base, size, info, 1)
                elif glob[index[name]] is None:
                    glob[index[name]] = (name, 0, size, info, 0)
                m[k] = ('g', index[name])
        maps.append((base, r, m))
    for base, r, m in maps:
        for off, typ, k, add in r:
            kind, i = m[k]
            i = i if kind == 'l' else i + 1 + len(local)
            rel.append(struct.pack('<IIi', off + base, i << 8 | typ, add))
    symtab = bytes(16) + b''.join(local) + b''.join(sym(string(g[0]), *g[1:]) for g in glob)
    shstr = b'\0.text\0.rela.text\0.symtab\0.strtab\0.shstrtab\0'
    at = lambda s: shstr.index(b'\0' + s + b'\0') + 1
    body, heads = bytearray(52), [bytes(40)]
    for name, typ, flags, data, link, info, al, es in (
            (b'.text', 1, 6, bytes(text), 0, 0, 4 if parts[0][1] == 4 else 2, 0),
            (b'.rela.text', 4, 0, b''.join(rel), 3, 1, 4, 12), (b'.symtab', 2, 0, symtab, 4, len(local) + 1, 4, 16),
            (b'.strtab', 3, 0, bytes(names), 0, 0, 1, 0), (b'.shstrtab', 3, 0, shstr, 0, 0, 1, 0)):
        body += bytes(-len(body) % 4)
        heads.append(struct.pack('<10I', at(name), typ, flags, 0, len(body), len(data), link, info, al, es))
        body += data
    body += bytes(-len(body) % 4)
    return bytes(body), heads, path


def finish(made, header):
    body, heads, path = made
    b = bytearray(body)
    b[:52] = header
    struct.pack_into('<I', b, 0x20, len(b))  # e_shoff
    struct.pack_into('<HHH', b, 0x2E, 40, len(heads), len(heads) - 1)
    Path(path).write_bytes(bytes(b) + b''.join(heads))


def merge(lcf_lines, paths, ranges, out: Path, limit=4000):
    """-> (lcf lines, object paths). `ranges`: {object name: (start, end)} of the matched files' .text."""
    where = {Path(p.strip('"')).name: p.strip('"') for p in paths}
    count = {}
    for l in lcf_lines:
        if m := LINE.match(l):
            count[m[1]] = count.get(m[1], 0) + 1
    result, run, gone, new, header, odd = [], [], set(), [], None, []
    align, run_lines, before = 4, [], 4

    def flush():
        nonlocal run, run_lines
        if len(run) > 1:
            path = out / f'_merged_{len(new)}.o'
            made = write(path, [(o, al) for _, o, al in run])
            if made:
                finish(made, header)
                first = run[0][2]
                result.extend([f'        ALIGNALL({first});'] if first != 4 else [])
                result.append(f'        {path.name}(.text)')
                result.extend(['        ALIGNALL(4);'] if first != 4 else [])
                result.extend([f'        ALIGNALL({align});'] if align != 4 else [])
                gone.update(n for n, _, _ in run)
                new.append(f'"{path}"')
                run, run_lines = [], []
                return
        result.extend(run_lines)
        run, run_lines = [], []

    for l in lcf_lines:
        if a := ALIGN.match(l):
            align = int(a[1])
            (run_lines if run else result).append(l)
            continue
        m = LINE.match(l)
        obj = None
        if m and m[2] == '.text' and count[m[1]] == 1 and m[1] in where:
            obj = load(where[m[1]])
            if obj and m[1] in ranges and len(obj[0]) != ranges[m[1]][1] - ranges[m[1]][0]:
                odd.append(f'{m[1]} is {len(obj[0])} bytes, delinks.txt says {ranges[m[1]][1] - ranges[m[1]][0]}')
                obj = None
        if obj:
            if header is None:
                header = Path(where[m[1]]).read_bytes()[:52]
            run.append((m[1], obj, align if align in (1, 2) else 4))
            run_lines.append(l)
            if len(run) >= limit:
                flush()
        else:
            flush()
            result.append(l)
    flush()
    print(f'ld_merge: {len(gone)} objects in {len(new)}, {len(paths) - len(gone)} left alone' + ''.join('\n  ' + x for x in odd[:20]))
    return result, [p for p in paths if Path(p.strip('"')).name not in gone] + new
