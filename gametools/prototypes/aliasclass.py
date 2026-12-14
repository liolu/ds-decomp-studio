"""aliasclass.py NAME FILE.c [OUT.c] [--profile P] [-j N] [--all] [--rounds R] [--no-trace] [--max N]

Flip the alias class of single memory accesses and judge: for near misses whose diffs are load/store ORDER around
globals or struct fields.

mwcc 2.0's alias pass gives every load/store an alias class: precise (k0 local / k1 object+offset+size) or vague (k2,
may alias anything). The list scheduler keeps a vague access pinned behind every other memory access, so a store
the target issues late (or a load it issues early) stays in program order. Whether an access is vague depends on
HOW the C reaches it: a field of a struct whose sizeof < 2*(offset+size), a cast `*(T *)((u8 *)p + off)`, an
`(u32)` int-cast address, a pointer deref, an array element... The same address written another way changes the
class of that one access only. This tool:

 1. traces the scheduler on FILE (Frida, schedtrace.JS; 2.0/sp1p5 only, skipped with --no-trace) and lists, per
    scheduling block, each memory access with its class (k0/k1 precise, k2 vague, object offset/size) and the
    memory accesses it is ordered behind (DAG edges that are not data dependencies);
 2. aligns the target and candidate listings (fulldiff's difflib, WB_FULL judge) and collects the [rN, #off]
    offsets of the loads/stores inside differing runs; trace accesses at those offsets are marked `*`;
 3. finds every access SITE in the source: `GLOBAL.f.g[3]` paths (each prefix: the struct member itself, the
    sub-struct...), `GLOBAL[3]` on arrays, `M2C_FIELD(base, T *, off)`, `*(T *)((u32)X + off)` / `((u8 *)X + off)`
    casts, `p->f` with p a pointer of a typedef'd type; offsets and sizes come from one probe compile (offsetof /
    sizeof table read back from the object);
 4. rewrites each site (those at a differing offset first; --all: every site with every form) in each form:
      vague   ((struct { u8 _p[O]; T f; } *)(B))->f                 sizeof < 2*(O+S): k2
      precise ((struct { u8 _p[O]; T f; u8 _q[O+S]; } *)(B))->f    sizeof = 2*(O+S): k1
      bytecast (*(T *)((u8 *)(B) + O))     intcast (*(T *)((u32)(B) + O))     array ((T *)(B))[O/S]
      volatile (*(volatile T *)((u8 *)(B) + O))
    and per global: its struct type padded alone (aliaspad logic: sizeof doubled), every site of it vague / precise,
    `extern volatile`, a pointer local (`__typeof__(X) *p = &X;` + `(*p)`), and for a site at offset O>0 the real
    data symbol at X+O when symbols.txt has one (a separate extern object at the same address);
 5. judges every variant with the file's profile (in-process workbench.judge, -j threads), then runs a beam
    search (--rounds 3, --beam 3: the 3 best distinct outcomes of a round, worse ones included, get every focus
    single added on top) and writes the best to OUT (default FILE.aliasclass.c next to
    the log). Ranking: status, diffs, then workbench's regnorm/lcs (shape before registers).
Run from the game dir. Origin: Heroes of Mana r60 tool1 (2026-12-14).
"""
import argparse
import difflib
import json
import re
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
GT = next((p for p in (HERE.parent, HERE.parent.parent, Path('../../../../studio/gametools').resolve())
           if (p / 'workbench.py').exists()), None)
if GT is None:
    raise SystemExit('workbench.py not found (run from the game dir)')
sys.path.insert(0, str(GT))
sys.path.insert(0, str(GT / 'prototypes'))
sys.path.insert(0, str(GT / 'prototypes' / 'mwcc_ra'))

NUM = r'(?:0x[0-9a-fA-F]+|\d+)'
ID = r'[A-Za-z_]\w*'


def num(s):
    return int(s, 0)


# --------------------------------------------------------------------------------------------- judging
WB = None
LOCK = threading.Lock()


def load_wb(name):
    global WB
    import workbench
    import missdb
    rec = missdb.record

    def locked(*a, **k):
        with LOCK:
            return rec(*a, **k)
    workbench.missdb.record = locked
    workbench.select_module(name)
    WB = workbench


