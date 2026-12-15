"""regopen.py - who opened each callee-saved register first (mwcc 2.0/sp1p5 colouring order).

    python build/hunt/r60/c35/t/regopen.py FILE.c FUNC [--map]

Runs mwcc_ra/radump.py on FILE and prints, in select (colouring) order, the FIRST vreg coloured with each
register r4..r11 and lr/ip, then every vreg of those registers with its neighbours. With --map it also runs
radump --map --only on those vregs, so you see which source value each one is (local variable or temp).

Why: mwcc colours in stack order (for low-degree nodes that means highest vreg index first) and picks the LOWEST free
register. A callee-saved register opens the first time a node finds r0-r3/ip/lr taken. After that, every later node
takes it before ip/lr. So "target uses ip/lr, mine uses r7/r9/sl" means one of MY vregs coloured too EARLY opened
that register. Local variables get low vreg indices (coloured last); expression and CSE temps get indices in code
order. The fix is to turn the vreg that opens the register into a temp or into a local, depending on which way the
order is wrong:
 - func_ov119_020ea92c: block-1 `n` was a high-index temp that opened r7 before the bitfield temp. Giving the third
   block its own n3/len3 plus `q += n * 4 / 4` got the right shape (4 diffs). The register came right with
   profquick: -flag no-opt_common_subs. MATCH.
 - GetHookAooNo: the dist-loop locals o/dx/dy opened r9/sl before the sort-loop temps. Abs as a ternary and
   data[list[i]].f inline, with no o/dx/dy locals, so they became temps. MATCH.
"""
import re, subprocess, sys
RAD = '../../../../studio/gametools/prototypes/mwcc_ra/radump.py'


def main():
    f, func = sys.argv[1], sys.argv[2]
    out = subprocess.run([sys.executable, RAD, f, '--func', func], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL, timeout=110).stdout
    att = out.split('== ')[-1]
    order = att.split('select order:')[1].split('\n')[0].split()
    col, nb = {}, {}
    for m in re.finditer(r'\n   v(\d+) +r(\d+) .*?nb \[([^\]]*)\]', att):
        col[m.group(1)] = int(m.group(2)); nb[m.group(1)] = m.group(3)
    seen = {}
    for pos, v in enumerate(order):
        r = col.get(v)
        if r is not None and (r >= 4) and r not in seen:
            seen[r] = (pos, v)
    print('first opener per register (select position, vreg):')
    for r in sorted(seen):
        print('  r%-2d  pos %3d  v%s' % (r, seen[r][0], seen[r][1]))
    interesting = [v for v in order if col.get(v, 0) >= 9 or col.get(v) in (12, 14)]
    print('vregs in r9+/ip/lr (select order):')
    for v in interesting:
        print('  v%-4s r%-2d nb [%s]' % (v, col[v], nb[v][:120]))
    if '--map' in sys.argv:
        only = ','.join(sorted({seen[r][1] for r in seen} | set(interesting), key=int))
        mp = subprocess.run([sys.executable, RAD, f, '--func', func, '--map', '--only', only, '-j', '4'],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=110).stdout
        for line in mp.splitlines():
            if re.search(r'\sv\d+(\s|$)', line) and not line.lstrip().startswith('v'):
                print(line)


if __name__ == '__main__':
    main()
