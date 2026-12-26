"""regionport.py DONOR VER REGION VER OUT [PAIRS.json] : transplant a finished version of a game to another region, whole project at once.

Instead of matching the region function by function, the donor's symbols, references, file ranges, compiler settings and
sources are rewritten with this region's addresses (regionalign.py) into OUT/ (config/, src/, include/). A file whose bytes are the
same once references are masked is `complete`; the others keep their range, without `complete`, and go to OUT/todo.json
[{file, funcs, start, end, words}] (words = -1: the size differs). Reference targets are read from the region's ROM; one
that is not the twin of the donor's target is reported. The region's own analysis fills what has no twin.
Nothing is written in the two projects. Technique id: region-transplant (Heroes of Mana USA / JP, 2026-12-26).
"""
import json
import re
import shutil
import struct
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regionalign as ra  # noqa: E402

TOK = re.compile(r'(?<![0-9A-Za-z_])([A-Za-z_.$]\w*?_?)((?:ov\d{3}_)?)(0[12][0-9a-f]{6})(?=\w*)')


class Names:
    def __init__(self, port):
        self.p, self.miss, self.gone = port, Counter(), set()

    def addr(self, mod, a):
        """twin of a donor address; the start of something follows what comes before when the code changed there"""
        if mod not in self.p.d or (mod, a) in self.gone:
            return None
        base, img = self.p.d[mod][1:]
        r = self.p.at(mod, a)
        if r is None and base < a <= base + len(img):
            q = self.p.at(mod, a - 4)
            r = q + 4 if q is not None else None
        return r

    def modules_of(self, a):
        return [m for m, (_, b, i) in self.p.d.items() if b <= a < b + len(i) + 0x20000 and not m.startswith('ov')]

    def text(self, t):
        def f(m):
            pre, ov, h = m[1], m[2], int(m[3], 16)
            for mod in [ov[:-1]] if ov else self.modules_of(h):
                r = self.addr(mod, h)
                if r is not None:
                    return f'{pre}{ov}{r:08x}'
            self.miss[m[0]] += 1
            return m[0]
        return TOK.sub(f, t)


def blocks(text):
    """[(path or None, [lines])]"""
    out = [(None, [])]
    for ln in text.splitlines():
        if ln and not ln[0].isspace() and ln.endswith(':'):
            out.append((ln[:-1], []))
        elif ln.strip():
            out[-1][1].append(ln)
    return out