def judge(name, src, prof, full=False):
    import os
    if full:
        os.environ['WB_FULL'] = '1'
    try:
        r = WB.judge(name, src, prof) or {}
    except Exception as e:  # noqa: BLE001
        r = {'status': 'compile', 'errors': str(e)}
    finally:
        if full:
            os.environ.pop('WB_FULL', None)
    return r


def rank(r):
    st = {'match': 0, 'near': 1, 'size': 2}.get(r.get('status'), 9)
    if st == 0 and r.get('rules', {}).get('status') not in (None, 'ok', 'pass') and r.get('rules', {}).get('fire'):
        st = 0
    return (st, r.get('diffs', 10 ** 6) if st else 0, r.get('regnorm', 0), r.get('lcs', 0))


# --------------------------------------------------------------------------------------------- diff offsets
MEM = re.compile(r'\b(ldr|str)\w*\s+\w+,\s*\[(\w+)(?:,\s*#(-?\d+))?\]')


def diff_offsets(r):
    """Offsets of loads/stores (not pc-relative) in the differing runs of the aligned full listings."""
    if 'full' not in r:
        return set(), []
    T = [re.sub(r'@.*', '', x).strip() for x in r['full']['t']]
    C = [re.sub(r'@.*', '', x).strip() for x in r['full']['c']]

    def norm(s):
        s = re.sub(r'0x[0-9a-f]+', 'X', s)
        return re.sub(r'#-?\d+', '#N', s) if 'pc' in s else s
    sm = difflib.SequenceMatcher(None, [norm(x) for x in T], [norm(x) for x in C], autojunk=False)
    offs, runs = set(), []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == 'equal':
            continue
        runs.append((i1, T[i1:i2], C[j1:j2]))
        for x in T[i1:i2] + C[j1:j2]:
            m = MEM.search(x)
            if m and m.group(2) != 'pc':
                offs.add(int(m.group(3) or 0))
    return offs, runs


# --------------------------------------------------------------------------------------------- schedtrace
def trace(src_path, func, offs, wait=120):
    """Per block: memory accesses with class and the accesses they are ordered behind."""
    try:
        import frida
        import radump
        import schedtrace
    except Exception as e:  # noqa: BLE001
        return [f'(trace unavailable: {e})']
    tmp = Path(tempfile.mkdtemp(prefix='ac_', dir=str(HERE)))
    f = tmp / Path(src_path).name
    shutil.copy(src_path, f)
    out = []
    try:
        dev = frida.get_local_device()
        args = [str(radump.MWCC)] + radump.flags_for(str(f)) + ['-i', str(radump.INCLUDE), '-c', f.name, '-o', 'radump_tmp.o']
        pid = dev.spawn(args, cwd=str(tmp))
        s = dev.attach(pid)
        ev = []
        sc = s.create_script(schedtrace.JS)
        sc.on('message', lambda m, d: ev.append(m['payload']) if m['type'] == 'send' else None)
        sc.load()
        done = []
        s.on('detached', lambda *x: done.append(1))
        dev.resume(pid)
        t0 = time.time()
        while not done and time.time() - t0 < wait:
            time.sleep(0.05)
    except Exception as e:  # noqa: BLE001
        return [f'(trace failed: {e})']
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    passes = {}
    for e in ev:
        if e['fn'] == func:
            passes.setdefault(e['pass'], []).append(e)
    AL = re.compile(r'\[alias k(\d) obj (\S+) off (-?\d+) sz (-?\d+)')
    for p in sorted(passes):
        evs = passes[p]
        nodes = evs[0]['cand']
        idx = {c['id']: k for k, c in enumerate(nodes)}
        order = [e['pick'] for e in evs if e['pick']]
        pos = {nid: k for k, nid in enumerate(order)}
        info = {}
        for c in nodes:
            m = AL.search(c['pc'])
            toks = c['pc'].split('[alias')[0].split()
            defs = {t[:-1] for t in toks if t.endswith('=')}
            uses = {t for t in toks[1:] if t.startswith('v') and not t.endswith('=')}
            info[c['id']] = (m, defs, uses, c)
        preds = {c['id']: [] for c in nodes}
        for c in nodes:
            for sid, lat in c['su']:
                if sid in preds:
                    data = bool(info[c['id']][1] & info[sid][2])
                    preds[sid].append((c['id'], lat, data))
        lines = []
        for c in nodes:
            m = info[c['id']][0]
            if not m:
                continue
            behind = [q for q, lat, data in preds[c['id']] if not data and info[q][0]]
            k, obj, off, sz = m.group(1), m.group(2), int(m.group(3)), int(m.group(4))
            star = '*' if off in offs and k != '2' else ' '
            op = c['pc'].split()[0]
            bh = ', '.join(f"n{idx[q]}(k{info[q][0].group(1)} off {info[q][0].group(3)})" for q in behind)
            lines.append(f"  {star}n{idx[c['id']]:<3d} {op:5s} k{k} {'VAGUE' if k == '2' else 'prec '} obj {obj[-6:]:>6s} "
                         f"off {off:<5d} sz {sz:<3d} sched#{pos.get(c['id'], -1):<3d}" + (f" behind {bh}" if bh else ''))
        if any('behind' in x for x in lines):
            out.append(f'block {p}:')
            out += lines
    return out


