"""versionsweep.py - which mwccarm built this game? Fresh m2c drafts x every installed build, then integrate the exact ones.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/versionsweep.py               # report only (build/hunt/versionsweep/)
    python ../../../../studio/gametools/prototypes/versionsweep.py --commit      # + auto_match.commit_found (ROM verified)
    python ../../../../studio/gametools/prototypes/versionsweep.py --commit-only # integrate the last report

Pass 1: --sample drafts (ARM, main module, 40-500 bytes) with every version at -O4,p. Pass 2: every draft with the best
version, the other builds within 10 % of it that emit different code (at most 3), and the best one with -O4,s / -O2,p.
No draft is biased towards a compiler: they come from the target asm, not from src/. bl targets and literal pools are
masked, so only the ROM verify proves a match.

Why (2026-12-22): every game.toml says 2.0/sp1p5 (new_game.py default) and auto_match assumes it. On 7 new games the
right version was 1.2 for three and dsi for one; 12,078 functions matched with no manual work. -O2,p wins a few
functions on every game: a bias of m2c drafts, not a proof of the game's flags.
Pass 1 also tries -O1,s -sym off (2.0, 1.2, dsi): Toy Shop Tycoon (2026-12-24), 4 exact drafts of 941 at -O4 with the 25 versions,
the code of the game itself is -O1,s. Its sign: loads stay in source order (`mov r2, #0; ldr r1, =x`), never scheduled.
--thumb: the Thumb functions of the main module, with every build + -thumb (report found_thumb.json).
--overlays: the ARM functions of the ITCM and of every overlay instead of the main module (matches in
build/hunt/versionsweep/ov, integrated by `workbench.py submit-many`, then `match.py verify`). First run 2026-12-23,
Valkyrie Profile: overlays had never been tried in either version.
--overlays --thumb: the Thumb functions of every overlay (matches in build/hunt/versionsweep/ov_thumb). Written for
GTA Chinatown Wars (2026-12-24): 192 overlays, all Thumb.
"""
import argparse, bisect, collections, ctypes, hashlib, json, os, random, re, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GT))
_argv, sys.argv = sys.argv, sys.argv[:1]
import auto_match as am  # noqa: E402  (reads sys.argv at import)
sys.argv = _argv
pc = am.pc
SKIP = {'__FindExceptionTable'}  # exact alone, wrong once linked (Valkyrie EU + JP, WarioWare Touched)
OUT = am.ROOT / 'build' / 'hunt' / 'versionsweep'



def patient(write):
    """Windows sometimes refuses to open a file another program holds for a moment (EINVAL / EACCES on delinks.txt,
    2 games on 2026-12-22): the refusal comes before anything is written, so try again instead of losing the run."""
    def f(self, *args, **kw):
        for i in range(20):
            try:
                return write(self, *args, **kw)
            except OSError as e:
                if e.errno not in (13, 22) or i == 19:
                    raise
                time.sleep(0.5)
    return f


Path.write_text, Path.write_bytes = patient(Path.write_text), patient(Path.write_bytes)

THUMB = False
TARGET = {}  # --overlays: {name: bytes of the ROM}, read while the function's own module is selected


def overlay_candidates():
    import workbench as wb  # select_module points am / pc at one module's symbols, delinks and binary
    first = {}
    for n, ov in wb.overlay_index().items():
        if re.match(r'func_|_?_?[A-Za-z]', n):
            first.setdefault(ov, n)
    out = []
    for ov, n in sorted(first.items()):
        wb.select_module(n)
        data, base = pc.ARM9_BIN.read_bytes(), pc.ARM9_BASE  # read once: target_bytes opens the file each time
        for f in candidates():
            TARGET[f[0]] = data[f[2] - base:f[2] - base + f[1]]
            out.append(f)
    wb.select_module('main')
    return out



