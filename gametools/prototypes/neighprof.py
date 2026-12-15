"""neighprof.py NAME [--n 12]  (run from the game dir)

Prints the profiles of the matched functions closest in address to NAME in the
same module (main / ovNNN), read from config/eu/compilers.txt (+ the
`/* compiler: */` header of their src/ file when compilers.txt has no line,
which means the default MWCC_VERSION).  A draft header is often stale: the
neighbours' profile is the real one for a library block.

Closed func_ov123_020779c0 (r60 c42): header said 2.0/sp1p5 (266 diffs), all
neighbours were 1.2/sp2p3 -> 32 diffs at once, then a match.
"""
import argparse
import collections
import os
import re

ap = argparse.ArgumentParser()
ap.add_argument('name')
ap.add_argument('--n', type=int, default=12)
a = ap.parse_args()

m = re.search(r'(ov\d+_)?([0-9a-f]{8})$', a.name)
key = None
addr = None
prof = {}
for line in open('config/eu/compilers.txt', encoding='utf-8'):
    if line.startswith('#') or not line.strip():
        continue
    parts = line.split(None, 1)
    prof[os.path.basename(parts[0])[:-2]] = parts[1].strip()


def module_addr(fn):
    mm = re.search(r'func_(ov\d+_)?([0-9a-f]{8})$', fn)
    if not mm:
        return None, None
    return (mm.group(1) or 'main'), int(mm.group(2), 16)


# use symbols file to place named functions too
symaddr = {}
for root in ('config/eu',):
    for dp, dn, fns in os.walk(root):
        for f in fns:
            if f == 'symbols.txt':
                mod = os.path.basename(dp)
                for line in open(os.path.join(dp, f), encoding='utf-8', errors='replace'):
                    mm = re.match(r'(\S+) kind:function.*addr:0x([0-9a-fA-F]+)', line)
                    if mm:
                        symaddr[mm.group(1)] = (mod, int(mm.group(2), 16))

tgt = symaddr.get(a.name) or module_addr(a.name)
if tgt[0] is None:
    raise SystemExit('cannot place ' + a.name)
rows = []
for fn in os.listdir('src/auto') if os.path.isdir('src/auto') else []:
    if not fn.endswith(('.c', '.cpp')):
        continue
    base = fn.rsplit('.', 1)[0]
    ma = symaddr.get(base) or module_addr(base)
    if ma[0] != tgt[0] or base == a.name:
        continue
    p = prof.get(base)
    if p is None:
        try:
            h = open(os.path.join('src/auto', fn), encoding='utf-8', errors='replace').readline()
            mm = re.match(r'/\* compiler: (.*?) \*/', h)
            p = mm.group(1) if mm else '(default)'
        except OSError:
            p = '?'
    rows.append((abs(ma[1] - tgt[1]), ma[1], base, p))
rows.sort()
rows = rows[:a.n]
for d, ad, b, p in sorted(rows, key=lambda r: r[1]):
    print('%08x %-40s %s' % (ad, b, p))
c = collections.Counter(r[3] for r in rows)
print('MOST COMMON:', c.most_common(3))
