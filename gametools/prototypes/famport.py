"""famport.py - matched function -> its open twins: same instructions, only the symbols and the numbers differ.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/famport.py [--list N] [-j N] [--prof "2.0/sp1p6 -thumb"]

clone_match.py wants the same bytes once relocated; this one reads the disassembly, so a member offset or a constant may
differ too. Symbols and numbers are paired by position; a name or a number that would need two values is left alone when
the twin agrees with it somewhere. Every module, ARM and Thumb, all pairs in one judging run.
Exact ones: build/hunt/versionsweep/found_fam.json, for sweepcommit.py. --list N: only the N biggest families without any
matched member, bytes in all: one match there is worth the whole family (GTA Chinatown Wars, 2026-12-24: 715 families,
589 KB of the 2.5 MB left, up to 41 copies).
"""
import argparse, collections, json, re, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import versionsweep as vs  # noqa: E402
am, pc = vs.am, vs.pc
_c = pc.BASE_FLAGS
import cppsweep as cs  # noqa: E402
CPP_FLAGS, pc.BASE_FLAGS = pc.BASE_FLAGS, _c
TOK = re.compile(r'#-?(?:0x)?[0-9a-f]+|\.L_\w+|\b(?:func|data)_\w+|(?<![\w.])_\w+')


def families():
    """{shape: [(name, bytes, tokens)]}; the name of a label says nothing, its place does."""
    out = collections.defaultdict(list)
    for p in sorted(am.ASM_DIR.glob('*.s')):
        for m in re.finditer(r'^(\S+): .*?^\s+(arm|thumb)_func_end \1$', p.read_text(encoding='utf-8'), re.S | re.M):
            ins, words, last = [], {}, None
            for l in m[0].split('\n')[1:-1]:
                l = l.split(';')[0].strip()
                if w := re.match(r'^(\.L_\w+): \.word (\S+)', l):
                    words[w[1]] = w[2]
                elif l and not l.startswith('.') and not l.endswith(':'):
                    ins.append(l)
            toks = [words.get(t, 'L') if t[0] == '.' else t.replace('#', '') for l in ins for t in TOK.findall(l)]
            size = sum(4 if m[2] == 'arm' or l.startswith(('bl ', 'blx ')) and not re.match(r'blx r', l) else 2 for l in ins)
            out[m[2] + '\n'.join(TOK.sub('@', l) for l in ins)].append((m[1], size, toks))
    return out


def num(t):
    try:
        return int(t, 0)
    except ValueError:
        return None


def port(src, old, new, a, b):
    """The source of `old` for `new`; a, b: their tokens."""
    names, numbers = {old: new}, collections.defaultdict(set)
    for x, y in zip(a, b):
        if num(x) is not None and num(y) is not None:
            numbers[num(x)].add(num(y))
        elif num(x) is None and num(y) is None and x != 'L':
            if names.setdefault(x, y) != y:
                return []
        elif x != y:
            return []
    same = re.sub(r'\b\w+\b', lambda m: names.get(m[0], m[0]), src)
    one = {k: next(iter(v)) for k, v in numbers.items() if len(v) == 1 and k not in v}
    NUM = r'(?<![\w.])(?:0x[0-9A-Fa-f]+|\d+)\b'

    def places(t):
        """A number that stays in one place and changes in another: each place, one at a time."""
        res, b0 = [], t.find('{', t.rfind('extern'))
        for m in re.finditer(NUM, t[b0:]):
            for v in numbers.get(int(m[0], 0) if m[0][:2].lower() == '0x' or m[0] == '0' or m[0][0] != '0' else -1, ()):
                if v != int(m[0], 0) and len(numbers[int(m[0], 0)]) > 1:
                    res.append(t[:b0 + m.start()] + hex(v) + t[b0 + m.end():])
        return res[:30]
    if not one:
        return [same, *places(same)]
    out = []
    for low in (0, 8):  # small numbers are often shifts or registers of the same value
        q = {k: v for k, v in one.items() if k >= low}
        def swap(m):
            k = int(m[0], 0)
            return m[0] if k not in q else hex(q[k]) if m[0][:2].lower() == '0x' else str(q[k])
        head, _, body = same.partition('{')
        out.append(head + '{' + re.sub(r'(?<![\w.])(?:0x[0-9A-Fa-f]+|\d+)\b', swap, body))
    return out + [same, *places(out[0])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--list', type=int, default=0)
    ap.add_argument('--prof', default='2.0/sp1p6 -thumb')
    ap.add_argument('-j', type=int, default=8)
    a = ap.parse_args()
    t0 = time.time()
    done = {p.stem: p for p in (am.ROOT / 'src').rglob('*.c*')}
    texts = {n: (p, None) for n, p in done.items()}
    for r in vs.OUT.glob('found*.json'):  # found, not integrated yet
        for n, _, _, src in json.loads(r.read_text(encoding='utf-8')):
            texts.setdefault(n, (None, src))
    fams = families()
    if a.list:
        g = sorted((v for v in fams.values() if len(v) > 1 and not any(x[0] in texts for x in v)), key=lambda v: -len(v) * v[0][1])
        print(f'{len(g)} open families, {sum(map(len, g))} functions, {sum(len(v) * v[0][1] for v in g)} bytes')
        for v in g[:a.list]:
            print(len(v), v[0][1], *[x[0] for x in v[:4]])
        return
    vs.THUMB = '-thumb' in a.prof
    cand = {f[0]: f for f in [*vs.overlay_candidates(), *vs.candidates()]}
    items = ([], [])
    for v in fams.values():
        src = [x for x in v if x[0] in texts][:3]
        for n, _, toks in v:
            if n in cand and n not in texts:
                for o, _, ot in src:
                    path, text = texts[o]
                    text = path.read_text(encoding='utf-8') if path else text
                    cpp = path.suffix == '.cpp' if path else 'extern "C"' in text
                    if (m := re.match(r'/\* compiler: .*?\*/\n', text)):
                        text = text[m.end():]
                    for s in port(text, o, n, ot, toks):
                        items[cpp].append((n, cand[n][1], cand[n][2], s))
    print(f'{len({i[0] for k in items for i in k})} open functions with a matched twin, {sum(map(len, items))} variants', flush=True)
    ver, extra = (a.prof + ' ').split(' ', 1)
    prof, found, near = (ver, extra.strip()), {}, {}
    for cpp, its in enumerate(items):
        if its:
            pr = (ver, f'{prof[1]} {cs.CPP}') if cpp else prof
            pc.BASE_FLAGS = CPP_FLAGS if cpp else _c
            for it, (bad, _) in zip(its, vs.sweep(its, [pr], a.j)[pr]):
                b = 99999 if bad is None else bad
                near[it[0]] = min(b, near.get(it[0], b))
                if b == 0:
                    found.setdefault(it[0], it)
    pc.BASE_FLAGS = _c
    mark = '' if prof == tuple(am.COMPILERS[0]) else f'{am.MARKER}{am.prof_str(prof)} */\n'
    out = vs.OUT / 'found_fam.json'
    old = [x for x in json.loads(out.read_text(encoding='utf-8')) if x[0] not in found] if out.exists() else []
    out.write_text(json.dumps(old + [(n, x[1], x[2], mark + x[3]) for n, x in found.items()]), encoding='utf-8')
    print(f'{len(found)} exact, {sum(x[1] for x in found.values())} bytes, {time.time() - t0:.0f}s; '
          f'the others: {sorted(b for b in near.values() if b)[:40]}')


if __name__ == '__main__':
    main()