def candidates():
    if not THUMB:
        return am.candidates()
    taken, out = sorted(am.covered_ranges()), []
    starts = [a for a, _ in taken]
    for m in re.finditer(r'^(\S+) kind:function\(thumb,size=0x([0-9a-f]+)\) addr:0x([0-9a-f]+)', am.SYMBOLS.read_text(), re.M):
        name, size, addr = m[1], int(m[2], 16), int(m[3], 16)
        k = bisect.bisect_right(starts, addr) - 1
        if am.MAIN_TEXT[0] <= addr < am.MAIN_TEXT[1] and not (k >= 0 and addr < taken[k][1]):
            out.append((name, size, addr))
    return out


def asm_index(names):
    """{name: asm} in one pass over the disassembly: am.function_asm searches the whole text for every function, and
    every worker process would hold its own copy (GTA Chinatown Wars: 40,000 functions)."""
    names, out = set(names), {}
    for p in sorted(am.ASM_DIR.glob('*.s')):
        text = p.read_text(encoding='utf-8')
        for m in re.finditer(r'^(\S+): .*?^\s+(?:arm|thumb)_func_end \1$', text, re.S | re.M):
            if m[1] in names:
                out.setdefault(m[1], m[0])
    return out


def draft(job):
    f, asm = job
    if not asm or am.ASM_ONLY.search(asm):
        return None
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / 'f.s'
        p.write_text(asm + '\n')
        r = am.m2c_run([sys.executable, str(am.M2C), '-t', 'arm-mwcc-c', '--valid-syntax', str(p)])
    if r.returncode or 'M2C_ERROR' in r.stdout:
        return None
    return (*f, am.compile_fixes('#include "m2c.h"\n\n' + am.fix_byte_offsets(am.restore_leading_args(r.stdout, f[0]))))


def wrong_constants(tgt, cand, addr):
    """Pool words that hold a number (0 in the object = an address the linker fills) and are not the target's:
    compare_thumb masks the whole pool (`s16 x = 0xC350` gives 0xFFFFC350: GTA Chinatown Wars func_020b6934)."""
    n = 0
    for i in range(0, len(tgt) - 1, 2):
        w = int.from_bytes(tgt[i:i + 2], 'little')
        if w & 0xF800 == 0x4800:
            o = ((addr + i + 4) & ~3) + (w & 0xFF) * 4 - addr
            n += o + 4 <= len(cand) and any(cand[o:o + 4]) and cand[o:o + 4] != tgt[o:o + 4]
    return n


DISTANCE = None  # abisweep.py: (target, code, address) -> distance, also between codes of different sizes
LOOPS = set()  # drafts that made one build loop: skipped with the others (they loop there too)


