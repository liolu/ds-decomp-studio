"""constport.py HOME VER LIST.json OUT [SECONDS] : adapts sources of another region of the same game.

LIST: [[source file, module], ...] files of HOME (already written by regionport.py) whose code differs from the ROM.
Each file is compiled and compared with the ROM; the differences give the changes to try: a constant of the code
(offset, size, id) replaced in the source, a statement or a block taken out. The change that brings the code nearest is
kept, until the file is identical. Good files are written to OUT/<source file>, OUT/result.json tells the rest.
"""
import collections
import difflib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import capstone as C

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regionalign as ra  # noqa: E402

BASE = ('-O4,p -enum int -char signed -str noreuse -proc arm946e -gccext,on -fp soft -inline noauto -Cpp_exceptions off -RTTI off '
        '-interworking -w off -sym on -gccinc -nolink -msgstyle gcc -i include -i src').split()


def functions(b):
    """name, code, {offset: relocation type}, thumb of each function of an object"""
    so, = struct.unpack_from('<I', b, 32)
    n, = struct.unpack_from('<H', b, 48)
    sec = [struct.unpack_from('<10I', b, so + 40 * i) for i in range(n)]
    st = next(s for s in sec if s[1] == 2)
    sr = sec[st[6]][4]
    rel = collections.defaultdict(dict)
    for s in sec:
        if s[1] == 4:
            for o in range(s[4], s[4] + s[5], 12):
                a, i, _ = struct.unpack_from('<IIi', b, o)
                rel[s[7]][a] = i & 255
    for o in range(st[4], st[4] + st[5], 16):
        name, val, size, info, _, shn = struct.unpack_from('<IIIBBH', b, o)
        if info & 15 == 2 and size and shn < n:
            s, a, q = sec[shn], val & ~1, sr + name
            yield (b[q:b.index(b'\0', q)].decode('latin-1'), b[s[4] + a:s[4] + a + size],
                   {k - a: v for k, v in rel[shn].items() if a <= k < a + size}, val & 1)


def dis(code, refs, th, md={}):
    """instructions as text, constants of the pool included, references as REF; and the list of constants"""
    import threading
    k = threading.get_ident(), th
    if k not in md:
        md[k] = C.Cs(C.CS_ARCH_ARM, C.CS_MODE_THUMB if th else C.CS_MODE_ARM)
    out, con, pool, x, st, base = [], [], set(), 0, 2 if th else 4, {}
    while x < len(code):
        if x in pool or th and x & ~3 in pool:
            x += 4 if x % 4 == 0 else 2
            continue
        q = next(md[k].disasm(code[x:x + 4], x), None)
        if x in refs and q and q.mnemonic[0] != 'b':  # an address among the instructions
            out.append('?REF')
            x += 4
            continue
        if not q:
            out.append(f'?{code[x:x + st].hex()}' if x not in refs else '?REF')
            x += st
            continue
        s, m = q.op_str, q.mnemonic
        pc = re.search(r'\[pc(?:, #(-?0x[0-9a-f]+|-?\d+))?\]', s)
        if pc and m.startswith('ldr'):
            t = (x + 4 & ~3 if th else x + 8) + int(pc[1] or '0', 0)
            if t + 4 <= len(code):
                pool.add(t)
                v = struct.unpack_from('<I', code, t)[0]
                s = s.replace(pc[0], '=REF' if t in refs else f'={v:#x}')
                if t not in refs:
                    con.append(v)
        elif m[0] == 'b' and s.startswith('#'):
            s = 'REF' if x in refs else 'L'
        else:
            g = re.fullmatch(r'(\w+), (?:(\w+), )?#(0x[0-9a-f]+|\d+)', s)
            if g and m[:3] == 'add' and g[2] != 'sp':
                src = g[2] or g[1]
                v = int(g[3], 0) + base.pop(src, 0) if src == g[1] or src in base else int(g[3], 0)
                base[g[1]] = v
                con.append(v)
            else:
                g = re.search(r'\[(\w+)(?:, #(-?0x[0-9a-f]+|-?\d+))?\]', s)
                if g:
                    if g[1] != 'sp' and '#-' not in g[0]:
                        con.append(int(g[2] or '0', 0) + base.get(g[1], 0))
                else:
                    con += [int(v, 0) for v in re.findall(r'#(0x[0-9a-f]+|\d+)', s)]
                d = re.match(r'(\w+)', s)
                if d and m[:3] not in ('str', 'cmp', 'cmn', 'tst') and d[1] in base:
                    base.pop(d[1])
        out.append(m + ' ' + s)
        x += q.size
    return out, con


