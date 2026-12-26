"""regionalign.py : address map between two region versions of one game, from the ROM bytes and the donor's relocations.

Used by regionport.py. Each module is aligned word by word once references are masked (unique runs of words as anchors,
then extension), so inserted or removed code shifts what follows. Addresses without bytes (.bss, dtcm) are voted by the
references of the aligned words; between two voted neighbours with the same shift the shift is kept.
Run alone: regionalign.py DONOR_DIR DONOR_VER REGION_DIR REGION_VER -> statistics per module.
Technique id: region-transplant (Heroes of Mana USA / JP, 2026-12-26).
"""
import bisect
import re
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

REL = re.compile(r'^from:0x([0-9a-f]+) kind:(\S+)(?: to:0x([0-9a-f]+))?(?: add:(-?0x[0-9a-f]+))?(?: module:(\S+))?(.*)$', re.M)
SYM = re.compile(r'^(\S+) kind:(\w+)(\([^)]*\))? addr:0x([0-9a-f]+)(.*)$')
SEC = re.compile(r'^\s+(\.\w+)\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)(.*)$')


def modules(home, ver):
    """{name: (config dir, base, bytes)}: main, itcm, dtcm, ov000..."""
    cfg, ext, out = home / 'config' / ver / 'arm9', home / 'extract' / ver, {}
    for n, f, d in (('main', 'arm9', cfg), ('itcm', 'itcm', cfg / 'itcm'), ('dtcm', 'dtcm', cfg / 'dtcm')):
        y = (ext / 'arm9' / f'{f}.yaml').read_text()
        out[n] = (d, int(re.search(r'base_address: (\d+)', y)[1]), (ext / 'arm9' / f'{f}.bin').read_bytes())
    y = (ext / 'arm9_overlays/overlays.yaml').read_text()
    base = {int(a): int(b) for a, b in re.findall(r'id: (\d+)\n\s+base_address: (\d+)', y)}
    for d in sorted((cfg / 'overlays').iterdir()):
        n = int(d.name[2:])
        out[d.name] = (d, base[n], (ext / 'arm9_overlays' / f'{d.name}.bin').read_bytes())
    return out


def branch(img, base, site, kind):
    """target of the call or branch at `site`"""
    o = site - base
    if kind.startswith('thumb'):
        a, b = struct.unpack_from('<2H', img, o)
        v = (a & 0x7ff) << 12 | (b & 0x7ff) << 1
        v = site + 4 + (v - (1 << 23) if v >> 22 & 1 else v)
        return v & ~3 if kind == 'thumb_call_arm' else v
    w, = struct.unpack_from('<I', img, o)
    v = (w & 0xffffff) << 2
    v = site + 8 + (v - (1 << 26) if v >> 25 & 1 else v)
    return v + (w >> 23 & 2 if w >> 28 == 0xf else 0)


def mask(w, i, thumb):
    """word without its references"""
    if i in thumb:
        if 0x01ff8000 <= w < 0x02400000:
            return -1
        a, b = w & 0xffff, w >> 16
        a, b = (h & 0xf800 if h >> 11 >= 0x1d else h for h in (a, b))
        return a | b << 16 | 1 << 32
    if 0x01ff8000 <= w < 0x02400000 or 0x027e0000 <= w < 0x027e4000:
        return -1
    if w >> 24 & 0xf == 0xb or w >> 25 == 0x7d:
        return (0xfa if w >> 28 == 0xf else w >> 24) | 1 << 33
    if w >> 24 & 0xf == 0xa:
        return w >> 24 | 1 << 34
    return w


def words(img, thumb=()):
    n = len(img) // 4
    return [mask(w, i, thumb) for i, w in enumerate(struct.unpack(f'<{n}I', img[:n * 4]))]


