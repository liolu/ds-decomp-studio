"""sweepcommit.py - integrate the versionsweep.py reports of every module at once, for games with thousands of matches.

    cd games/<L>/<game>
    python ../../../../studio/gametools/prototypes/sweepcommit.py [report.json ...] [--limit N]

Default: every build/hunt/versionsweep/found*.json. `workbench.py submit-many` compiles each function again, one by one,
and searches the whole disassembly for each (GTA Chinatown Wars, 2026-12-24: 192 overlays, over an hour before the first
build). versionsweep already compared the bytes, so this writes all the files in one go, builds once, drops the files
find_culprits blames (moved to build/culprits/) and stops when the ROM is byte-identical. The proof is the ROM, then
`match.py verify`. No git commit. Killed on the way: the journal puts everything back at the next pipeline_lock.
"""
import argparse, collections, json, re, struct, sys, time
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GT))
_argv, sys.argv = sys.argv, sys.argv[:1]
import workbench as wb  # noqa: E402
import find_culprits  # noqa: E402
from pipeline_lock import pipeline_lock, journal_begin, journal_created, journal_end  # noqa: E402
sys.argv = _argv
am, project = wb.am, wb.project
SKIP = {'__FindExceptionTable'}  # exact alone, wrong once linked


def functions():
    """({name: thumb}, {address: name} for the addresses of one single function) of symbols.txt."""
    thumb, at = {}, collections.defaultdict(set)
    for p in project.CONFIG.rglob('symbols.txt'):
        for m in re.finditer(r'^(\S+) kind:function\((arm|thumb)[^)]*\) addr:0x(\w+)', p.read_text(encoding='utf-8'), re.M):
            thumb[m[1]] = m[2] == 'thumb'
            at[int(m[3], 16)].add(m[1])
    return thumb, {a: next(iter(n)) for a, n in at.items() if len(n) == 1}


def renamed(src, thumb, at):
    """The source with the functions named since the report was written (func_021472ec -> _s32_div_f)."""
    return re.sub(r'\bfunc_([0-9a-f]{8})\b', lambda m: m[0] if m[0] in thumb else at.get(int(m[1], 16), m[0]), src)


def bare_address(src, words, thumb):
    """A Thumb function whose address the original keeps without the Thumb bit: data that dsd took for code (an empty
    string), or a function that returns its own address. The linker always sets the bit: exact alone, wrong once linked."""
    return any(thumb.get(m[1]) and int(m[2], 16) in words for m in re.finditer(r'\b(func_(?:ov\d+_)?([0-9a-f]{8}))\b(?!\()', src))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('reports', nargs='*')
    ap.add_argument('--limit', type=int, default=0, help='only the first N functions (trial run)')
    a = ap.parse_args()
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)  # below normal, ninja too
    reports = [Path(r) for r in a.reports] or sorted((am.ROOT / 'build/hunt/versionsweep').glob('found*.json'))
    culprits = am.WORK / 'culprits.txt'
    am.WORK.mkdir(parents=True, exist_ok=True)
    skip = SKIP | set(culprits.read_text(encoding='utf-8').split() if culprits.exists() else [])
    index, mods, seen = wb.overlay_index(), collections.defaultdict(list), set()
    for r in reports:
        for name, size, addr, src in json.loads(r.read_text(encoding='utf-8')):
            if name not in skip and name.lower() not in seen and (not a.limit or len(seen) < a.limit):
                seen.add(name.lower())  # Windows: two names that differ by case are one file
                mods[index.get(name)].append((name, size, addr, src))
    with pipeline_lock('sweepcommit'):
        files = [*sorted(project.CONFIG.rglob('delinks.txt')), am.COMPILERS_TXT, *sorted(project.CONFIG.rglob('symbols.txt'))]
        journal_begin(files)
        created, refused = [], collections.Counter()
        thumb, at = functions()
        for ov, items in mods.items():
            wb.select_module(items[0][0] if ov is not None else 'main')
            taken, keep = am.covered_ranges(), []
            for name, size, addr, src in items:
                src, code = renamed(src, thumb, at), wb.pc.target_bytes(addr, size)
                words = {struct.unpack_from('<I', code, i)[0] for i in range(-addr % 4, len(code) - 3, 4)}
                why = ('already covered' if any(s < addr + size and addr < e for s, e in taken) else
                       'address without the Thumb bit' if bare_address(src, words, thumb) else
                       'not in .text' if not am.MAIN_TEXT[0] <= addr < am.MAIN_TEXT[1] else
                       wb.fake_match(src, wb.STD_HEAD + f'#define M2C_SELF_{name}\n' + src.split('\n', 1)[0], name))
                if why:
                    refused[why] += 1
                else:
                    keep.append((name, size, addr, src))
            if keep:
                created += am.integrate(keep)
        wb.select_module('main')
        journal_created(created)
        print(f'{len(created)} files written in {len(mods)} modules, left out: {dict(refused)}', flush=True)
        t0 = time.time()
        allowed = {p.relative_to(am.ROOT).as_posix() for p in created}
        dropped, ok = [], False
        dest = project.BUILD.parent / 'culprits' / time.strftime('%Y%m%d-%H%M%S')
        for n in range(12):  # modules only, every error of a round at once (ninja -k 0); the ROM comes last
            out = find_culprits.build(fast=True)
            if ok := find_culprits.modules_ok(out):
                break
            (am.WORK / 'sweepcommit_build.log').write_text(out[-3000000:], encoding='utf-8')
            found = find_culprits.find(out)
            for c in found[:12]:
                print('  ', c['file'], '; '.join(c['reasons'][:2])[:200], flush=True)
            bad = [c['file'] for c in found if c['file'] in allowed and c['file'] not in dropped]
            print(f'build {n + 1}: {len(bad)} culprits, {time.time() - t0:.0f}s', flush=True)
            if not bad:
                break
            find_culprits.drop(bad, dest)
            dropped += bad
        ok = ok and find_culprits.rom_ok(find_culprits.build())
        if dropped:
            with culprits.open('a', encoding='utf-8') as f:
                f.writelines(Path(d).stem + '\n' for d in dropped)
        print(f'ROM {"OK" if ok else "DIFFERS"}: {len(created) - len(dropped)} kept, {len(dropped)} dropped, {time.time() - t0:.0f}s')
        if not ok:
            print('left in place for a diagnosis; the next pipeline_lock undoes it')
            return 1
        journal_end()
    return 0


if __name__ == '__main__':
    sys.exit(main())
