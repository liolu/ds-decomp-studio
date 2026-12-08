"""sibling.py NAME [NAME...] [--top N] : matched functions that look like NAME (not twins: clone_match does those).

Ranks every matched function of a similar size (0.6x-1.6x) by the similarity of its instruction mnemonics to NAME's
(difflib ratio), with a small bonus for a similar name (mtx_RotateX / mtx_RotateY), and prints the best ones with
their source file and compiler profile: read them FIRST, their shape and profile are often the answer.
  sibling.py build        (re)build build/hunt/sibcache.json (mnemonics of every function, ~2 min on HoM)

Why (HoM r56, 2026-12-07): three near misses matched once an agent copied the shape and profile of a matched
sibling (mtx_RotateY <- mtx_RotateX, func_ov123_02088aa8 <- func_ov123_02088a1c, Put_MissionGameOver's
PutSyouriHaibokuBoard tried); agents found them by luck. Technique id: sibmatch."""
import difflib, json, os, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CACHE = Path('build/hunt/sibcache.json')


SHIFT = {'asr', 'lsl', 'lsr', 'ror', 'asrs', 'lsls', 'lsrs', 'rors'}


def _ops(asm):
    """mnemonics of a dsd listing (unmatched functions) or an objdump -d one (matched): same normalisation for both"""
    out = []
    for l in asm.splitlines():
        if '\t' in l and re.match(r'\s*[0-9a-f]+:\t', l):  # objdump: `  10:<TAB>e92d4008 <TAB>push<TAB>{r3, lr}`
            parts = l.split('\t')
            t = parts[2].split() if len(parts) > 2 else []
        else:
            t = l.strip().split()
        if not t or t[0].endswith(':') or t[0].startswith(('.', ';', '/', '@')) or t[0] in ('arm_func_end', 'thumb_func_end'):
            continue
        op = t[0]
        if op in SHIFT: op = 'mov'  # objdump `asr r1, r1, #4` = dsd `mov r1, r1, asr #4`
        if op.startswith(('bl', 'blx')) and op in ('bl', 'blx'): op = 'bl'
        out.append(op)
    return out


def _objdump_ops(obj, name):
    import subprocess
    r = subprocess.run(['arm-none-eabi-objdump', '-d', str(obj)], capture_output=True, text=True)
    m = re.search(rf'^[0-9a-f]+ <{re.escape(name)}>:\n(.*?)(?:\n\n|\Z)', r.stdout, re.S | re.M)
    return _ops(m.group(1)) if m else None


def matched():
    r = json.load(open('build/eu/report.json', encoding='utf-8'))
    done, todo = set(), set()
    def walk(o):
        if isinstance(o, dict):
            if 'name' in o and 'fuzzy_match_percent' in o:
                (done if o['fuzzy_match_percent'] >= 100 else todo).add(o['name'])
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(r)
    return done, todo


def build():
    import workbench as wb
    done, _ = matched()
    idx = wb.overlay_index()  # every function -> overlay (None = main); function_asm only sees the selected module
    old = json.loads(CACHE.read_text(encoding='utf-8')) if CACHE.exists() else {}
    out = {n: v for n, v in old.items() if v}
    todo = sorted((n for n in idx if n not in out), key=lambda n: (str(idx.get(n)), n))
    cur = object()
    for n in todo:
        if idx.get(n) != cur:
            wb.select_module(n); cur = idx.get(n)
        try:
            a = wb.am.function_asm(n) or ''
        except Exception:
            a = ''
        if a:
            out[n] = _ops(a)
        if len(out) % 500 == 0:  # resumable: a run cut short keeps what it did
            CACHE.write_text(json.dumps(out), encoding='utf-8')
    # matched functions have no dsd listing any more: their compiled object
    src, _ = sources()
    for n in sorted(done):
        if n in out or n not in src:
            continue
        o = Path('build/eu') / (src[n].rsplit('.', 1)[0] + '.o')
        if o.exists():
            ops = _objdump_ops(o, n)
            if ops: out[n] = ops
        if len(out) % 500 == 0:
            CACHE.write_text(json.dumps(out), encoding='utf-8')
    CACHE.write_text(json.dumps(out), encoding='utf-8')
    print(len(out), 'functions ->', CACHE, flush=True)
    return out


def sources():
    idx = {}
    for root, _, fs in os.walk('src'):
        for f in fs:
            if f.endswith(('.c', '.cpp')):
                idx.setdefault(f.rsplit('.', 1)[0], os.path.join(root, f).replace('\\', '/'))
    prof = {}
    for cf in Path('config').glob('*/compilers.txt'):
        for l in cf.read_text(encoding='utf-8', errors='replace').splitlines():
            p, _, rest = l.partition(' ')
            if rest: prof[p] = rest.strip()
    return idx, prof