def align(a, b, k=6):
    """monotonic list of (i, j, n): a[i:i+n] ~ b[j:j+n]; small mismatches inside a run stay in the run"""
    def grams(x):
        d = {}
        for i in range(len(x) - k + 1):
            t = tuple(x[i:i + k])
            d[t] = -1 if t in d else i
        return d
    ga, gb = grams(a), grams(b)
    pts = sorted((i, gb[t]) for t, i in ga.items() if i >= 0 and gb.get(t, -1) >= 0)
    tail, idx, prev = [], [], []
    for p, (i, j) in enumerate(pts):  # longest increasing run of anchors
        q = bisect.bisect_left(tail, j)
        if q == len(tail):
            tail.append(j)
            idx.append(p)
        else:
            tail[q], idx[q] = j, p
        prev.append(idx[q - 1] if q else -1)
    chain, p = [], idx[-1] if idx else -1
    while p >= 0:
        chain.append(pts[p])
        p = prev[p]
    chain.reverse()
    chain = [(0, 0)] * (a[:1] == b[:1]) + chain + [(len(a), len(b))]
    runs = []
    i0, j0 = 0, 0
    for i, j in chain:
        if i < i0 or j < j0:
            continue
        gi, gj = i - i0, j - j0
        if gi == gj:
            if gi:
                runs.append((i0, j0, gi))
        else:  # the shift changes in this gap: extend from both sides, the rest has no twin
            f = 0
            while f < min(gi, gj) and a[i0 + f] == b[j0 + f]:
                f += 1
            r = 0
            while r < min(gi, gj) - f and a[i - 1 - r] == b[j - 1 - r]:
                r += 1
            if f:
                runs.append((i0, j0, f))
            if r:
                runs.append((i - r, j - r, r))
        i0, j0 = i, j
    out = []
    for i, j, n in runs:
        if out and out[-1][0] + out[-1][2] == i and out[-1][1] + out[-1][2] == j:
            out[-1] = (out[-1][0], out[-1][1], out[-1][2] + n)
        else:
            out.append((i, j, n))
    return out