def compile_part(job):
    """One compiler call for many drafts -> [(diffs or None, code hash)]; diffs >= 1000: other size."""
    items, (ver, extra) = job
    out = [(None, None)] * len(items)
    with tempfile.TemporaryDirectory() as t:
        w = Path(t)
        (w / 'objs').mkdir()
        for i, it in enumerate(items):
            (w / f'v{i}.c').write_text(it[3], encoding='utf-8')
        pend, nofail = [i for i, it in enumerate(items) if it[0] not in LOOPS], '-nofail'
        while pend:
            files = ' '.join(f'v{i}.c' for i in pend)
            r = am.run_limited(f'"{am.MWCC_ROOT / ver / "mwccarm.exe"}" -O4,p {pc.BASE_FLAGS} {extra} {nofail} '
                               f'-i "{am.ROOT / "include"}" -c {files} -o objs', cwd=w, shell=True, timeout=10 + len(items) // 2)
            if r.stderr == 'timeout':
                # one draft makes mwccarm loop: halve the group until it is alone
                if len(items) == 1:
                    LOOPS.add(items[0][0])
                    print('TIMEOUT', ver, extra, items[0][0], flush=True)
                    return out
                h = len(items) // 2
                return compile_part((items[:h], job[1])) + compile_part((items[h:], job[1]))
            miss = []
            for i in pend:
                o = w / 'objs' / f'v{i}.o'
                if not o.exists():
                    miss.append(i)
                    continue
                name, size, addr, _ = items[i]
                c = pc.compiled_function(o, name)
                if c is not None:
                    tgt = TARGET[name] if name in TARGET else pc.target_bytes(addr, size)
                    bad = (pc.compare_thumb(tgt, c, addr) if '-thumb' in extra else pc.compare(tgt, c, pc.branch_relocs(o, name)))[0]
                    if not bad and '-thumb' in extra:
                        bad = wrong_constants(tgt, c, addr)
                    bad = bad if len(c) == size else 1000 + abs(len(c) - size)
                    if bad and DISTANCE:
                        bad = max(1, DISTANCE(tgt, c, addr))
                    out[i] = (bad, hashlib.md5(c).hexdigest()[:8])
            pend, nofail = am.missing_after_call(miss, pend, nofail, {})
    return out


def sweep(items, profs, jobs):
    todo = [(items[i:i + 120], p) for p in profs for i in range(0, len(items), 120)]
    res = {p: [] for p in profs}
    with ThreadPoolExecutor(jobs) as ex:
        for j, r in zip(todo, ex.map(compile_part, todo)):
            res[j[1]].extend(r)
    return res


def exact(r):
    return sum(x[0] == 0 for x in r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sample', type=int, default=400)
    ap.add_argument('--max-size', type=int, default=1600)
    ap.add_argument('-j', type=int, default=6)
    ap.add_argument('--commit', action='store_true')
    ap.add_argument('--commit-only', action='store_true')
    ap.add_argument('--thumb', action='store_true', help='Thumb functions instead of ARM ones')
    ap.add_argument('--overlays', action='store_true', help='ITCM and overlay functions instead of the main module')
    ap.add_argument('--drafts', type=int, default=0, help='only this many random functions (quick look)')
    a = ap.parse_args()
    global THUMB
    THUMB = a.thumb
    th = '-thumb' if THUMB else ''
    report = OUT / ('found_ov_thumb.json' if a.overlays and THUMB else 'found_ov.json' if a.overlays else 'found_thumb.json' if THUMB else 'found.json')
    if sys.platform == 'win32':
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)  # below normal
    OUT.mkdir(parents=True, exist_ok=True)
    if not a.commit_only:
        t0 = time.time()
        cand = overlay_candidates() if a.overlays else candidates()
        if a.overlays:
            print(len(cand), 'open ITCM / overlay', 'Thumb' if THUMB else 'ARM', 'functions')
        elif THUMB:
            print(len(cand), 'open Thumb functions')
        else:
            print(len(cand), 'open ARM functions, epilogues', dict(collections.Counter(am.code_style(f[2], f[1]) for f in cand)))
        if a.drafts and len(cand) > a.drafts:
            cand = random.Random(2).sample(cand, a.drafts)
        small = 2 if THUMB else 8
        cand = [f for f in cand if small <= f[1] <= a.max_size]
        asm = asm_index(f[0] for f in cand)
        print(f'{len(asm)} of {len(cand)} functions in the disassembly, {time.time() - t0:.0f}s', flush=True)
        with Pool(a.j) as p:  # draft() needs no THUMB
            drafts = [d for d in p.imap(draft, [(f, asm.get(f[0])) for f in cand], chunksize=16) if d]
        print(f'{len(drafts)} drafts, {time.time() - t0:.0f}s', flush=True)
        some = [d for d in drafts if 40 <= d[1] <= 500]
        some = random.Random(1).sample(some, min(a.sample, len(some)))
        vers = [(f'{x.name}/{y.name}', th) for x in sorted(am.MWCC_ROOT.iterdir()) if x.is_dir()
                for y in sorted(x.iterdir()) if (y / 'mwccarm.exe').exists()]
        # a game built without scheduling (-O1): nothing matches at -O4 with any version; at -O1 debug info (-sym on, the
        # default here) also turns the peephole pass off: `mov r4, r0; cmp r4, #0` instead of `movs r4, r0`
        vers += [(v, f'-O1,s -sym off {th}'.strip()) for v in ('2.0/sp1p5', '1.2/sp3', 'dsi/1.1') if (am.MWCC_ROOT / v / 'mwccarm.exe').exists()]
        r1 = sweep(some, vers, a.j)
        for p in vers:
            print(f'  {am.prof_str(p):18}{exact(r1[p]):5} / {len(some)}')
        rank = sorted(vers, key=lambda p: (-exact(r1[p]), p[0] != am.COMPILERS[0][0]))
        top = exact(r1[rank[0]])
        keep, seen = [], set()
        for p in rank:
            code = tuple(x[1] for x in r1[p])
            if exact(r1[p]) >= 0.9 * top and code not in seen and len(keep) < 4:
                keep.append(p)
                seen.add(code)
        # a library built with another version: up to 2 more builds that match >= 3 sample drafts none of `keep` does
        for _ in range(2):
            won = {i for p in keep for i, x in enumerate(r1[p]) if x[0] == 0}
            more = {p: sum(x[0] == 0 and i not in won for i, x in enumerate(r1[p])) for p in rank}
            p = max(rank, key=lambda q: more[q])
            if more[p] < 3:
                break
            keep.append(p)
        profs = list(dict.fromkeys(keep + [(keep[0][0], f'{o} {th}'.strip()) for o in ('-O4,s', '-O2,p', '-O1,p')]))
        r2 = sweep(drafts, profs, a.j)
        base = r2[profs[0]]
        for p in profs:
            print(f'  {am.prof_str(p):20} exact {exact(r2[p]):5}  +{sum(x[0] == 0 != y[0] for x, y in zip(r2[p], base))}'
                  f' -{sum(y[0] == 0 != x[0] for x, y in zip(r2[p], base))}')
        found = []
        order = sorted(profs, key=lambda p: -exact(r2[p]) if p[1] == th else 1)
        for i, d in enumerate(drafts):
            win = next((p for p in order if r2[p][i][0] == 0), None)
            if win:
                found.append((*d[:3], d[3] if win == am.COMPILERS[0] else f'{am.MARKER}{am.prof_str(win)} */\n{d[3]}'))
        report.write_text(json.dumps(found), encoding='utf-8')
        print(f'{len(drafts)} drafts, {len(found)} exact, {sum(f[1] for f in found)} bytes, {time.time() - t0:.0f}s', flush=True)
    if a.overlays:
        d = OUT / ('ov_thumb' if THUMB else 'ov')
        d.mkdir(exist_ok=True)
        res = {}
        for n, size, _, src in json.loads(report.read_text(encoding='utf-8')):
            m = re.match(r'/\* compiler: ([^*]+?) \*/', src)
            (d / f'{n}.c').write_text(src, encoding='utf-8', newline='\n')
            res[n] = {'size': size, 'status': 'match', 'match': True, 'profile': m[1] if m else am.prof_str(am.COMPILERS[0])}
        (d / 'results.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
        if a.commit or a.commit_only:
            subprocess.run([sys.executable, str(GT / 'workbench.py'), 'submit-many', str(d)], check=True)
    elif a.commit or a.commit_only:
        from pipeline_lock import pipeline_lock
        am.WORK.mkdir(parents=True, exist_ok=True)
        with pipeline_lock('versionsweep'):
            bad = am.WORK / 'culprits.txt'  # dropped by an earlier commit_found
            skip = SKIP | set(bad.read_text(encoding='utf-8').split() if bad.exists() else [])
            still = {f[0] for f in candidates()} - skip
            found = [tuple(f) for f in json.loads(report.read_text(encoding='utf-8')) if f[0] in still]
            print('kept', am.commit_found(found) if found else 0, 'of', len(found))


if __name__ == '__main__':
    main()
