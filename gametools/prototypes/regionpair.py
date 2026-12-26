"""regionpair.py DONOR VER REGION VER PAIRS.json [HITS.json] : which function of the region is each donor function.

For regions whose libraries were built with another compiler (HoM Japan: NitroSDK in 1.2/sp2p3 instead of 2.0/sp1p5), equal
bytes are not enough. Every function gets its candidate places: where its masked bytes are found in the region, and where
its code compiled with other settings is found (HITS.json from the compile sweep: [[module, function, profile, size,
[offsets]]]). The heaviest increasing chain of candidates is kept, then the functions left between two paired
neighbours are paired by position when both versions have as many. PAIRS.json: [[module, start, end, region start,
region end, name, how]]. Used by regionalign.Port(pairs=...). Technique id: region-transplant.
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regionalign as ra  # noqa: E402


def functions(cfg):
    out = []
    for ln in (cfg / 'symbols.txt').read_text(encoding='utf8').splitlines():
        s = ra.SYM.match(ln)
        if s and s[2] == 'function':
            a = int(s[4], 16)
            out.append((a, a + int(re.search(r'size=(0x[0-9a-f]+)', s[3])[1], 16), s[1], s[3].startswith('(thumb')))
    return sorted(out)


def chain(items):
    """items: [(index, place, weight, data)] -> heaviest subset with index and place both increasing"""
    items = sorted(items, key=lambda x: (x[0], -x[1]))
    pl = {p: i + 1 for i, p in enumerate(sorted({x[1] for x in items}))}
    tree, prev = [(0, -1)] * (len(pl) + 1), []
    for n, (_, p, w, _d) in enumerate(items):
        i, best = pl[p] - 1, (0, -1)
        while i:
            best = max(best, tree[i])
            i &= i - 1
        prev.append(best[1])
        i, v = pl[p], (best[0] + w, n)
        while i < len(tree):
            tree[i] = max(tree[i], v)
            i += i & -i
    n, out = max(tree)[1], []
    while n >= 0:
        out.append(items[n])
        n = prev[n]
    return out[::-1]


def main():
    dh, dv, rh, rv, dst = sys.argv[1:6]
    p = ra.Port(dh, dv, rh, rv, moves=False)
    hits, refs = defaultdict(dict), {}
    if len(sys.argv) > 6:
        for m, n, prof, size, offs, rel in json.load(open(sys.argv[6])):
            for o in offs:
                hits[m, n].setdefault((p.r[m][1] + o, size), prof)
                refs[m, n, p.r[m][1] + o, prof] = rel
    out, stats = [], Counter()
    for m, (cfg, base, img) in p.d.items():
        eu, here = functions(cfg), functions(p.r[m][0])
        rb, rimg = p.r[m][1:]
        ends = {a: z for a, z, *_ in here}
        named = {n: (a, z) for a, z, n, _ in here if not n.startswith('func_')}
        items, cache = [], {}
        for i, (a, z, name, th) in enumerate(eu):
            pat = p.pattern(m, a, z, th)
            if pat not in cache:
                cache[pat] = [x.start() for x in re.finditer(b'(?=' + pat + b')', rimg, re.S) if x.start() % (2 if th else 4) == 0]
            c = {(rb + o, z - a): 'same' for o in cache[pat]}
            for k, prof in hits[m, name].items():
                c.setdefault(k, prof)
            for (o, size), how in c.items():
                known = o in ends
                items.append((i, o, size * (4 if known else 1) + (2 if how == 'same' else 0) + (1 if o == a else 0), (size, how)))
        got = {i: (o, o + d[0], d[1]) for i, o, _, d in chain(items)}
        # code linked in another order: weak links of the chain between moved neighbours are dropped, then a place next to
        # a paired neighbour, a single free place, and what is left between two neighbours by position
        cand = defaultdict(list)
        for i, o, _, d in items:
            if o in ends:
                cand[i].append((o, o + d[0], d[1]))
        uniq = {i: v[0] for i, v in cand.items() if len({x[0] for x in v}) == 1 and v[0][1] - v[0][0] >= 24}
        own = Counter(v[0] for v in uniq.values())
        uniq = {i: v for i, v in uniq.items() if own[v[0]] == 1}
        for i, v in uniq.items():
            if i not in got or got[i][0] != v[0]:
                got[i] = (*v[:2], v[2] + ' moved')
        for i in list(got):
            if i in uniq:
                continue
            near = [got[k][0] - got[i][0] for k in range(max(0, i - 6), min(len(eu), i + 7)) if k in uniq]
            if near and min(map(abs, near)) > 0x2000:
                del got[i]
        order = sorted(ends)
        nxt = dict(zip(order, order[1:]))
        prv = dict(zip(order[1:], order))
        while True:
            used, n0 = {v[0] for v in got.values()}, len(got)
            for i in range(len(eu)):
                if i in got:
                    continue
                want = set()
                for k in (i - 1, i + 1):  # mwcc 1.2 writes the functions of a file in reverse order
                    if k in got:
                        want |= {nxt.get(got[k][0]), prv.get(got[k][0])}
                v = [x for x in cand[i] if x[0] in want and x[0] not in used]
                if v:
                    got[i] = (*v[0][:2], v[0][2] + ' near')
                    used.add(v[0][0])
            for i in range(len(eu)):
                v = {x[0]: x for x in cand[i] if x[0] not in used}
                if i not in got and len(v) == 1 and eu[i][1] - eu[i][0] >= 12:
                    x, = v.values()
                    got[i] = (*x[:2], x[2] + ' moved')
                    used.add(x[0])
            keys = sorted(got)
            edge = [(-1, (rb, rb))] * (0 not in got) + [(k, got[k]) for k in keys] + [(len(eu), (rb + len(rimg), 0))]
            for (i, x), (j, y) in zip(edge, edge[1:]):
                if j - i < 2:
                    continue
                if x[1] <= y[0]:
                    fr = [f for f in here if x[1] <= f[0] < y[0]]
                elif i >= 0 and j < len(eu):
                    fr = [f for f in here if y[1] <= f[0] < x[0]][::-1]
                else:
                    continue
                if len(fr) == j - i - 1 and not any(f[0] in used for f in fr):
                    for k, f in zip(range(i + 1, j), fr):
                        if eu[k][3] == f[3]:
                            got[k] = (f[0], f[1], 'position')
                            used.add(f[0])
            if len(got) == n0:
                break
        taken = {v[0] for v in got.values()}
        for i, (a, z, name, th) in enumerate(eu):  # SVC wrappers: every ROM has them in another order
            if name in named and named[name][0] not in taken and (i not in got or 'similar' in got[i][2]) and z - a < 8:
                got[i] = (*named[name], 'same')
        for i, (a, z, name, th) in enumerate(eu):
            if i in got:
                out.append([m, a, z, *got[i][:2], name, got[i][2]])
                stats[got[i][2]] += 1
            else:
                out.append([m, a, z, 0, 0, name, 'none'])
                stats['none'] += 1
        n = [x[5] for x in out if x[0] == m and x[6] == 'none']
        pos = sum(x[0] == m and x[6] == 'position' for x in out)
        cov = {x[3] for x in out if x[0] == m}
        new = [f[2] for f in here if f[0] not in cov]
        if n or pos or new:
            print(m, 'functions', len(eu), '/', len(here), 'position', pos, 'none', len(n), n[:6], 'region only', len(new), new[:6])
    # functions of the same shape: the callers say which is which
    for _ in range(4):
        at = {(x[0], x[1]): x for x in out}
        name = {x[5]: (x[0], x[1]) for x in out}
        size = {(m, a): z for m in p.d for a, z, *_ in functions(p.r[m][0])}
        vt = defaultdict(Counter)
        for m, rels in p.rels.items():
            fn = sorted(x[1:5] + [x[6]] for x in out if x[0] == m and x[3])
            st = [x[0] for x in fn]
            for f, k, to, add, mod, _r in rels:
                if not to or not mod or mod.startswith('overlays('):
                    continue
                q = 'ov%03d' % int(mod[8:-1]) if mod.startswith('overlay(') else mod
                f, i = int(f, 16), 0
                i = ra.bisect.bisect_right(st, f) - 1
                if (q, int(to, 16)) not in at:
                    continue
                if i >= 0 and f < fn[i][1]:
                    if not fn[i][4].startswith('same') or fn[i][4] != 'same' and fn[i][1] - fn[i][0] < 40:
                        continue
                    r = fn[i][2] + f - fn[i][0]
                else:
                    r = p.at(m, f)
                    if r is None:
                        continue
                vt[q, int(to, 16)][p.target(m, r) - int(add or '0', 16) if k == 'load' else ra.branch(p.r[m][2], p.r[m][1], r, k)] += 1
        for (m, fnm, x, prof), rel in refs.items():
            q = at.get(name.get(fnm))
            if not q or q[3] != x:
                continue
            for off, t, sym, add in rel:
                if sym in name and t in (1, 2, 28, 29):
                    vt[name[sym]][p.target(m, x + off) - add if t == 2 else ra.branch(p.r[m][2], p.r[m][1], x + off, 'arm_call')] += 1
        moved = {}
        for k, c in vt.items():
            t, n = c.most_common(1)[0]
            if n > sum(c.values()) / 2 and at[k][3] != t and (k[0], t) in size:
                moved[k] = t
        if not moved:
            break
        freed = defaultdict(list)
        for k, t in moved.items():
            if at[k][3]:
                freed[k[0]].append(at[k][3])
        new = {(k[0], t) for k, t in moved.items()}
        for x in out:  # who loses its place takes a freed one of its size
            if x[3] and (x[0], x[3]) in new and (x[0], x[1]) not in moved:
                f = [a for a in freed[x[0]] if (x[0], a) not in new and size.get((x[0], a), a) - a == x[4] - x[3]]
                x[3], x[4], x[6] = (f[0], size[x[0], f[0]], x[6]) if f else (0, 0, 'none')
                if f:
                    freed[x[0]].remove(f[0])
        for k, t in moved.items():
            x, was = at[k], at[k][4] - at[k][3]
            x[3], x[4] = t, size[k[0], t]
            if x[6] == 'none' or x[4] - x[3] != was:
                x[6] = 'position'
        print('by the callers', len(moved), [(at[k][5], hex(t)) for k, t in list(moved.items())[:6]])
    # a small function found inside another one is not there any more in the region
    for m in p.d:
        here = sorted((x for x in out if x[0] == m and x[3]), key=lambda x: (x[3], -x[4]))
        end = 0
        for x in here:
            if x[3] < end:
                x[3], x[4], x[6] = 0, 0, 'none'
            end = max(end, x[4])
    votes = defaultdict(Counter)
    for m, a, z, x, y, name, how in out:
        for off, t, sym, add in refs.get((m, name, x, how.replace(' moved', '').replace(' near', '')), ()):
            v = p.target(m, x + off)
            if t != 2:
                v = x + off + 8 + ((v & 0xffffff ^ 0x800000) - 0x800000) * 4 + (v >> 23 & 2 if v >> 28 == 0xf else 0)
                add = 0
                if t not in (1, 28, 29):
                    continue
            votes[sym][v - add] += 1
    json.dump(dict(pairs=out, names={k: c.most_common(1)[0][0] for k, c in votes.items() if not k.startswith(('.', '@'))}), open(dst, 'w'))
    print('names', len(votes), 'disagree', [(k, dict(c)) for k, c in votes.items() if len(c) > 1 and not k.startswith(('.', '@'))][:12])
    print(dict(stats))


if __name__ == '__main__':
    main()
