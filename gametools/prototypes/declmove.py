"""declmove.py NAME FILE PROFILE START END [top|bottom|swap]: moves each declaration line
(lines START..END, 1-based) to the top / bottom of that block, judges each, prints diffs.
Fast alternative to declorder when the block has many locals (one judge per local)."""
import json, subprocess, sys
name, path, prof, a, b, mode = sys.argv[1:7]
a, b = int(a) - 1, int(b)
src = open(path).read().split('\n')
block = src[a:b]
res = []
for i in range(len(block)):
    if mode == 'top':
        nb = [block[i]] + block[:i] + block[i + 1:]
    elif mode == 'bottom':
        nb = block[:i] + block[i + 1:] + [block[i]]
    else:
        if i + 1 >= len(block):
            continue
        nb = block[:]
        nb[i], nb[i + 1] = nb[i + 1], nb[i]
    out = path + '.dm%d.c' % i
    open(out, 'w').write('\n'.join(src[:a] + nb + src[b:]))
    r = subprocess.run([sys.executable, '../../../../studio/gametools/workbench.py', 'judge', '--profile', prof, name, out],
                       capture_output=True, text=True, timeout=60)
    try:
        d = json.loads(r.stdout.strip().splitlines()[-1])
        print(i, block[i].strip(), d.get('status'), d.get('diffs'), flush=True)
    except Exception:
        print(i, block[i].strip(), 'ERR', flush=True)