class Job:
    def __init__(self, home, ver, cc, prof):
        self.home, self.cc, self.prof = home, cc, prof
        self.mod = ra.modules(home, ver)
        self.at, self.ref = {}, {}
        for m, (cfg, base, img) in self.mod.items():
            for s in map(ra.SYM.match, (cfg / 'symbols.txt').read_text(encoding='utf8').splitlines()):
                if s and s[2] == 'function':
                    self.at[m, s[1]] = int(s[4], 16), int(re.search(r'size=0x([0-9a-f]+)', s[3])[1], 16)
            self.ref[m] = sorted(int(x[1], 16) for x in map(ra.REL.match, (cfg / 'relocs.txt').read_text(encoding='utf8').splitlines()) if x)

    def compile(self, rel, text):
        p = self.prof.get(rel, ['2.0/sp1p5'])
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / Path(rel).name
            f.write_text(text, encoding='utf8', newline='\n')
            flags = [x for x in p[1:]]
            lang = [] if '-lang' in ' '.join(flags) else ['-lang', 'c++' if rel.endswith('.cpp') else 'c']
            r = subprocess.run([str(self.cc / p[0] / 'mwccarm.exe'), *BASE, *lang, *flags, '-c', str(f), '-o', str(f) + '.o'], cwd=self.home, capture_output=True)
            if not os.path.exists(str(f) + '.o'):
                return None, (r.stdout + r.stderr).decode('utf8', 'replace')[:400]
            return list(functions(Path(str(f) + '.o').read_bytes())), ''

    def rom(self, m, name):
        import bisect
        if (m, name) not in self.at:
            return None
        a, z = self.at[m, name]
        _, base, img = self.mod[m]
        r = self.ref[m]
        return img[a - base:a - base + z], {x - a for x in r[bisect.bisect_left(r, a):bisect.bisect_left(r, a + z)]}

    def score(self, m, fs):
        """number of different instructions; constants to change"""
        n, ch, miss, show = 0, [], [], []
        for name, code, rel, th in fs:
            w = self.rom(m, name)
            if not w:
                miss.append(name)
                continue
            a, ca = dis(code, rel, th)
            b, cb = dis(*w, th)
            d = [x for x in difflib.unified_diff(a, b, lineterm='', n=0) if x[:2] not in ('--', '++', '@@')]
            if not d and len(code) != len(w[0]):
                d = ['-size']
            n += len(d)
            show += d
            if d:
                num = lambda x: re.sub(r'#?(0x[0-9a-f]+|\b\d+)', '#', x[1:])
                old, new = [x for x in d if x[0] == '-'], [x for x in d if x[0] == '+']
                for x in old:  # same instruction, other number
                    y = next((y for y in new if num(x) == num(y)), None)
                    if y:
                        new.remove(y)
                        ch += [(int(u, 0), int(v, 0)) for u, v in zip(*(re.findall(r'(?:#|=|, )(0x[0-9a-f]+|\d+)', q) for q in (x, y))) if u != v]
                lost, more = collections.Counter(ca) - collections.Counter(cb), collections.Counter(cb) - collections.Counter(ca)
                if len(lost) * len(more) <= 16:
                    ch += [(x, y) for x in lost for y in more]
                for tag, i, j, k, l in difflib.SequenceMatcher(None, ca, cb, False).get_opcodes():
                    if tag == 'replace':
                        if j - i == l - k:
                            ch += [(x, y) for x, y in zip(ca[i:j], cb[k:l]) if x != y]
                        elif (j - i) * (l - k) <= 12:
                            ch += [(x, y) for x in ca[i:j] for y in cb[k:l]]
        return n, list(dict.fromkeys(ch)), miss, show

    def tries(self, text, ch):
        """sources one change away"""
        tok = [(g.start(), g.end(), int(g[0].rstrip('uUlL'), 0)) for g in re.finditer(r'(?<![\w."])(?:0[xX][0-9a-fA-F]+|\d+)[uU]?[lL]?(?![\w."])', text)
               if not re.fullmatch(r'0\d+', g[0])]
        fmt = lambda v, old: f'{v:#x}'.replace('0x', '0x') if old[:2].lower() == '0x' or v > 64 else str(v)
        out, by = {}, collections.defaultdict(list)
        for o, n in ch:
            for a, z, v in tok:
                for nv in {n if v == o else None, *(n // k for k in (2, 4, 8) if v * k == o and n % k == 0 and v), v + n - o if 0 < abs(n - o) < 0x20 and abs(v - o) == 1 and v else None}:
                    if nv is not None and nv != v and nv >= 0:
                        by[o, n].append((a, z, nv))
        def put(e):
            t = text
            for a, z, v in sorted(e, reverse=True):
                t = t[:a] + fmt(v, text[a:z]) + t[z:]
            return t
        exact = {}
        for (o, n), e in by.items():
            for a, z, v in e:
                if int(text[a:z].rstrip('uUlL'), 0) == o:
                    exact.setdefault((a, z), v)
        if exact:
            out[put([(a, z, v) for (a, z), v in exact.items()])] = 'all constants'
        for (o, n), e in by.items():
            x = {(a, z): v for a, z, v in e}
            out.setdefault(put([(a, z, v) for (a, z), v in x.items()]), f'{o:#x} -> {n:#x}')
            if len(x) > 1:
                for (a, z), v in x.items():
                    out.setdefault(put([(a, z, v)]), f'{o:#x} -> {n:#x} once')
        return out

    def layout(self, text, ch, show):
        """structures of the file: a bit moved from a field to another, a filler longer or shorter"""
        out = {}
        for st in re.finditer(r'struct\b[^{};]*\{(.*?)\n\}', text, re.S):
            if any(re.search(r'\b(lsl|lsr|asr|bic|orr|tst|and|lsls|lsrs|bics|ands)', x) for x in show):
                f = [(st.start(1) + g.start(1), st.start(1) + g.end(1), int(g[1])) for g in re.finditer(r':\s*(\d+)\s*;', st[1])]
                for i, (a, z, v) in enumerate(f):
                    for k, (b, y, w) in enumerate(f):
                        if i != k and abs(i - k) < 8 and v > 1:
                            t = text
                            for p, q, n in sorted([(a, z, v - 1), (b, y, w + 1)], reverse=True):
                                t = t[:p] + str(n) + t[q:]
                            out[t] = f'bit moved {i} -> {k}'
            for g in re.finditer(r'\[(0x[0-9a-fA-F]+|\d+)(?: - (0x[0-9a-fA-F]+|\d+))?\];', st[1]):
                n = int(g[1], 0) - int(g[2] or '0', 0)
                for d in {y - x for x, y in ch if abs(y - x) < 0x100}:
                    if n + d > 0:
                        out[text[:st.start(1) + g.start()] + f'[{n + d:#x}];' + text[st.start(1) + g.end():]] = f'filler {n:#x} -> {n + d:#x}'
        return out

    def swaps(self, text):
        out, ln = {}, text.split('\n')
        for i in range(len(ln) - 1):
            a, b = ln[i], ln[i + 1]
            if a.endswith(';') and b.endswith(';') and a[:1] == b[:1] == ' ' and a != b and 'return' not in a + b:
                out['\n'.join(ln[:i] + [b, a] + ln[i + 2:])] = 'swap ' + a.strip()
        for g in re.finditer(r'else if \(.*\) \{\n', text):
            out[text[:g.start()] + 'else {\n' + text[g.end():]] = 'else without condition'
        return out

    def cuts(self, text):
        out, body = {}, text.find('{')
        for g in re.finditer(r'(?m)^[ \t]+[^\n{}]*;[ \t]*(?:/\*.*?\*/)?\n', text[body:] if body >= 0 else ''):
            a = body + g.start()
            out[text[:a] + text[body + g.end():]] = 'cut ' + g[0].strip()
        for g in re.finditer(r'(?m)^([ \t]+)(?:if|while|for|do|else)\b[^\n]*\{\n.*?\n\1\}[^\n{]*\n', text, re.S):
            out[text[:g.start()] + text[g.end():]] = 'cut block ' + g[0].split('\n')[0].strip()
        for g in re.finditer(r'(?m)^([ \t]+)(if|while|for) [^\n]*\{\n(.*?\n)\1\}\n', text, re.S):
            out[text[:g.start()] + g[3] + text[g.end():]] = 'unwrap ' + g[0].split('\n')[0].strip()
        for g in re.finditer(r' (?:&&|\|\|) \([^()]*(?:\([^()]*\)[^()]*)*\)|\([^()]*(?:\([^()]*\)[^()]*)*\) (?:&&|\|\|) ', text):
            out[text[:g.start()] + text[g.end():]] = 'cut condition ' + g[0].strip()
        return out

    def work(self, rel, m, limit):
        start, seen, log = time.time(), set(), []
        text = (self.home / rel).read_text(encoding='utf8')
        fs, err = self.compile(rel, text)
        if fs is None:
            return dict(file=rel, module=m, score=-1, error=err, log=[])
        n, ch, miss, show = self.score(m, fs)
        first = n
        while n and time.time() - start < limit:
            best = None
            cut = self.cuts(text)
            if any('bl REF' in x for x in show):  # calls first
                cut = dict(sorted(cut.items(), key=lambda x: '(' not in x[1]))
            groups = (self.tries(text, ch), {**self.layout(text, ch, show), **self.swaps(text)}, cut)
            for group in groups if n > 1 or ch else (cut, *groups[:2]):
                for t, why in group.items():
                    if t in seen or time.time() - start > limit:
                        continue
                    seen.add(t)
                    fs, _ = self.compile(rel, t)
                    if fs is None:
                        continue
                    r = self.score(m, fs)
                    if r[2] == miss and r[0] < (best[0][0] if best else n):
                        best = r, t, why
                        if not r[0]:
                            break
                if best:
                    break
            if not best:
                break
            (n, ch, _, show), text, why = best
            log.append(why)
        return dict(file=rel, module=m, score=n, first=first, log=log, missing=miss, show=show[:40], text=text)


def main():
    home, ver, lst, out = Path(sys.argv[1]), sys.argv[2], json.load(open(sys.argv[3])), Path(sys.argv[4])
    limit = float(sys.argv[5]) if len(sys.argv) > 5 else 20
    prof = {}
    for ln in (home / 'config' / ver / 'compilers.txt').read_text(encoding='utf8').splitlines():
        if ln.strip() and ln[0] != '#':
            x = ln.split('#')[0].split()
            prof[x[0]] = x[1:]
    j = Job(home, ver, Path(os.environ['MWCCARM']), prof)
    res = []
    with ThreadPoolExecutor(int(os.environ.get('JOBS', '10'))) as ex:
        for r in ex.map(lambda x: j.work(x[0], x[1], limit), lst):
            t = r.pop('text', None)
            res.append(r)
            if t and (not r['score'] or r['log']):
                f = out / ('src' if not r['score'] else 'near') / r['file'].split('/', 1)[1]
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(t, encoding='utf8', newline='\n')
    (out / 'result.json').write_text(json.dumps(res, indent=1))
    good = [r for r in res if not r['score'] and not r['missing']]
    print('files', len(res), 'identical', len(good), 'error', sum(r['score'] < 0 for r in res))
    for r in sorted(res, key=lambda r: r['score']):
        if r['score'] or r['missing']:
            print(r['module'], r['file'].split('/')[-1], r.get('first'), '->', r['score'], r['log'][:3], r.get('missing') or '', r.get('error', '')[:120])


if __name__ == '__main__':
    main()