# --------------------------------------------------------------------------------------------- sites
class Site:
    def __init__(self, s, e, kind, base, B, F, O=None, S=None, glob=None, probe=None):
        self.s, self.e, self.kind, self.base, self.B, self.F, self.O, self.S = s, e, kind, base, B, F, O, S
        self.glob, self.probe = glob, probe

    def text(self, src):
        return src[self.s:self.e]

    def __repr__(self):
        return f'{self.kind}@{self.O}'


def externs(src):
    """{name: (decl match, type text, is_array)} of data externs."""
    out = {}
    for m in re.finditer(r'^[ \t]*extern\s+([^;()]*?)\b(' + ID + r')\s*(\[[^\]]*\])?\s*;', src, re.M):
        ty = m.group(1).strip()
        if '{' in ty and '}' not in ty:
            continue
        out[m.group(2)] = (m, ty, bool(m.group(3)))
    # extern struct { ... } NAME;  (anonymous, may span lines)
    for m in re.finditer(r'^[ \t]*extern\s+((?:volatile\s+)?struct\s*\{[^{}]*\})\s*(' + ID + r')\s*;', src, re.M):
        out[m.group(2)] = (m, m.group(1), False)
    return out


def body_span(src, func):
    m = re.search(r'\b' + re.escape(func) + r'\s*\([^;{)]*\)\s*\{', src)
    return (m.end(), len(src)) if m else (0, len(src))


def arrayglob(ex, name):
    return name in ex and ex[name][2]