def query(names, top=5):
    cache = json.loads(CACHE.read_text(encoding='utf-8')) if CACHE.exists() else build()
    done, _ = matched()
    idx, prof = sources()
    for n in names:
        me = cache.get(n)
        if me is None:
            import workbench as wb
            wb.select_module(n)
            me = _ops(wb.am.function_asm(n) or '')
        if not me:
            print(n, ': no asm'); continue
        sm = difflib.SequenceMatcher(autojunk=False)
        sm.set_seq2(me)
        rows = []
        for m in done:
            o = cache.get(m)
            if not o or m == n or not (0.6 <= len(o) / len(me) <= 1.6):
                continue
            sm.set_seq1(o)
            if sm.real_quick_ratio() < 0.5 or sm.quick_ratio() < 0.5:
                continue
            r = sm.ratio()
            r += 0.15 * difflib.SequenceMatcher(None, n, m).ratio() if not m.startswith('func_') else 0
            rows.append((r, m))
        rows.sort(reverse=True)
        print(f'{n} ({len(me)} instructions)')
        for r, m in rows[:top]:
            f = idx.get(m, '?')
            print(f'  {r:.2f} {m:40s} {len(cache[m]):4d} ins  {f}  [{prof.get(f, "default profile")}]')
        if not rows:
            print('  (no matched function within 0.6x-1.6x and 50 % alike)')


IMM = re.compile(r'#(-?0x[0-9a-fA-F]+|-?\d+)')
CCACHE = Path('build/hunt/constcache.json')  # {source file: [mtime, its integer literals]}
COMMON = {0xff, 0xffff, 0x100, 0x1000, 0x10000, 0x7fff, 0x8000, 0x80000000}


def _imms(asm):
    """uncommon immediates of a dsd listing: offsets/strides/sizes >= 0x40 (small ones are everywhere)"""
    out = set()
    for l in asm.splitlines():
        for m in IMM.findall(l.split(';')[0]):
            v = abs(int(m, 0))
            if v >= 0x40 and v not in COMMON and not (v & (v - 1) == 0 and v >= 0x1000):
                out.add(v)
    return out


def consts(names, top=5):
    """Hidden siblings (HoM r58 list 11, PutSelUnitKazuIcon <- checkMakeUnitKazuByRace, found by grepping 0x2c0):
    matched source files that spell the most of NAME's uncommon immediates, rare constants weighing more."""
    import math
    import workbench as wb
    done, _ = matched()
    idx, prof = sources()
    lit = re.compile(r'\b(0x[0-9a-fA-F]+|\d+)\b')
    files = {}
    try:
        cache = json.loads(CCACHE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        cache = {}
    for m in done:
        f = idx.get(m)
        if f and f not in files:
            try:
                mt = os.path.getmtime(f)
                if f in cache and cache[f][0] == mt:
                    files[f] = set(cache[f][1])
                    continue
                files[f] = {int(x, 0) for x in lit.findall(Path(f).read_text(encoding='utf-8', errors='replace'))}
                cache[f] = [mt, sorted(files[f])]
            except (OSError, ValueError):
                pass
    CCACHE.write_text(json.dumps(cache), encoding='utf-8')
    df = {}
    for vs in files.values():
        for v in vs:
            df[v] = df.get(v, 0) + 1
    for n in names:
        wb.select_module(n)
        want = _imms(wb.am.function_asm(n) or '')
        print(f'{n}: constants {", ".join(hex(v) for v in sorted(want)) or "-"}')
        rows = []
        for f, vs in files.items():
            hit = want & vs
            if len(hit) >= 2 or (hit and df.get(next(iter(hit)), 99) <= 3):
                rows.append((sum(math.log(len(files) / df[v]) for v in hit), f, hit))
        rows.sort(reverse=True)
        for s, f, hit in rows[:top]:
            print(f'  {s:5.1f} {f}  [{prof.get(f, "default profile")}]  {", ".join(hex(v) for v in sorted(hit))}')
        if not rows:
            print('  (no matched file spells two of these constants)')


if __name__ == '__main__':
    if '--consts' in sys.argv:
        a = [x for x in sys.argv[1:] if x != '--consts']
        top = int(a[a.index('--top') + 1]) if '--top' in a else 5
        consts([x for i, x in enumerate(a) if x != '--top' and (i == 0 or a[i - 1] != '--top')], top)
        sys.exit(0)
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(1)
    if a[0] == 'build':
        build()
    else:
        top = int(a[a.index('--top') + 1]) if '--top' in a else 5
        query([x for i, x in enumerate(a) if x != '--top' and (i == 0 or a[i - 1] != '--top')], top)
