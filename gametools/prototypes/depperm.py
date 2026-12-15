"""depperm.py NAME FILE.c START END [--limit 120] [-j 6] : dependency-safe statement permutation of lines START..END
(1-based, inclusive, one simple statement per line), judged through prototypes/shapesweep.py (threads, so it works in an
agent shell where stmtperm.py's worker processes are refused). Profile = FILE's /* compiler: */ line.

Only orders that keep the relative order of every pair of lines that share a "resource" are generated: the resource of a
line is each I/O address `0x04xxxxxx` it touches and each identifier it writes (lhs) or reads. So hardware register
read-modify-writes stay in order, and stores of independent locals (e.g. `scr[0] = (void *)0x06003800;`) float between
them. Results: N status diffs size, best variant files in FILE's dir/depperm_NAME/vN.c.

Why: mwcc numbers virtual registers in source order; a constant stored to a stack array (pointer table chr/scr/pal)
placed between two RMWs of a display register gets a different colour than the RMW temp. PutEventTitle (HoM r60 c28)
went 35 -> 0 diffs: (1) loop-invariant constant hoist follows the FIRST constant assigned in the loop (prm.a = 7 before
prm.b = 0), (2) the pointer-table stores moved between the RMW lines of the BG control registers. Technique id:
stmt-order (hw-rmw-interleave).
"""
import itertools, os, re, subprocess, sys

def main():
    a = sys.argv[1:]
    if len(a) < 4:
        print(__doc__); return
    name, path, s, e = a[0], a[1], int(a[2]), int(a[3])
    limit = 120; j = '6'
    if '--limit' in a: limit = int(a[a.index('--limit') + 1])
    if '-j' in a: j = a[a.index('-j') + 1]
    lines = open(path).read().split('\n')
    win = lines[s - 1:e]
    def res(l):
        r = set(re.findall(r'0x04[0-9a-fA-F]{6}', l))
        code = re.sub(r'0x[0-9a-fA-F]+', '', l)
        ids = set(re.findall(r'[A-Za-z_]\w*(?:\[\w+\])?', code)) - {'u16', 'u32', 's32', 'u8', 'void', 's16', 'volatile'}
        return r | ids
    rs = [res(l) for l in win]
    n = len(win)
    out = []
    old = '\n'.join(win) + '\n'
    for perm in itertools.permutations(range(n)):
        ok = True
        pos = {k: i for i, k in enumerate(perm)}
        for x in range(n):
            for y in range(x + 1, n):
                if rs[x] & rs[y] and pos[x] > pos[y]:
                    ok = False; break
            if not ok: break
        if not ok or list(perm) == list(range(n)):
            continue
        out.append(old + '----\n' + '\n'.join(win[k] for k in perm) + '\n')
        if len(out) >= limit: break
    d = os.path.join(os.path.dirname(path), 'depperm_' + name)
    os.makedirs(d, exist_ok=True)
    vf = os.path.join(d, 'variants.txt')
    open(vf, 'w').write('====\n'.join(out))
    print(len(out), 'orders')
    here = os.path.dirname(os.path.abspath(__file__))
    ss = os.path.join('..', '..', '..', '..', 'studio', 'gametools', 'prototypes', 'shapesweep.py')
    r = subprocess.run([sys.executable, ss, name, path, vf, '-j', j], capture_output=True, text=True)
    rows = [l.split() for l in r.stdout.splitlines() if len(l.split()) == 5]
    rows.sort(key=lambda t: int(t[2]) if t[2].isdigit() else 10**6)
    for t in rows[:8]:
        print(' '.join(t), os.path.join(d, 'v%s.c' % t[0]))

if __name__ == '__main__':
    main()