def find_sites(src, func):
    ex = externs(src)
    b0, b1 = body_span(src, func)
    decl_spans = [(m.start(), m.end()) for m, _, _ in ex.values()]
    body = src
    sites = []

    def indecl(i):
        return any(a <= i < b for a, b in decl_spans)
    # 1. GLOBAL.path / GLOBAL[n].path  (each prefix)
    comp = re.compile(r'\s*(?:\.\s*' + ID + r'|\[\s*' + NUM + r'\s*\])')
    for name, (m, ty, arr) in ex.items():
        if '*' in ty and not arr:
            continue
        for occ in re.finditer(r'(?<![\w.>&])' + re.escape(name) + r'\b', body):
            if indecl(occ.start()) or occ.start() < b0 - 2000 and occ.start() < b0 and False:
                continue
            i = occ.end()
            prefixes = []
            while True:
                c = comp.match(body, i)
                if not c:
                    break
                i = c.end()
                prefixes.append(i)
            # skip `&X.f` address-of (not an access) only for the outermost; keep the sites anyway (judge decides)
            for k, end in enumerate(prefixes):
                path = body[occ.end():end].replace(' ', '')
                expr = name + path
                if path.startswith('['):
                    probe_off = f'(unsigned)&((__typeof__({name}[0]) *)0){path}'
                else:
                    probe_off = f'(unsigned)&((__typeof__({name}) *)0)->{path[1:]}'
                sites.append(Site(occ.start(), end, 'path', name, f'&{name}', f'__typeof__({expr})', glob=name,
                                  probe=(probe_off, f'sizeof({expr})')))
                sites[-1].path = path
    # 2. M2C_FIELD(base, T *, off)
    for m in re.finditer(r'M2C_FIELD\(\s*([^,()]+(?:\([^()]*\))?[^,()]*)\s*,\s*([^,]+?)\s*\*\s*,\s*(' + NUM + r')\s*\)', body):
        if m.start() < b0:
            continue
        T = m.group(2).strip()
        sites.append(Site(m.start(), m.end(), 'm2c', m.group(1).strip(), f'({m.group(1).strip()})', T, O=num(m.group(3)),
                          S=SIZES.get(T.replace(' ', ''), 4 if T.endswith('*') else None)))
    # 3. *(T *)((u32)X + off), *(T *)((u8 *)X + off)
    for m in re.finditer(r'\*\s*\(\s*([\w ]+?(?:\s*\*)*)\s*\*\s*\)\s*\(\s*\(\s*(?:u32|s32|u8\s*\*|s8\s*\*|char\s*\*)\s*\)\s*'
                         r'(&?\s*' + ID + r')\s*\+\s*(' + NUM + r')\s*\)', body):
        if m.start() < b0:
            continue
        T = m.group(1).strip()
        base = m.group(2).replace(' ', '')
        sites.append(Site(m.start(), m.end(), 'cast', base.lstrip('&'), base, T, O=num(m.group(3)),
                          S=SIZES.get(T.replace(' ', ''), 4 if T.endswith('*') else None),
                          glob=base.lstrip('&') if base.lstrip('&') in ex else None))
    # 4. p->path with p declared `TYPE *p` (local, param or extern pointer)
    for occ in re.finditer(r'(?<![\w.>])(' + ID + r')\s*->\s*(' + ID + r')', body):
        if occ.start() < b0:
            continue
        p = occ.group(1)
        d = re.search(r'\b(' + ID + r')\s*\*\s*' + re.escape(p) + r'\s*[;=,)\[]', src)
        if not d or d.group(1) in ('void', 'return'):
            continue
        T = d.group(1)
        i = occ.end()
        path = '->' + occ.group(2)
        ends = [i]
        while True:
            c = comp.match(body, i)
            if not c:
                break
            i = c.end()
            ends.append(i)
        for end in ends:
            path = '.' + body[occ.start():end].split('->', 1)[1].replace(' ', '')
            sites.append(Site(occ.start(), end, 'arrow', p, f'({p})', f'__typeof__((({T} *)0){path.replace(".", "->", 1)})',
                              probe=(f'(unsigned)&(({T} *)0)->{path[1:]}', f'sizeof((({T} *)0)->{path[1:]})')))
    # 5. p[3] with p a local/param pointer `T *p`, and ((T *)p)[3]
    for occ in re.finditer(r'(?<![\w.>\]])(' + ID + r')\s*\[\s*(' + NUM + r')\s*\]', body):
        if occ.start() < b0 or occ.group(1) in ex:
            continue
        d = re.search(r'\b(' + ID + r')\s*\*\s*' + re.escape(occ.group(1)) + r'\s*[;=,)]', src)
        if d and d.group(1) in SIZES:
            T = d.group(1)
            sites.append(Site(occ.start(), occ.end(), 'index', occ.group(1), f'({occ.group(1)})', T,
                              O=num(occ.group(2)) * SIZES[T], S=SIZES[T]))
    for occ in re.finditer(r'\(\s*\(\s*(' + ID + r')\s*\*\s*\)\s*&?\s*(' + ID + r')\s*\)\s*\[\s*(' + NUM + r')\s*\]', body):
        if occ.start() < b0 or occ.group(1) not in SIZES:
            continue
        T, base = occ.group(1), occ.group(0)[occ.group(0).index(')') + 1:occ.group(0).rindex(')')].strip()
        sites.append(Site(occ.start(), occ.end(), 'castidx', occ.group(2), f'({base})', T,
                          O=num(occ.group(3)) * SIZES[T], S=SIZES[T], glob=occ.group(2) if occ.group(2) in ex else None))
    # drop sites outside the function body for kinds 1 (path): only accesses in FUNC or in helpers above it count
    return [s for s in sites if not indecl(s.s)], ex


SIZES = {'u8': 1, 's8': 1, 'char': 1, 'u16': 2, 's16': 2, 'u32': 4, 's32': 4, 'M2C_UNK': 4, 'int': 4, 'void*': 4,
         'unsignedint': 4, 'f32': 4, 'u64': 8, 's64': 8}


