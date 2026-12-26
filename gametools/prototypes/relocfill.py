"""relocfill.py HOME VER FILES.json [--write] : references missing from relocs.txt, read from the compiled files.

FILES: [[source file, module], ...]. Each file is compiled; where its object has a reference that relocs.txt does not
have, the ROM's word there says the address. Added only when the symbol of the object has that very address in
symbols.txt (Thumb bit apart). The rest is printed: another symbol there, or no symbol.
"""
import collections
import json
import os
import re
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import constport as cp  # noqa: E402
import regionalign as ra  # noqa: E402


def named(b):
    """function name, {offset: (relocation type, symbol, addend)} of an object"""
    so, = struct.unpack_from('<I', b, 32)
    n, = struct.unpack_from('<H', b, 48)
    sec = [struct.unpack_from('<10I', b, so + 40 * i) for i in range(n)]
    st = next(s for s in sec if s[1] == 2)
    sr = sec[st[6]][4]
    nm = lambda q: b[sr + q:b.index(b'\0', sr + q)].decode('latin-1')
    sym = [struct.unpack_from('<IIIBBH', b, o) for o in range(st[4], st[4] + st[5], 16)]
    rel = collections.defaultdict(dict)
    for s in sec:
        if s[1] == 4:
            for o in range(s[4], s[4] + s[5], 12):
                a, i, ad = struct.unpack_from('<IIi', b, o)
                rel[s[7]][a] = i & 255, nm(sym[i >> 8][0]), ad
    for y in sym:
        if y[3] & 15 == 2 and y[2] and y[5] < n:
            a = y[1] & ~1
            yield nm(y[0]), {k - a: v for k, v in rel[y[5]].items() if a <= k < a + y[2]}


def main():
    home, ver = Path(sys.argv[1]), sys.argv[2]
    prof = {x.split()[0]: x.split('#')[0].split()[1:] for x in (home / 'config' / ver / 'compilers.txt').read_text(encoding='utf8').splitlines() if x.strip() and x[0] != '#'}
    job = cp.Job(home, ver, Path(os.environ['MWCCARM']), prof)
    cp.functions = lambda b: named(b)
    where = collections.defaultdict(list)
    for m, (cfg, _, _) in job.mod.items():
        for s in map(ra.SYM.match, (cfg / 'symbols.txt').read_text(encoding='utf8').splitlines()):
            if s:
                where[s[1]].append((m, int(s[4], 16)))

    def one(x):
        fs, err = job.compile(x[0], (home / x[0]).read_text(encoding='utf8'))
        out = []
        for name, rel in fs or ():
            if (x[1], name) not in job.at:
                continue
            a, _ = job.at[x[1], name]
            _, base, img = job.mod[x[1]]
            have = set(job.ref[x[1]])
            for o, (t, sym, add) in rel.items():
                if a + o in have or t != 2:
                    if a + o not in have:
                        w, = struct.unpack_from('<I', img, a + o - base)
                        k = 'arm_call' if w >> 24 & 0xf == 0xb else 'arm_branch'
                        v = ra.branch(img, base, a + o, k) if t in (1, 28, 29) else 0
                        hit = [(m, q) for m, q in where.get(sym, ()) if q == v]
                        out.append((k, x[1], a + o, hit[0], 0) if hit else ('call', x[1], a + o, sym, v))
                    continue
                v, = struct.unpack_from('<I', img, a + o - base)
                hit = [(m, q) for m, q in where.get(sym, ()) if q == v - add or q == v - add - 1]
                out.append(('add', x[1], a + o, hit[0], v - hit[0][1]) if hit and v >= hit[0][1] else ('other', x[1], a + o, sym, v))
        return out
    with ThreadPoolExecutor(10) as ex:
        res = [r for x in ex.map(one, json.load(open(sys.argv[3]))) for r in x]
    new = collections.defaultdict(list)
    for k, m, a, s, v in res:
        if k in ('add', 'arm_call', 'arm_branch'):
            q = 'overlay(%d)' % int(s[0][2:]) if s[0].startswith('ov') else s[0]
            new[m].append(f'from:{a:#010x} kind:{"load" if k == "add" else k} to:{s[1]:#010x}' + (f' add:{v:#x}' if v else '') + f' module:{q}')
        else:
            print(k, m, hex(a), s, hex(v))
    for m, ln in new.items():
        print(m, len(ln), ln[:3])
        f = job.mod[m][0] / 'relocs.txt'
        if '--write' in sys.argv:
            ln += f.read_text(encoding='utf8').splitlines()
            f.write_text(''.join(x + '\n' for x in sorted(set(ln), key=lambda x: x[5:15])), encoding='utf8', newline='\n')


if __name__ == '__main__':
    main()
