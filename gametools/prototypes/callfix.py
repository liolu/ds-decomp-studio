"""callfix.py DIR [-j 6] [--out DIR/callfix] : judge MATCHES that link to the wrong symbols, fixed by position.

The judge masks bl targets and pool words, so a C file transplanted from another game (structxfer, donor files,
clone of a sibling) can MATCH while it still calls the donor's functions (`func_0210c520`, `_dsub`, ...): the build
then fails with `Undefined : "..."` and submit-many drops it as "ROM differs" (Pokemon Dash tour1 2026-12-02: 5 of
the 8 structxfer matches). For every DIR/NAME.c of DIR/results.json that is a match:
  1. compile it (its profile), read the object's .text relocations in order: calls (R_ARM_CALL / R_ARM_PC24 /
     R_ARM_JUMP24 / THM_CALL) and pool words (R_ARM_ABS32);
  2. read the target's `bl X` and `.word X` in order (workbench info);
  3. when both lists have the same length, every symbol of the candidate that is not a symbol of this game (or not
     the one at that position) is renamed to the target's symbol at the same position (whole word, whole file);
  4. rejudge + relcheck (pool order): only files that still match AND link to the target's symbols are written to
     --out (+ results.json for `workbench.py submit-many`).
A target that calls a local label (`.L_ADDR`, second entry point inside an asm function: the FP runtime) gets
`lbl_ADDR`, which auto_match.globalize_labels turns into a global symbol when the file is integrated.
Technique id: call-retarget. Run from the game dir."""
import argparse, json, re, subprocess, sys
from multiprocessing import Pool  # workbench keeps the selected module in globals: threads race on it
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GT))
import relcheck  # noqa: E402
from project import ROOT  # noqa: E402

CALL = re.compile(r'([0-9a-f]+)\s+R_ARM_(CALL|PC24|JUMP24|THM_CALL|THM_PC22|ABS32)\s+(\S+)')


def obj_relocs(src, prof):
    import workbench as wb
    _, msg, obj, tmp = wb.compile_one(src, prof)
    if obj is None: return None, None
    r = subprocess.run(['arm-none-eabi-objdump', '-r', str(obj)], capture_output=True, text=True)
    calls, words, sec = [], [], ''
    for line in r.stdout.splitlines():
        ms = re.match(r'RELOCATION RECORDS FOR \[(\S+)\]', line)
        if ms: sec = ms.group(1)
        m = CALL.match(line)
        if m and sec == '.text':
            sym = m.group(3) if m.group(2) == 'ABS32' else re.sub(r'[+-]0x[0-9a-fA-F]+$', '', m.group(3))  # bl: -8 addend
            (words if m.group(2) == 'ABS32' else calls).append((int(m.group(1), 16), sym))
    return [s for _, s in sorted(calls)], [s for _, s in sorted(words)]


def target_refs(name):
    info = json.loads(subprocess.run([sys.executable, str(GT / 'workbench.py'), 'info', name], capture_output=True,
                                     text=True, cwd=ROOT).stdout.lstrip('﻿'))
    asm = info.get('asm') or ''
    calls = re.findall(r'^\s+blx?\s+([A-Za-z_.][\w.]*)\s*$', asm, re.M)
    words = [w for w in re.findall(r'\.L_[0-9a-f]+: \.word (\S+)', asm) if not w.startswith('0x')]
    return calls, words


def fix(job):
    name, path, prof = job
    src = Path(path).read_text(encoding='utf-8', errors='replace')
    syms = relcheck.symbols()
    calls, words = obj_relocs(src, prof)
    if calls is None: return name, 'compile', None, {}
    tcalls, twords = target_refs(name)
    mp = {}
    for mine, theirs in ((calls, tcalls), (words, [re.sub(r'[+-]0x[0-9a-fA-F]+$', '', w) for w in twords])):
        mine = [s for s in mine if not s.startswith(('.', '@', '$'))]
        if len(mine) != len(theirs):
            return name, f'count {len(mine)} != {len(theirs)}', None, {}
        for a, b in zip(mine, theirs):
            if a == b or a == name: continue
            if b.startswith('.L_'): b = 'lbl_' + b[3:]  # second entry point: integrate() globalizes it
            if mp.get(a, b) != b: return name, f'ambiguous {a} -> {mp[a]} / {b}', None, {}
            mp[a] = b
    if not mp:
        missing = [s for s in calls + words if s not in syms and not s.startswith('lbl_') and not s.startswith(('.', '@', '$')) and s != name]
        return name, ('same symbols' if not missing else f'undefined {missing}'), None, {}
    out = src
    symren = {}
    for a, b in mp.items():
        if not re.search(r'(?<![\w$])' + re.escape(a) + r'(?![\w$])', src):
            # not in the C: a runtime helper the compiler calls by itself (`_ll_sdiv` for a long long `/`). The
            # game's symbol at that address gets the helper's name instead (--rename-symbols).
            if a in syms: return name, f'helper {a} already names another address', None, mp
            symren[b if not b.startswith('lbl_') else '.L_' + b[4:]] = a
            continue
        out = re.sub(r'(?<![\w$])' + re.escape(a) + r'(?![\w$])', b, out)
    if symren: mp = dict(mp, _symbols=symren)
    import workbench as wb
    r = wb.judge(name, out, prof)
    if not r.get('match'): return name, f'renamed {len(mp)}, no longer matches', None, mp
    same, _, _, msg = relcheck.check(name, out, prof)
    if not same: return name, f'renamed {len(mp)}, pool differs {msg}', None, mp
    return name, f'FIXED ({len(mp)} renamed)', out, mp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir'); ap.add_argument('-j', type=int, default=6); ap.add_argument('--out')
    ap.add_argument('--names', default='')
    ap.add_argument('--rename-symbols', action='store_true',
                    help='give the runtime helpers the compiler calls (_ll_sdiv, _deq...) their name in symbols.txt '
                         '(names.apply: symbols.txt + sources); without it they are only listed')
    a = ap.parse_args()
    d = Path(a.dir); out = Path(a.out) if a.out else d / 'callfix'
    res = json.loads((d / 'results.json').read_text(encoding='utf-8'))
    only = set(filter(None, a.names.split(',')))
    jobs = [(n, str(d / f'{n}.c'), r['profile']) for n, r in res.items()
            if isinstance(r, dict) and r.get('match') and (d / f'{n}.c').exists() and (not only or n in only)]
    won = {}
    with Pool(a.j) as ex:
        for name, why, src, mp in ex.imap(fix, jobs):
            print(f'{name}: {why} {mp if mp else ""}', flush=True)
            if src:
                out.mkdir(parents=True, exist_ok=True)
                (out / f'{name}.c').write_text(src, encoding='utf-8', newline='\n')
                won[name] = {k: v for k, v in res[name].items() if k != 'submit'} | {'src': str(d / f'{name}.c')}  # submit-many skips 'submit'
                if mp.get('_symbols'): won[name]['_symbols'] = mp['_symbols']
    ren = {}
    for n in won:
        for old, new in (won[n].pop('_symbols', None) or {}).items():
            if ren.get(old, new) != new: print(f'  conflict {old}: {ren[old]} / {new}')
            ren[old] = new
    if ren:
        print('symbols to rename (runtime helpers):', ren)
        if a.rename_symbols:
            import names
            names.apply(ren); print('  renamed in symbols.txt and sources (not built: submit-many will check)')
    if won:
        (out / 'results.json').write_text(json.dumps(won, indent=1), encoding='utf-8')
    print(f'callfix: {len(won)}/{len(jobs)} fixed -> {out}')


if __name__ == '__main__':
    main()
