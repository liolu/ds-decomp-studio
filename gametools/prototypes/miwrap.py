"""miwrap.py NAME FILE OUT --profile P : route SDK internal calls through their public static-inline wrappers.

Nitro SDK headers define public names as `static inline` wrappers of internal ones (MI_CpuCopy16 -> MIi_CpuCopy16,
MI_CpuFill16 -> MIi_CpuClear16, ...). Calling through the inline wrapper adds one copy per argument in the IR; under
`-flag no-opt_propagation` those copies stay and change the argument scheduling around each bl (e.g. `add r2, r4, #K`
computed before `mov r1, r0`). For every `MIi_Xxx(` callee declared in FILE, the tool adds
`static inline void MI_Xxx(args) { MIi_Xxx(args); }` (same prototype) and replaces the calls, one callee at a time
then all, judges each with workbench.py and keeps the best in OUT.
Closed (with two tail fixes) func_ov122_02052ec0 in HoM r60 c24: 21 -> 18 diffs from the wrapper alone.
Run from the game dir.
"""
import json, os, re, subprocess, sys

WB = os.path.join('..', '..', '..', '..', 'studio', 'gametools', 'workbench.py')


def judge(name, path, prof):
    r = subprocess.run([sys.executable, WB, 'judge', '--profile', prof, name, path],
                       capture_output=True, text=True, timeout=110)
    t = r.stdout
    i = t.find('{"status')
    if i < 0:
        return 10 ** 6
    d = json.loads(t[i:])
    return 0 if d.get('match') else (d.get('diffs') or 10 ** 6) + (0 if d.get('status') == 'near' else 10 ** 5)


def wrap(src, callees):
    for c in callees:
        m = re.search(r'^(\w[\w\s\*]*?)\b' + c + r'\s*\(([^)]*)\)\s*;', src, re.M)
        if not m:
            continue
        ret, params = m.group(1).strip(), [p.strip() for p in m.group(2).split(',')]
        names = ['a%d' % k for k in range(len(params))]
        decl = ', '.join(re.sub(r'\s*\w*$', '', p) + ' ' + n if re.search(r'\w\s+\w+$', p) and not p.endswith('*')
                         else p + ' ' + n for p, n in zip(params, names))
        pub = c.replace('MIi_', 'MI_')
        body = ('return ' if ret != 'void' else '') + c + '(' + ', '.join(names) + ');'
        w = 'static inline %s %s(%s) {\n    %s\n}\n' % (ret, pub, decl, body)
        src = src[:m.end()] + '\n' + w + src[m.end():]
        fn = src.index(w) + len(w)
        src = src[:fn] + re.sub(r'\b' + c + r'\s*\(', pub + '(', src[fn:])
    return src


def main():
    a = sys.argv[1:]
    prof = a[a.index('--profile') + 1]
    name, path, out = a[0], a[1], a[2]
    src = open(path).read()
    callees = sorted(set(re.findall(r'\b(MIi_\w+)\s*\(', src)))
    best = (judge(name, path, prof), src)
    print('base', best[0], 'callees', callees)
    tries = [[c] for c in callees] + ([callees] if len(callees) > 1 else [])
    tmp = out + '.try.c'
    for t in tries:
        s = wrap(src, t)
        open(tmp, 'w').write(s)
        d = judge(name, tmp, prof)
        print(d, t)
        if d < best[0]:
            best = (d, s)
    open(out, 'w').write(best[1])
    os.remove(tmp)
    print('best', best[0], '->', out)


if __name__ == '__main__':
    main()
