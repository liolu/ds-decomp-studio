"""donorver.py DONORS_DIR REPO[,REPO...] [--glob '**/*.c'] [--versions 1.2/sp3,...] [-j 8] [--near 0.12] [--out DIR]
Compiles the donor sources with EVERY mwccarm version and compares each function with the game's unmatched ones.

Why: donors.sqlite fingerprints donors with two compilers only (one 1.2, one 2.0). A game often links libraries built
with other versions: the five NitroSystem g2d_CharCanvas functions of Heroes of Mana (overlay 123, 2.1 KB) sat at 9+
diffs for a month, the public NitroSystem source gives them all exactly under 1.2/sp3 (2026-12-25).

Include paths come from donors.sqlite (table `repo`), rewritten to DONORS_DIR (copy the repos to a fast disk first).
Headers are found with -gccinc; a header that
is missing is searched in the whole donor repo. A file that does not compile is tried again cut after its last good function (the
error line gives the place). Prints `EXACT target donor file version flags`, then the near ones (same size, few
diffs / close size), best first; writes OUT/found.json.
Run from the game folder. Technique id: donor-versions."""
import argparse
import difflib
import itertools
import json
import os
import re
import sqlite3
import struct
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import workbench as wb  # noqa: E402
import hunt  # noqa: E402

pc = wb.pc
ROOT = Path(os.environ['MWCCARM'])
BASE = '-enum int -char signed -str noreuse -proc arm946e -gccext,on -fp soft -inline on,noauto -lang c99 ' \
       '-Cpp_exceptions off -RTTI off -interworking -w off -gccinc -nolink -msgstyle gcc'.split()
# MSL headers the donors include and that no donor ships (written to OUT/stub)
STUBS = {
    'extras.h': '#ifndef STUB_EXTRAS_H\n#define STUB_EXTRAS_H\n#include <stddef.h>\n#include <time.h>\n#ifndef FILENAME_MAX\n#define FILENAME_MAX 256\n#endif\n#include <stdio.h>\ntypedef struct STUB_FILE FILE;\nvoid __msl_assertion_failed(const char *, const char *, const char *, int);\nint stricmp(const char *, const char *);\n'
                'int strcasecmp(const char *, const char *);\nint strnicmp(const char *, const char *, size_t);\n'
                'char *strdup(const char *);\nchar *itoa(int, char *, int);\nint strcmpi(const char *, const char *);\n#endif\n',
    'time.h': '#ifndef STUB_TIME_H\n#define STUB_TIME_H\ntypedef unsigned long time_t;\ntypedef unsigned long clock_t;\n'
              'struct tm { int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday, tm_yday, tm_isdst; };\n'
              'time_t time(time_t *);\nstruct tm *gmtime(const time_t *);\nstruct tm *localtime(const time_t *);\n'
              'time_t mktime(struct tm *);\nchar *ctime(const time_t *);\nchar *asctime(const struct tm *);\nclock_t clock(void);\n#endif\n',
}
DEFS = '-DSDK_ARM9 -DSDK_CODE_ARM -DSDK_FINALROM -DSDK_CW -DSDK_TS -DSDK_NITRO -D_NITRO -DNNS_FINALROM -DNDEBUG'.split()


def functions(b):
    """[(name, code, relocated word offsets)] of every ARM function defined in an ELF object (bytes)."""
    shoff, = struct.unpack_from('<I', b, 0x20)
    es, n, _ = struct.unpack_from('<HHH', b, 0x2E)
    S = [struct.unpack_from('<10I', b, shoff + i * es) for i in range(n)]
    rel = {}
    for s in S:
        if s[1] in (4, 9):
            step = 12 if s[1] == 4 else 8
            rel.setdefault(s[7], []).extend(struct.unpack_from('<II', b, o) for o in range(s[4], s[4] + s[5], step))
    sym = next(s for s in S if s[1] == 2)
    st = S[sym[6]][4]
    out = []
    for o in range(sym[4], sym[4] + sym[5], 16):
        nm, v, size, info, _o, shn = struct.unpack_from('<IIIBBH', b, o)
        if info & 15 != 2 or not size or shn >= n or v & 1:
            continue
        s = S[shn]
        name = b[st + nm:b.index(0, st + nm)].decode('latin-1')
        R = {off - v: i & 255 for off, i in rel.get(shn, ()) if v <= off < v + size}
        out.append((name, b[s[4] + v:s[4] + v + size], R))
    return out