class Port:
    """EU -> region address map. at(module, address) -> address in the region or None."""

    def __init__(self, dh, dv, rh, rv, pairs=(), moves=True, names=None):
        self.d, self.r = modules(Path(dh), dv), modules(Path(rh), rv)
        self.runs, self.syms, self.rels, self.aw, self.bw = {}, {}, {}, {}, {}
        for m, (cfg, base, img) in self.d.items():
            self.syms[m] = [SYM.match(x) for x in (cfg / 'symbols.txt').read_text(encoding='utf8').splitlines()]
            self.rels[m] = [x.groups() for x in REL.finditer((cfg / 'relocs.txt').read_text(encoding='utf8'))]
            thumb = set()
            for s in self.syms[m]:
                if s and s[2] == 'function' and s[3].startswith('(thumb'):
                    o, z = int(s[4], 16) - base, int(re.search(r'size=(0x[0-9a-f]+)', s[3])[1], 16)
                    thumb.update(range(o // 4, (o + z + 3) // 4))
            _, rb, rimg = self.r[m]
            aw = words(img, thumb)
            runs = align(aw, words(rimg))
            if thumb:  # thumb words of the region: from the first map
                tb = {j + t - i for i, j, n in runs for t in range(i, i + n) if t in thumb}
                lo, hi = min(tb, default=0), max(tb, default=-1)
                tb |= {x for x in range(lo, hi + 1) if len(thumb) > .9 * (max(thumb) - min(thumb) + 1)}
                runs = align(aw, words(rimg, tb))
                self.bw[m] = words(rimg, tb)
            else:
                self.bw[m] = words(rimg)
            self.runs[m], self.aw[m] = runs, aw
        self.start = {m: [r[0] for r in v] for m, v in self.runs.items()}
        self.moves = {m: [] for m in self.d}
        self.pairs = {m: [] for m in self.d}
        for m, a, z, x, y, _n, how in pairs:
            if how != 'none':
                self.pairs[m].append((a, z, x, y, how))
        for v in self.pairs.values():
            v.sort()
        self.pstart = {m: [x[0] for x in v] for m, v in self.pairs.items()}
        self.limit = {}  # region module: end of its .bss
        for m, (cfg, base, img) in self.r.items():
            z = [int(x, 16) for x in re.findall(r'(?m)^\s+\.\w+\s+start:0x[0-9a-f]+ end:0x([0-9a-f]+) kind:', (cfg / 'delinks.txt').read_text(encoding='utf8'))]
            self.limit[m] = max(z + [base + len(img)])
        self.named, self.names = {}, names or {}
        for m, v in self.syms.items():
            for s in v:
                if s and s[2] != 'function' and s[1] in self.names:
                    self.named[m, int(s[4], 16)] = self.names[s[1]]
        self.vote()
        if moves and not pairs:
            self.find_moves()
        self.vote()

    def pattern(self, m, a, z, thumb):
        """bytes regex of the donor code, its references left open"""
        base, img = self.d[m][1:]
        b, o, out = img[a - base:z - base], 0, b''
        while o < len(b):
            if thumb:
                h, = struct.unpack_from('<H', b, o)
                nxt = struct.unpack_from('<H', b, o + 2)[0] if o + 4 <= len(b) else 0
                if h >> 11 == 0x1e and nxt >> 11 in (0x1d, 0x1f):
                    out, o = out + b'....', o + 4
                    continue
                w = struct.unpack_from('<I', b, o)[0] if (a + o) % 4 == 0 and o + 4 <= len(b) else 0
                if 0x01ff8000 <= w < 0x02400000:
                    out, o = out + b'....', o + 4
                    continue
                out, o = out + re.escape(b[o:o + 2]), o + 2
                continue
            w = b[o:o + 4]
            k = mask(int.from_bytes(w, 'little'), 0, ()) if len(w) == 4 else 0
            out += b'....' if k == -1 else (b'...[\xfa\xfb]' if w[3] >> 1 == 0x7d else b'...' + re.escape(w[3:])) if k >> 32 else re.escape(w)
            o += 4
        return out

    def find_moves(self):
        """functions that the alignment does not pair but whose code is elsewhere in the region, once"""
        for m in self.d:
            taken, new = set(), []
            for s in self.syms[m]:
                if not s or s[2] != 'function':
                    continue
                a = int(s[4], 16)
                z = a + int(re.search(r'size=(0x[0-9a-f]+)', s[3])[1], 16)
                th = s[3].startswith('(thumb')
                x, y, n = self.compare(m, a & ~3, z + 3 & ~3)
                if n == 0:
                    taken.add(x + a % 4)
                elif z - a >= 4:
                    new.append((a, z, th))
            rb, rimg = self.r[m][1:]
            for a, z, th in new:
                pat = re.compile(b'(?=' + self.pattern(m, a, z, th) + b')', re.S)
                hit = [rb + x.start() for x in pat.finditer(rimg) if x.start() % (2 if th else 4) == 0]
                hit = [x for x in hit if x not in taken]
                if len(hit) == 1:
                    self.moves[m].append((a, z, hit[0]))
                    taken.add(hit[0])
            self.moves[m].sort()

    def at(self, m, addr):
        base, img, rb = self.d[m][1], self.d[m][2], self.r[m][1]
        o = addr - base
        q = bisect.bisect_right(self.pstart[m], addr) - 1
        if q >= 0:
            a, z, x, y, _ = self.pairs[m][q]
            if addr < z:
                return x + addr - a if addr == a or y - x == z - a and self.pairs[m][q][4][:3] in ('sam', 'pos') else None
        if (m, addr) in self.named:
            return self.named[m, addr]
        for a, z, r in self.moves[m]:
            if a <= addr < z:
                return r + addr - a
        if 0 <= o < len(img):
            p = bisect.bisect_right(self.start[m], o // 4) - 1
            if p >= 0:
                i, j, n = self.runs[m][p]
                if o // 4 < i + n:
                    return rb + o + (j - i) * 4
            return None
        t = self.bss.get(m)
        if not t:
            return None
        p = bisect.bisect_right(t[0], addr) - 1
        if p >= 0 and t[0][p] == addr:
            return addr + t[1][p]
        if p >= 0 and (p == len(t[0]) - 1 or t[1][p] == t[1][p + 1]) and addr + t[1][p] <= self.limit[m]:
            return addr + t[1][p]
        return None

    def target(self, m, site):
        """address that the region's word at `site` (region address) refers to, None if it is no reference"""
        base, img = self.r[m][1:]
        o = site - base
        return struct.unpack_from('<I', img, o)[0] if 0 <= o <= len(img) - 4 else None

    def vote(self):
        v, w, self.bss = defaultdict(Counter), defaultdict(Counter), {}
        for m, rels in self.rels.items():
            for f, k, to, add, mod, _ in rels:
                if k != 'load' or not mod or mod.startswith('overlays('):
                    continue
                q = 'ov%03d' % int(mod[8:-1]) if mod.startswith('overlay(') else mod
                to = int(to, 16)
                if q not in self.d:
                    continue
                here = self.at(m, int(f, 16))
                if here is not None and 0 <= to - self.d[q][1] < len(self.d[q][2]):
                    if self.pairs[q]:
                        w[q, to][self.target(m, here) - int(add or '0', 16)] += 1
                    continue
                if here is not None:
                    t = self.target(m, here) - int(add or '0', 16)
                    if self.r[q][1] <= t <= self.limit[q]:
                        v[q, to][t - to] += 1
        known = {(q, x[0]) for q, y in self.pairs.items() for x in y}
        for k, c in w.items():
            t, n = c.most_common(1)[0]
            if k not in known and k not in self.named and n > sum(c.values()) / 2 and self.at(*k) != t \
                    and 0 <= t - self.r[k[0]][1] < len(self.r[k[0]][2]):
                self.named[k] = t
        self.split = [(k, dict(c)) for k, c in v.items() if len(c) > 1]
        for (q, to), c in sorted(v.items()):
            t = self.bss.setdefault(q, ([], []))
            t[0].append(to)
            t[1].append(c.most_common(1)[0][0])
        for m, (_, base, img) in self.d.items():  # the end of the image is the start of .bss
            t = self.bss.setdefault(m, ([], []))
            e = base + len(img)
            if not t[0] or t[0][0] != e:
                t[0].insert(0, e)
                t[1].insert(0, self.r[m][1] + len(self.r[m][2]) - e)

    def compare(self, m, lo, hi):
        """(region start, region end, differing words) of the donor range; start None when an end has no twin"""
        if any(x[0] <= lo and hi <= x[1] + 3 for x in self.moves[m]):
            a = self.at(m, lo)
            return a, a + hi - lo, 0
        a, b = self.at(m, lo), self.at(m, hi - 4)
        if a is None or b is None:
            return None, None, -1
        b += 4
        if b - a != hi - lo:
            return a, b, -1
        i, j = (lo - self.d[m][1]) // 4, (a - self.r[m][1]) // 4
        n = (hi - lo + 3) // 4
        return a, b, sum(x != y for x, y in zip(self.aw[m][i:i + n], self.bw[m][j:j + n]))


def main():
    p = Port(*sys.argv[1:5])
    tot = Counter()
    for m in p.d:
        c, bad = Counter(), []
        for s in p.syms[m]:
            if not s or s[2] != 'function':
                continue
            a, z = int(s[4], 16), int(re.search(r'size=(0x[0-9a-f]+)', s[3])[1], 16)
            n = p.compare(m, a, a + (z + 3 & ~3))[2]
            k = 'same' if n == 0 else 'lost' if n < 0 else 'near'
            c[k] += 1
            c[k + ' bytes'] += z
            if n:
                bad.append((s[1], z, n))
        tot += c
        if bad:
            print(m, dict(c), bad[:6])
    miss = Counter(m for m in p.d for s in p.syms[m] if s and p.at(m, int(s[4], 16)) is None)
    print('TOTAL', dict(tot), '\nsymbols without address', dict(miss), '\nbss votes that disagree', len(p.split), p.split[:5])


if __name__ == '__main__':
    main()