def main():
    dh, dv, rh, rv, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4], Path(sys.argv[5])
    pj = json.load(open(sys.argv[6])) if len(sys.argv) > 6 else dict(pairs=[], names={})
    p = ra.Port(dh, dv, rh, rv, pairs=pj['pairs'], names=pj['names'])
    gone = {(x[0], x[1]) for x in pj['pairs'] if x[6] == 'none'}
    profile = {}
    nm = Names(p)
    nm.gone = gone
    shutil.rmtree(out, ignore_errors=True)
    todo, stats, odd, done, place, listed = [], Counter(), [], set(), {}, set()
    for m, (cfg, base, img) in p.d.items():
        rcfg, rbase, rimg = p.r[m]
        dst = out / 'config' / rv / 'arm9' / cfg.relative_to(dh / 'config' / dv / 'arm9')
        dst.mkdir(parents=True, exist_ok=True)
        cover = [(rbase + j * 4, rbase + (j + n) * 4) for _, j, n in p.runs[m]] + [(r, r + z - a) for a, z, r in p.moves[m]]
        near = [(x, y) for a, z, x, y, how in p.pairs[m] if y - x != z - a or how[:3] not in ('sam', 'pos')]
        cover += [(x, y) for a, z, x, y, how in p.pairs[m] if y - x == z - a and how[:3] in ('sam', 'pos')]

        def free(a):  # region address with no donor twin
            return rbase <= a < rbase + len(rimg) and (any(x <= a < y for x, y in near) or not any(x <= a < y for x, y in cover))

        def limits(c):
            t = blocks((c / 'delinks.txt').read_text(encoding='utf8'))[0][1]
            return {s[1]: int(s[3], 16) for s in map(ra.SEC.match, t) if s}
        last, rlast = limits(cfg).get('.bss'), limits(rcfg).get('.bss')

        def rng(a, z):
            """twin of [a, z)"""
            x = nm.addr(m, a)
            if z == last and z > a and x is not None and x < rlast:
                return x, rlast
            if z <= a:
                return x, x
            q = p.at(m, max(a, z - 1 & ~3))
            y = q + z - max(a, z - 1 & ~3) if q is not None else nm.addr(m, z)
            if z - base > len(img):  # .bss: ends where the next thing starts
                y = nm.addr(m, z) or (x + z - a if x is not None else None)
            return x, y

        items = sorted((int(s[4], 16), s[2], re.search(r'size=0x([0-9a-f]+)', s[3] or '')) for s in p.syms[m] if s and s[2] != 'label')
        ends = {a: (x, y, how) for a, z, x, y, how in p.pairs[m]}

        def span(a, z):
            """region range of a file section whose parts can be in another order"""
            if not p.pairs[m]:
                return (*rng(a, z), ())
            part = [(q, k, n) for q, k, n in items if a <= q < z]
            if not part or part[0][0] != a:
                return (*rng(a, z), ())
            lo, hi, how = [], [], []
            for (q, k, n), nx in zip(part, [x[0] for x in part[1:]] + [z]):
                if k == 'function':
                    if q not in ends:
                        how.append('none')
                        continue
                    x, y, h = ends[q]
                    how.append(h)
                else:
                    x, y = rng(q, nx)
                if x is None or y is None:
                    return None, None, ()
                lo.append(x)
                hi.append(y)
            return (min(lo), max(hi), how) if lo else (None, None, how)

        # symbols
        lines, seen = [], set()
        for s in p.syms[m]:
            if not s:
                continue
            a = int(s[4], 16)
            r = p.at(m, a) if s[2] != 'function' or p.pairs[m] else nm.addr(m, a)
            if (m, a) in gone:
                r = None
            if r is None:
                stats['symbols dropped'] += 1
                continue
            kind = s[3] or ''
            z = re.search(r'size=0x([0-9a-f]+)', kind)
            if s[2] == 'function':
                z = int(z[1], 16)
                x, y = ends[a][:2] if a in ends else rng(a, a + z)
                if y is None or y <= x:
                    stats['functions without end'] += 1
                    odd.append(('no end', m, s[1]))
                    continue
                kind = re.sub(r'size=0x[0-9a-f]+', f'size={y - x:#x}', kind)
            name = nm.text(s[1])
            seen.add(r)
            lines.append((r, f'{name} kind:{s[2]}{kind} addr:{r:#010x}{s[5]}'))
        for ln in (rcfg / 'symbols.txt').read_text(encoding='utf8').splitlines():
            s = ra.SYM.match(ln)
            if s and int(s[4], 16) not in seen and free(int(s[4], 16)):
                lines.append((int(s[4], 16), ln))
                stats['symbols of the region'] += 1
        lines.sort(key=lambda x: x[0])
        (dst / 'symbols.txt').write_text(''.join(x[1] + '\n' for x in lines), encoding='utf8', newline='\n')
        # references
        rel = {}
        for f, k, to, add, mod, rest in p.rels[m]:
            r = p.at(m, int(f, 16))
            if r is None:
                continue
            t = ''
            if to:
                v = p.target(m, r) - int(add or '0', 16) if k == 'load' else ra.branch(rimg, rbase, r, k)
                q = ['main' if x == 'main' else x if not x.startswith('overlay') else 'ov%03d' % int(re.search(r'\d+', x)[0])
                     for x in [mod or m]][0]
                w = nm.addr(q, int(to, 16)) if q in p.d else None
                if w != v:
                    odd.append(('reloc', m, f'{int(f, 16):#x}->{r:#x}', k, f'{to} twin {w and hex(w)} rom {v:#x}', mod))
                t = f' to:{v:#010x}'
            rel[r] = f'from:{r:#010x} kind:{k}{t}' + (f' add:{add}' if add else '') + (f' module:{mod}' if mod else '') + rest
        for ln in (rcfg / 'relocs.txt').read_text(encoding='utf8').splitlines():
            x = ra.REL.match(ln)
            if x and free(int(x[1], 16)):
                rel[int(x[1], 16)] = ln
                stats['relocs of the region'] += 1
        (dst / 'relocs.txt').write_text(''.join(rel[k] + '\n' for k in sorted(rel)), encoding='utf8', newline='\n')
        # files
        bl = blocks((cfg / 'delinks.txt').read_text(encoding='utf8'))
        head = blocks((rcfg / 'delinks.txt').read_text(encoding='utf8'))[0][1]
        want = []
        for ln in bl[0][1]:
            s = ra.SEC.match(ln)
            a, z = rng(int(s[2], 16), int(s[3], 16))
            want.append((s[1], a, z, s[4]))
        got = [(s[1], int(s[2], 16), int(s[3], 16), s[4]) for s in map(ra.SEC.match, head)]
        if want != got:
            odd.append(('sections', m, [x for x in want if x not in got], [x for x in got if x not in want]))
        txt, entry = ''.join(x + '\n' for x in head), []
        for path, body in bl[1:]:
            ok, secs, bad, whole = 'complete' in [x.strip() for x in body], [], 0, True
            for ln in body:
                s = ra.SEC.match(ln)
                if not s:
                    continue
                a, z = int(s[2], 16), int(s[3], 16)
                x, y, how = span(a, z)
                if x is None or y is None or y < x or y == x and z > a:
                    whole = False
                    continue
                for h in how:
                    h = h.replace(' moved', '').replace(' near', '')
                    if h[:1].isdigit():
                        profile.setdefault(path, h)
                    elif h == 'similar' and m == 'main':
                        profile[path] = '1.2/sp2p3'
                if how and s[1] == '.text':
                    if any(h == 'similar' or h == 'none' or h == 'position' for h in how):
                        n = p.compare(m, a & ~3, z + 3 & ~3)[2] if y - x == z - a and len(how) == 1 else -1
                        bad = -1 if n < 0 or bad < 0 else bad + n
                    secs.append(f'    {s[1]:<11} start:{x:#010x} end:{y:#010x}{s[4]}')
                    continue
                if z - base <= len(img) and z > a:
                    n = 0 if any(k[0] <= a and z <= k[1] for k in p.moves[m]) else p.compare(m, a & ~3, z + 3 & ~3)[2]
                    bad = -1 if n < 0 or bad < 0 or y - x != z - a else bad + n
                secs.append(f'    {s[1]:<11} start:{x:#010x} end:{y:#010x}{s[4]}')
            new = nm.text(path)
            stats['files'] += 1
            if not whole or not secs:
                stats['files without a place'] += 1
                todo.append(dict(module=m, donor=path, file=new, words=-2))
                continue
            if bad:
                todo.append(dict(module=m, donor=path, file=new, words=bad, secs=secs))
            stats['files same' if not bad else 'files changed'] += 1
            done.add(path)
            entry.append((path, new, ok and not bad, secs))
        while True:  # two files on the same bytes: the wider one is left out
            sp = sorted((int(q[2], 16), int(q[3], 16), n) for n, e in enumerate(entry) for q in map(ra.SEC.match, e[3]) if q[2] != q[3])
            bad = next(((a, b) for a, b in zip(sp, sp[1:]) if b[0] < a[1]), None)
            if not bad:
                break
            x = entry.pop(max(bad, key=lambda y: y[1] - y[0])[2])
            stats['files left out'] += 1
            todo[:] = [y for y in todo if y['donor'] != x[0]] + [dict(module=m, donor=x[0], file=x[1], words=-3, secs=x[3])]
        listed.update(x[0] for x in bl[1:])
        for path, new, ok, secs in entry:
            while new in place.values():  # two files with the same new name
                new = re.sub(r'(\.\w+)$', r'_b\1', new)
            place[path] = new
            txt += f'\n{new}:\n' + ('    complete\n' if ok else '') + ''.join(x + '\n' for x in secs)
        (dst / 'delinks.txt').write_text(txt, encoding='utf8', newline='\n')
    # every reference needs a symbol: the region's own one, or the reference goes (linker values such as SDK_AUTOLOAD_LIST)
    where = {m: out / 'config' / rv / 'arm9' / x[0].relative_to(dh / 'config' / dv / 'arm9') for m, x in p.d.items()}
    have, new_, lost = {}, defaultdict(dict), []
    for m, f in where.items():
        have[m] = {int(x[4], 16) for x in map(ra.SYM.match, (f / 'symbols.txt').read_text(encoding='utf8').splitlines()) if x}
    own = {m: {int(x[4], 16): x[0] for x in map(ra.SYM.match, (p.r[m][0] / 'symbols.txt').read_text(encoding='utf8').splitlines()) if x} for m in p.r}
    for m, f in where.items():
        keep = []
        for ln in (f / 'relocs.txt').read_text(encoding='utf8').splitlines():
            x = ra.REL.match(ln)
            if x and x[3] and x[5] and not x[5].startswith('overlays('):
                q, v = 'ov%03d' % int(x[5][8:-1]) if x[5].startswith('overlay(') else x[5], int(x[3], 16)
                if q in have and v not in have[q] and v & ~1 not in have[q]:
                    if v in own[q]:
                        new_[q][v] = own[q][v]
                    elif not any(a <= v < z for a, z in ((int(y[4], 16), int(y[4], 16) + int((re.search(r'size=0x([0-9a-f]+)', y[3] or '') or [0, '0'])[1], 16))
                                                        for y in map(ra.SYM.match, own[q].values()))):
                        lost.append(('lost', m, ln))
                        continue
            keep.append(ln)
        (f / 'relocs.txt').write_text(''.join(x + '\n' for x in keep), encoding='utf8', newline='\n')
    for q, x in new_.items():
        ln = (where[q] / 'symbols.txt').read_text(encoding='utf8').splitlines() + list(x.values())
        ln.sort(key=lambda y: int(ra.SYM.match(y)[4], 16) if ra.SYM.match(y) else 0)
        (where[q] / 'symbols.txt').write_text(''.join(y + '\n' for y in ln), encoding='utf8', newline='\n')
    odd += lost
    print('symbols taken from the region', {q: len(x) for q, x in new_.items()}, 'references dropped', [(x[1], x[2]) for x in lost][:12])
    # settings
    d, r = dh / 'config' / dv, out / 'config' / rv
    shutil.copy(rh / 'config' / rv / 'arm9/config.yaml', r / 'arm9/config.yaml')
    for f in ('compilers.txt', 'arm9/lcf_symbols.txt', 'arm9/inline_data.txt'):
        if (d / f).exists():
            t = nm.text((d / f).read_text(encoding='utf8'))

            def value(x):
                mod = re.search(r'ov\d{3}(?=_)', x[1])
                a = int(x[2], 16)
                for q in [mod[0]] if mod else nm.modules_of(a):
                    y = nm.addr(q, a)
                    if y is not None:
                        return f'{x[1]}{y:#010x}'
                return x[0]
            if f == 'compilers.txt':
                ln = {x.split(' ', 1)[0]: x for x in (d / f).read_text(encoding='utf8').splitlines() if x and x[0] != '#'}
                keep = [x for x in (d / f).read_text(encoding='utf8').splitlines() if not x or x[0] == '#' or x.split(' ', 1)[0] not in profile]
                t = ('\n'.join(re.sub(r'^\S+', lambda y: place.get(y[0], y[0]), x) for x in [q for q in keep if not q or q[0] == '#' or q.split(' ', 1)[0] in place] + sorted(f'{k} {v}' for k, v in profile.items() if k in place and v != '2.0/sp1p5' or k in ln)) + '\n')
            if 'lcf' in f:
                t = re.sub(r'(?m)^(\S+ = )(0x0[12][0-9a-f]{6})', value, t)
            (r / f).write_text(t, encoding='utf8', newline='\n')
    if (dh / 'config/asm_allowed.txt').exists():
        (out / 'config/asm_allowed.txt').write_text(nm.text((dh / 'config/asm_allowed.txt').read_text(encoding='utf8')),
                                                     encoding='utf8', newline='\n')
    if (d / 'reloc_fixes.txt').exists():
        def fix(x):
            y = p.at(x[1].split('/')[-1], int(x[2], 16))
            return f'{x[1]} {y:#010x}' if y else x[0]
        (r / 'reloc_fixes.txt').write_text(re.sub(r'(?m)^(\S+) (0x[0-9a-f]+)', fix, (d / 'reloc_fixes.txt').read_text(encoding='utf8')),
                                           encoding='utf8', newline='\n')

    # sources
    def src(f):
        rel_ = f.relative_to(dh).as_posix()
        t = nm.text(f.read_bytes().decode('utf8'))
        o = out / 'unplaced' / rel_ if rel_ in listed and rel_ not in place else out / place.get(rel_, nm.text(rel_))
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_bytes(t.encode('utf8'))
        return re.findall(r'(?<![\w.])0x0?2[0-3][0-9a-fA-F]{5}\b', re.sub(r'/\*.*?\*/|//[^\n]*', '', t, flags=re.S)) and rel_
    files = [f for r_ in ('src', 'include') for f in (dh / r_).rglob('*') if f.is_file()]
    with ThreadPoolExecutor(16) as ex:
        lit = [x for x in ex.map(src, files) if x]
    (out / 'todo.json').write_text(json.dumps(dict(todo=todo, odd=odd, literal_addresses=lit, unknown_names=nm.miss.most_common()), indent=1))
    print('moved', {m: len(v) for m, v in p.moves.items() if v}, dict(stats), '\nodd', Counter(x[0] for x in odd), '\nfiles with literal addresses', len(lit), '\nnames without twin',
          len(nm.miss), nm.miss.most_common(8))
    print('todo by module', Counter(x['module'] for x in todo).most_common(20))


if __name__ == '__main__':
    main()