def probe(src, prof, sites, extra_types):
    """Fills O and S of the sites that need a probe; returns {type: sizeof}."""
    import aliaspad
    exprs = []
    for s in sites:
        if s.probe:
            exprs += list(s.probe)
    exprs += [f'sizeof({t})' for t in extra_types]
    uniq = list(dict.fromkeys(exprs))
    vals = {}

    def run(lst):
        text = src + '\nconst unsigned int __ac_probe[] = {' + ', '.join(lst) + '};\n'
        obj, msg, objp, tmp = WB.compile_one(text, prof)
        try:
            if obj is None:
                return None
            data = aliaspad.symbol_bytes(objp, '__ac_probe', 4 * len(lst))
            return [int.from_bytes(data[4 * i:4 * i + 4], 'little') for i in range(len(lst))]
        finally:
            tmp.cleanup()
    if uniq:
        r = run(uniq)
        if r is not None:
            vals = dict(zip(uniq, r))
        else:  # one bad expression (a bitfield) kills the probe: one compile each
            with ThreadPoolExecutor(4) as ex:
                for e, v in zip(uniq, ex.map(lambda e: run([e]), uniq)):
                    if v is not None:
                        vals[e] = v[0]
    for s in sites:
        if s.probe:
            s.O, s.S = vals.get(s.probe[0]), vals.get(s.probe[1])
    return {t: vals.get(f'sizeof({t})') for t in extra_types}


# --------------------------------------------------------------------------------------------- variants
def forms(s):
    O, F, B = s.O, s.F, s.B
    pad = {}
    if s.kind == 'path':  # the whole object wrapped in a padded struct: works on bitfields too (no address taken)
        path = s.path
        pad = {'padsite': f'(((struct {{ __typeof__({s.glob}) t; u8 _acq[sizeof({s.glob})]; }} *)&{s.glob})->t{path})'}
    if O is None:
        return pad
    p = f'u8 _p[{O:#x}]; ' if O else ''
    S = s.S
    out = {
        'vague': f'(((struct {{ {p}{F} f; }} *)({B}))->f)',
        'bytecast': f'(*({F} *)((u8 *)({B}) + {O:#x}))',
        'intcast': f'(*({F} *)((u32)({B}) + {O:#x}))',
        'volatile': f'(*(volatile {F} *)((u8 *)({B}) + {O:#x}))',
    }
    if S:
        out['precise'] = f'(((struct {{ {p}{F} f; u8 _q[{O + S:#x}]; }} *)({B}))->f)'
        if O % S == 0:
            out['array'] = f'((({F} *)({B}))[{O // S}])'
    out.update(pad)
    return out


def apply(src, edits):
    """edits: list of (start, end, text), non-overlapping."""
    for s, e, t in sorted(edits, key=lambda x: -x[0]):
        src = src[:s] + t + src[e:]
    return src


def overlap(a, b):
    return any(x[0] < y[1] and y[0] < x[1] for x in a for y in b)


def global_variants(src, func, sites, ex, sizes, focus_globs):
    out = []
    b0, _ = body_span(src, func)
    import aliaspad
    for name, (m, ty, arr) in ex.items():
        gs = [s for s in sites if s.glob == name and s.kind in ('path', 'cast')]
        if not gs:
            continue
        tag = name if name in focus_globs else name + '(nf)'
        # padding of its struct type alone
        t = ty.replace('volatile', '').replace('const', '').strip()
        if not arr and sizes.get(t):
            mm = list(re.finditer(r'\}\s*' + re.escape(t) + r'\s*;', src))
            if mm:
                k = mm[-1].start()
                out.append((f'pad {t} (+{sizes[t]:#x}) [{tag}]', [(k, k, f'    u8 _acpad[{sizes[t]:#x}];\n')]))
        if not arr and t.startswith('struct') and '{' in t:
            k = m.start() + m.group(0).rindex('}')
            out.append((f'pad anon struct of {name} [{tag}]', [(k, k, ' u8 _acpad[0x100]; ')]))
        # extern volatile
        k = m.start() + m.group(0).index('extern') + 6
        out.append((f'extern volatile {name} [{tag}]', [(k, k, ' volatile')]))
        # every site vague / precise (outermost prefix of each occurrence = first site per start)
        for fm in ('vague', 'precise', 'bytecast', 'padsite'):
            ed, seen = [], []
            for s in sorted(gs, key=lambda s: (s.s, s.e)):
                f = forms(s).get(fm)
                if f and not overlap([(s.s, s.e)], seen):
                    ed.append((s.s, s.e, f))
                    seen.append((s.s, s.e))
            if ed:
                out.append((f'all {fm} {name} [{tag}]', ed))
        # pointer local
        occ = [o.start() for o in re.finditer(r'(?<![\w.>])' + re.escape(name) + r'\b', src) if o.start() >= b0]
        if occ:
            ed = [(b0, b0, f'\n    __typeof__({name}) *_acp_{name} = &{name};')]
            ed += [(o, o + len(name), f'(*_acp_{name})') for o in occ]
            out.append((f'pointer local {name} [{tag}]', ed))
        # real data symbol at X+O
        try:
            syms = aliaspad.symbol_table(name)
        except Exception:  # noqa: BLE001
            syms = []
        addr = next((a for a, n in syms if n == name), None)
        if addr is not None:
            at = {}
            for a, n in syms:
                at.setdefault(a, n)
            for s in gs:
                if s.O and at.get(addr + s.O) and at[addr + s.O] != name:
                    sym = at[addr + s.O]
                    k = m.end()
                    out.append((f'split {name}+{s.O:#x} -> {sym} [{tag}]',
                                [(k, k, f'\nextern {s.F} {sym};'), (s.s, s.e, sym)]))
    return out


