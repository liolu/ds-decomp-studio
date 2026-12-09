"""typeglobals.py IN.c OUT.c : turn M2C_FIELD(&data_X, T *, OFF) accesses into fields of a typed extern struct
(one struct per global, members unk_OFF, padding unk_OFF[]), so mwcc sees distinct objects (typed-global-noalias)."""
import re, sys
SZ = {'s8':1,'u8':1,'s16':2,'u16':2,'s32':4,'u32':4,'void *':4,'f32':4}
s = open(sys.argv[1]).read()
pat = re.compile(r'M2C_FIELD\(&(data_\w+), ([\w ]+?) ?\*, (0x[0-9A-Fa-f]+|\d+)\)')
acc = {}
for g, t, o in pat.findall(s):
    acc.setdefault(g, {}).setdefault(int(o, 0), set()).add(t.strip())
out_types = []
ok = set()
for g, fields in acc.items():
    if not re.search(r'^extern M2C_UNK ' + g + ';', s, re.M):
        continue
    if any(len(ts) > 1 for ts in fields.values()):
        continue
    if re.search(r'&' + g + r' [-+]', s):  # used as an array base too: leave it
        continue
    offs = sorted(fields)
    good = True
    for a, b in zip(offs, offs[1:]):
        if a + SZ.get(next(iter(fields[a])), 4) > b:
            good = False
    if not good:
        continue
    ok.add(g)
    T = 'T_' + g
    lines = ['typedef struct {']
    pos = 0
    for o in offs:
        t = next(iter(fields[o]))
        al = SZ.get(t, 4)
        if o % al:
            good = False
        if o > pos:
            lines.append('    u8 unk_%X[0x%X];' % (pos, o - pos))
        lines.append('    %s unk_%X;' % (t, o))
        pos = o + SZ.get(t, 4)
    lines.append('} %s;' % T)
    if not good:
        ok.discard(g); continue
    out_types.append('\n'.join(lines))
    s = re.sub(r'^extern M2C_UNK ' + g + ';', 'extern %s %s;' % (T, g), s, flags=re.M)
def rep(m):
    g, t, o = m.groups()
    if g not in ok:
        return m.group(0)
    return '%s.unk_%X' % (g, int(o, 0))
s = pat.sub(rep, s)
first_extern = re.search(r'^extern ', s, re.M).start()
s = s[:first_extern] + '\n'.join(out_types) + '\n' + s[first_extern:]
open(sys.argv[2], 'w').write(s)
print('typed', len(ok), 'of', len(acc), sorted(set(acc) - ok))