def words(code, R=None):
    """Instruction words, branch targets and pool/relocated words masked."""
    W = list(struct.unpack('<%dI' % (len(code) // 4), code[:len(code) // 4 * 4]))
    for i, w in enumerate(W):
        if R and i * 4 in R:
            W[i] = (w & 0xFF000000) if R[i * 4] in (1, 27, 28, 29) else 0xFFFFFFFF
        elif not R and (w >> 25) & 7 == 5 and (w >> 24) & 1:
            W[i] = w & 0xFF000000
    return W


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir')
    ap.add_argument('repos')
    ap.add_argument('--glob', default='**/*.c')
    ap.add_argument('--match', default='', help='regex on the path')
    ap.add_argument('--versions', default='1.2/base,1.2/sp2,1.2/sp2p3,1.2/sp3,1.2/sp4,2.0/base,2.0/sp1p5,2.0/sp2p2')
    ap.add_argument('--opt', default='-O4,p')
    ap.add_argument('-j', type=int, default=8)
    ap.add_argument('--near', type=float, default=.12)
    ap.add_argument('--min', type=int, default=24)
    ap.add_argument('--unmatched', action='store_true', help='only the functions under 100 %% in build/<version>/report.json')
    ap.add_argument('--out', default='build/hunt/donorver')
    ap.add_argument('--keep', action='store_true', help='keep the objects in OUT/o (to look at a near one)')
    ap.add_argument('--db', default=os.environ.get('DONORS_DB', '../../../../donors.sqlite'))
    ap.add_argument('--define', action='append', default=[])
    a = ap.parse_args()
    D = Path(a.dir).resolve()
    O = Path(a.out).resolve()
    (O / 'o').mkdir(parents=True, exist_ok=True)
    (O / 'stub').mkdir(exist_ok=True)
    for k, v in STUBS.items():
        (O / 'stub' / k).write_text(v, encoding='utf-8')
    done = hunt.matched_names()
    todo = unmatched() if a.unmatched else None
    T = {}
    for name, addr, size in remaining(done):
        if size < a.min or todo is not None and name not in todo:
            continue
        try:
            wb.select_module(name)
            t = pc.target_bytes(addr, size)
        except (Exception, SystemExit):  # noqa: BLE001
            continue
        T[name] = (size, t, words(t), wb.MODULE, addr)
    print(len(T), 'targets', flush=True)
    c = sqlite3.connect(f'file:{Path(a.db).resolve().as_posix()}?mode=ro', uri=True)
    jobs = []
    for repo in a.repos.split(','):
        row = c.execute('select incs from repo where repo=?', (repo,)).fetchone()
        inc = []
        for p in re.findall(r'-i "([^"]*)"', row[0] if row else ''):
            p = p.replace('\\\\', '/').replace('\\', '/').split('decomps-externes/', 1)[-1]
            if (D / p).is_dir():
                inc += ['-i', str(D / p)]
        for f in sorted((D / repo).glob(a.glob)):
            if not a.match or re.search(a.match, f.as_posix()):
                jobs += [(repo, f, v, inc) for v in a.versions.split(',')]
    print(len(jobs), 'compilations', flush=True)
    bad, best, seq = {}, {}, itertools.count()

    heads = {}

    def where(repo, h):
        """Folders of the donor from which `#include h` would work."""
        if repo not in heads:
            heads[repo] = [p.as_posix() for p in (D / repo).rglob('*.h')]
        h = h.replace('\\', '/').lstrip('./')
        return [p[:-len(h) - 1] for p in heads[repo] if p.endswith('/' + h)][:6]

    def job(x):
        repo, f, v, inc = x
        out = O / 'o' / f'{os.getpid()}_{next(seq)}_{re.sub(chr(92) + "W", "_", f.stem)[:40]}'
        obj = out.with_suffix('.o')
        cmd = [str(ROOT / v / 'mwccarm.exe'), *a.opt.split(), *BASE, *DEFS, *['-D' + d for d in a.define], '-i', str(f.parent), *inc, '-i', str(O / 'stub')]
        src = f
        extra = []
        for _ in range(16):
            r = subprocess.run([*cmd, *extra, '-c', '-o', str(obj), str(src)], capture_output=True, stdin=subprocess.DEVNULL)
            if obj.exists():
                break
            msg = (r.stdout + r.stderr).decode('latin-1')
            bad[f] = msg[:400]
            new = []
            for h in set(re.findall(r"the file '([^']+)' cannot be opened", msg)):
                for d in where(repo, h):
                    if str(d) not in extra + new:
                        new += ['-i', str(d)]
            if new:
                extra += new
                continue
            m = re.search(re.escape(src.name) + r':(\d+)', msg)
            if not m:
                return x, []
            L = src.read_text(encoding='utf-8', errors='replace').split('\n')[:int(m[1]) - 1]
            while L and not L[-1].startswith('}'):
                L.pop()
            if not L or L[-1].startswith('} '):
                return x, []
            src = out.with_name(out.name + '_cut' + f.suffix)
            src.write_text('\n'.join(L) + '\n', encoding='utf-8')
        if not obj.exists():
            return x, []
        bad.pop(f, None)
        res = []
        for k in range(20):  # the antivirus may hold a fresh object for a moment
            try:
                data = obj.read_bytes()
                obj.unlink() if not a.keep else None
                break
            except OSError:
                time.sleep(.1 + k / 20)
        else:
            return x, []
        try:
            F = functions(data)
        except (StopIteration, struct.error, ValueError):
            return x, []
        for name, code, R in F:
            W = None
            for t, (size, tb, tw, _m, _a) in T.items():
                if abs(len(code) - size) > a.near * size:
                    continue
                if len(code) == size:
                    n, _ = pc.compare(tb, code, {o for o, k in R.items() if k in (1, 27, 28, 29)})
                    if n <= max(2, size // 4 * a.near * 2):
                        res.append((n, t, name, size))
                        continue
                W = W or words(code, R)
                s = difflib.SequenceMatcher(None, tw, W, False)
                if s.real_quick_ratio() > .8 and s.quick_ratio() > .8 and s.ratio() > .8:
                    res.append((1000 + int(1000 * (1 - s.ratio())), t, name, len(code)))
        return x, res

    with ThreadPoolExecutor(a.j) as ex:
        for (repo, f, v, _), res in ex.map(job, jobs):
            for n, t, name, size in res:
                rec = [n, t, name, size, f.relative_to(D).as_posix(), v]
                if t not in best or n < best[t][0]:
                    best[t] = rec
                    if n == 0:
                        print('EXACT', t, T[t][0], name, rec[4], v, flush=True)
    for rec in sorted(best.values()):
        if rec[0]:
            what = f'{rec[0]} diffs' if rec[0] < 1000 else f'~{100 - (rec[0] - 1000) / 10:.1f} %'
            print('near ', rec[1], T[rec[1]][0], what, rec[2], rec[3], rec[4], rec[5])
    print(len(bad), 'files do not compile')
    (O / 'bad.json').write_text(json.dumps({k.as_posix(): v for k, v in bad.items()}, indent=1), encoding='utf-8')
    (O / 'found.json').write_text(json.dumps(sorted(best.values()), indent=1), encoding='utf-8')


def unmatched():
    d = json.loads((wb.project.ROOT / 'build' / wb.project.VERSION / 'report.json').read_text(encoding='utf-8'))
    return {f['name'] for u in d['units'] for f in u.get('functions', []) if f.get('fuzzy_match_percent', 0) < 100}


def remaining(done):
    """(name, address, size) of every ARM function of the game that no source file covers."""
    base = wb.project.ARM9
    for f in [base / 'symbols.txt', base / 'itcm' / 'symbols.txt', *sorted((base / 'overlays').glob('ov*/symbols.txt'))]:
        if f.exists():
            for m in re.finditer(r'^(\S+) kind:function\(arm,size=0x([0-9a-f]+)\) addr:0x([0-9a-f]+)', f.read_text(encoding='utf-8'), re.M):
                if m[1] not in done:
                    yield m[1], int(m[3], 16), int(m[2], 16)


if __name__ == '__main__':
    main()
