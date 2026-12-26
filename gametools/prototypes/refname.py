"""refname.py HOME VER [--write] : names in the sources that are not those of the place the ROM refers to.

The comparison with the ROM hides the addresses, so a source can be 'identical' and use another region's name. Every
reference of the built objects (build/<VER>/src) is compared with relocs.txt; a name that is wrong the same way in the
whole file is replaced in the source. Then the symbols nobody defines are listed, with the data file that has their
place; --write takes those data files out of delinks.txt, for bssgen.py / datagen.py to make again."""
import collections
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from relocfill import named  # noqa: E402

ENTRY = re.compile(r'(?m)^(src/\S+):\n((?:    .*\n)+)\n?')


def symbols(b):
    """(names defined, names used) of an object"""
    so, = struct.unpack_from('<I', b, 32)
    n, = struct.unpack_from('<H', b, 48)
    sec = [struct.unpack_from('<10I', b, so + 40 * i) for i in range(n)]
    st = next(s for s in sec if s[1] == 2)
    sr = sec[st[6]][4]
    d, u = set(), set()
    used = {struct.unpack_from('<I', b, o + 4)[0] >> 8 for s in sec if s[1] == 4 for o in range(s[4], s[4] + s[5], 12)}
    for i, o in enumerate(range(st[4], st[4] + st[5], 16)):
        q, _, _, _, _, x = struct.unpack_from('<IIIBBH', b, o)
        name = b[sr + q:b.index(b'\0', sr + q)].decode('latin-1')
        if x:
            d.add(name)
        elif i in used:
            u.add(name)
    return d, u


def main():
    home, ver, write = Path(sys.argv[1]), sys.argv[2], '--write' in sys.argv
    root = home / 'config' / ver / 'arm9'
    at, addr, ref, files = {}, collections.defaultdict(set), {}, []
    for f in root.rglob('symbols.txt'):
        mod = 'main' if f.parent == root else f.parent.name
        for m in re.finditer(r'(?m)^(\S+) kind:(\w+)\S* addr:0x(\w+)', f.read_text(encoding='utf8')):
            a = int(m[3], 16)
            at.setdefault((mod, a), m[1])
            addr[m[1]].add((mod, a))
        for m in re.finditer(r'(?m)^from:0x(\w+) kind:(\w+) to:0x(\w+)(?: add:(-?0x\w+))? module:(\S+)', (f.parent / 'relocs.txt').read_text(encoding='utf8')):
            q = re.findall(r'\d+', m[5]) if m[5].startswith('overlay') else None
            to = ['ov%03d' % int(x) for x in q] if q else [m[5]]
            ref[mod, int(m[1], 16)] = to, int(m[3], 16), int(m[4] or '0', 16)
        for m in ENTRY.finditer((f.parent / 'delinks.txt').read_text(encoding='utf8') + '\n'):
            files.append((mod, f.parent / 'delinks.txt', m[1], m[2]))
    lcf = set(re.findall(r'(?m)^\s*(\w+)\s*=', '\n'.join(f.read_text(encoding='utf8') for f in root.glob('lcf*.txt'))))
    defined, used, change = set(), collections.defaultdict(set), collections.Counter()
    for mod, dl, rel, body in files:
        o = (home / 'build' / ver / rel).with_suffix('.o')
        if not o.exists():
            print('not built', rel)
            continue
        b = o.read_bytes()
        d, u = symbols(b)
        defined |= d
        for x in u:
            used[x].add(rel)
        swap = collections.defaultdict(collections.Counter)
        for fn, rs in named(b):
            here = next((a for m, a in addr.get(fn, ()) if m == mod), None)
            if here is None:
                continue
            for off, (t, sym, add) in rs.items():
                r = ref.get((mod, here + off))
                if not r or sym in d or sym.startswith('@'):
                    continue
                mods, to, more = r
                want = to + more
                extra = add if t == 2 else 0
                if any(m in mods and abs(a + extra - want) <= 1 for m, a in addr.get(sym, ())):
                    continue
                good = next((at[m, want - extra] for m in mods if (m, want - extra) in at), None)
                swap[sym][good or f'?{want - extra:#x}'] += 1
        text = (home / rel).read_text(encoding='utf8')
        todo = {}
        for s, c in swap.items():
            g = next(iter(c))
            if len(c) > 1 or g[0] == '?' or not re.search(rf'\b{re.escape(s)}\b', text):
                print('look at', rel, s, dict(c))
            else:
                todo[s] = g
        if todo:
            clash = [g for g in todo.values() if g not in todo and re.search(rf'\b{re.escape(g)}\b', text)]
            print('rename', rel, todo, ('BOTH NAMES THERE ' + str(clash)) if clash else '')
            change[rel] = 1
            if write:
                text = re.sub(r'\b(' + '|'.join(map(re.escape, todo)) + r')\b', lambda m: todo[m[0]], text)
                (home / rel).write_text(text, encoding='utf8', newline='\n')
            for s, g in todo.items():
                used[s].discard(rel)
                used[g].add(rel)
    out = collections.defaultdict(set)
    for x, who in used.items():
        if x in defined or x in lcf or not who:
            continue
        hit = [(dl, rel, x) for m, a in addr.get(x, ()) for mod, dl, rel, body in files if mod == m
               and any(int(s, 16) <= a < int(e, 16) for s, e in re.findall(r'start:0x(\w+) end:0x(\w+)', body))]
        print('undefined', x, 'in', sorted(who)[:2], 'place:', [h[1] for h in hit] or addr.get(x) or 'unknown')
        for dl, rel, _ in hit:
            if rel.startswith('src/data/'):
                out[dl].add(rel)
    print(len(change), 'sources,', sum(map(len, out.values())), 'data files to make again')
    if write:
        for dl, rels in out.items():
            t = dl.read_text(encoding='utf8') + '\n'
            t = ENTRY.sub(lambda m: '' if m[1] in rels else m[0], t)
            dl.write_text(t.rstrip('\n') + '\n', encoding='utf8', newline='\n')
            for r in rels:
                (home / r).unlink()


if __name__ == '__main__':
    main()