# --------------------------------------------------------------------------------------------- main
def main():
    if len(sys.argv) > 4 and sys.argv[1] == '--trace-only':
        offs = {int(x) for x in sys.argv[2].split(',') if x}
        print('\n'.join(trace(sys.argv[4], sys.argv[3], offs)), flush=True)
        import os
        os._exit(0)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('name')
    ap.add_argument('file')
    ap.add_argument('out', nargs='?')
    ap.add_argument('--profile')
    ap.add_argument('-j', type=int, default=4)
    ap.add_argument('--all', action='store_true', help='every form on every site (default: all forms on sites at a '
                    'differing offset, vague/precise on the others)')
    ap.add_argument('--rounds', type=int, default=3)
    ap.add_argument('--beam', type=int, default=3, help='beam width of rounds 2+ (default 3)')
    ap.add_argument('--max2', type=int, default=120, help='singles tried on top of each beam entry (default 120)')
    ap.add_argument('--no-trace', action='store_true')
    ap.add_argument('--max', type=int, default=400, help='at most N variants judged in round 1')
    a = ap.parse_args()
    src = Path(a.file).read_text(encoding='utf-8-sig', errors='replace')
    prof = a.profile or (src.split('\n', 1)[0][len('/* compiler:'):].split('*/')[0].strip()
                         if src.startswith('/* compiler:') else '2.0/sp1p5')
    out = Path(a.out) if a.out else HERE / f'{a.name}.aliasclass.c'
    t0 = time.time()
    load_wb(a.name)
    base = judge(a.name, src, prof, full=True)
    offs, runs = diff_offsets(base)
    print(f'base: {base.get("status")} {base.get("diffs")} diffs (regnorm {base.get("regnorm")}, lcs {base.get("lcs")}), '
          f'profile "{prof}"', flush=True)
    if base.get('match'):
        print('already a match')
        return
    print('differing runs (target | candidate):')
    for i1, T, C in runs:
        print(f'  @{i1}: ' + ' ; '.join(T) + '  |  ' + ' ; '.join(C))
    print('load/store offsets in the differing runs:', sorted(offs))
    if not a.no_trace and prof.split()[0] == '2.0/sp1p5':
        print('scheduler trace (memory accesses, class, ordered behind; * = at a differing offset):', flush=True)
        # in a child process: Frida's helper keeps inherited pipe handles open and every later judge then blocks
        import subprocess
        r = subprocess.run([sys.executable, __file__, '--trace-only', ','.join(map(str, sorted(offs))), a.name, a.file],
                           capture_output=True, text=True, timeout=400)
        print((r.stdout + r.stderr).rstrip())
    sites, ex = find_sites(src, a.name)
    types = sorted({ty.replace('volatile', '').replace('const', '').strip() for _, ty, arr in ex.values()
                    if not arr and re.fullmatch(ID, ty.replace('volatile', '').replace('const', '').strip())
                    and ty.strip() not in SIZES})
    sizes = probe(src, prof, sites, types)
    sites = [s for s in sites if s.O is not None or (s.kind == 'path' and not arrayglob(ex, s.glob))]
    print(f'{len(sites)} access sites:', ', '.join(f'{s.text(src)[:40]}@{s.O if s.O is None else hex(s.O)}' for s in sites[:60]), flush=True)
    # a bitfield site (no offset from the probe) is focus when its global has a focus site or no site with an offset
    focus = [s for s in sites if s.O in offs or (s.O is not None and s.S and any(s.O <= o < s.O + s.S for o in offs))]
    focus_globs = {s.glob for s in focus if s.glob}
    focus += [s for s in sites if s.O is None and (s.glob in focus_globs or not focus)]
    focus_globs |= {s.glob for s in focus if s.glob}
    cands = []
    for s in sites:
        f = forms(s)
        keep = f if (a.all or s in focus) else {k: v for k, v in f.items() if k in ('vague', 'precise')}
        for k, v in keep.items():
            cands.append((f'{k} {s.text(src)[:48]} (+{s.O if s.O is None else hex(s.O)}){" *" if s in focus else ""}', [(s.s, s.e, v)],
                          0 if s in focus else 1))
    cands += [(d, e, 0 if '(nf)' not in d else 1) for d, e in global_variants(src, a.name, sites, ex, sizes, focus_globs)]
    cands.sort(key=lambda c: c[2])
    cands = cands[:a.max]
    print(f'round 1: {len(cands)} variants ({len(focus)} sites at a differing offset)', flush=True)
    br = rank(base)
    results = []

    def run(c):
        r = judge(a.name, apply(src, c[1]), prof)
        return c, r
    with ThreadPoolExecutor(a.j) as pool:
        for c, r in pool.map(run, cands):
            rk = rank(r)
            results.append((rk, c, r))
            mark = '+' if rk < br else ('=' if rk[:2] == br[:2] else ' ')
            print(f'  {mark} {r.get("status", "?"):7s} {r.get("diffs", "-")!s:>4} rn {r.get("regnorm", "-")!s:>3}  {c[0]}',
                  flush=True)
    # beam search: a lone flip is often worse (padding frees one store AND another access that must stay), so the
    # K best DISTINCT outcomes of each round (worse ones included, no-ops and size changes excluded) get every
    # focus single added on top (func_ov119_020efe68: pad D2 alone 7 -> 14, needs a second flip to come back)
    seen = {}
    best = (br, [], 'none')
    for rk, c, r in results:
        if rk < best[0]:
            best = (rk, c[1], c[0])
    pool_singles = [c for c in cands if c[2] == 0][:a.max2]
    beam = results
    for rnd in range(2, a.rounds + 1):
        if best[0][0] == 0:
            break
        fps, picked = {br[1:]}, []
        for rk, c, r in sorted(beam, key=lambda x: x[0]):
            if rk[0] != 1 or rk[1:] in fps:
                continue
            fps.add(rk[1:])
            picked.append((rk, c))
            if len(picked) >= a.beam:
                break
        tries = []
        for rk, (d, e, _) in picked:
            for d2, e2, _ in pool_singles:
                if overlap(e, e2) or d2 in d:
                    continue
                txt = apply(src, e + e2)
                if txt in seen:
                    continue
                seen[txt] = 1
                tries.append((d + ' & ' + d2, e + e2, 0))
        if not tries:
            break
        print(f'round {rnd}: {len(tries)} combinations on {len(picked)} beam entries: ' +
              ' | '.join(f'{d} ({rk[1]})' for rk, (d, _, _) in picked), flush=True)
        beam = []
        with ThreadPoolExecutor(a.j) as pool:
            for c, r in pool.map(run, tries):
                rk = rank(r)
                beam.append((rk, c, r))
                if rk < best[0]:
                    best = (rk, c[1], c[0])
                    print(f'  + {r.get("status", "?"):7s} {r.get("diffs", "-")!s:>4} rn {r.get("regnorm", "-")!s:>3}  {c[0]}',
                          flush=True)
        print(f'  round {rnd} best so far: {best[0][1] if best[0][0] else "MATCH"} ({best[2]})', flush=True)
    if best[1]:
        text = apply(src, best[1])
        if not text.startswith('/* compiler:'):
            text = f'/* compiler: {prof} */\n' + text
        out.write_text(text, encoding='utf-8')
        print(f'best: {best[2]} -> {best[0][1] if best[0][0] else "MATCH"} diffs (base {base.get("diffs")}); wrote {out}')
    else:
        print(f'best: no variant beats the base ({base.get("diffs")} diffs)')
    print(f'{time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
