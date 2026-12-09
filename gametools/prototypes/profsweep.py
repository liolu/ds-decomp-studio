"""profsweep.py NAME FILE.c|.cpp [-j 6] : judge ONE file on every usual profile (attemptsweep.PROFILES, each base version
also with the file's own extra flags), `-profile` added or dropped to fit the target (besttry.fix_profile).
Prints the scores best first; when one beats the file's own profile, rewrites the header (old -> FILE.preprof).
Under 2 minutes for one file at -j 6, so agents may run it.

Why: fj.py only judges .c files and its profile order follows the last winner. HoM r56 list23 func_ov004_020ca768:
after the C -> C++ rewrite (real virtual calls) the best profile moved from `2.0/sp1p5 -flag no-opt_common_subs` to
1.2/sp4 (30 -> 29); the agent found it by hand. Technique id: profile-sweep-one."""
import os, re, sys
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hunt  # noqa: E402


def score(r):
    if r.get('match'): return 0
    if r.get('status') in ('near', 'size'):
        return (r.get('diffs') or 0) + 1000 * abs((r.get('size') or 0) - (r.get('target_size') or 0)) + 1
    return 10 ** 9


def job(a):
    name, src, prof = a
    try:
        return score(hunt._judge((name, src, prof))), prof
    except Exception:
        return 10 ** 9, prof


def sibling_profiles(name, f):
    """profiles of NAME's matched siblings, from SIBLINGS.txt next to FILE (sibling.py output: `[PROFILE]` at the end
    of each row under the `NAME (N instructions)` line). HoM r57 list2 func_ov120_020ed920: its 0.98 sibling's
    `2.0/sp1p5 -O2,p` matched where the tuned flags stalled at 13."""
    p = Path(f).parent / 'SIBLINGS.txt'
    if not p.exists():
        return []
    out, mine = [], False
    for l in p.read_text(encoding='utf-8', errors='replace').splitlines():
        if not l.startswith(' '):
            mine = l.split(' ')[0] == name
            continue
        m = re.search(r'\[([^\]]+)\]\s*$', l)
        if mine and m and m.group(1) != 'default profile' and m.group(1) not in out:
            out.append(m.group(1))
    return out


def profiles(name, own, f=None):
    import attemptsweep, besttry
    out = []
    extra = ' '.join(x for x in (own or '').split()[1:] if x != '-profile')
    for p in list(attemptsweep.PROFILES) + ([own] if own else []) + (sibling_profiles(name, f) if f else []):
        for q in (p, f'{p.split()[0]} {extra}'.strip() if extra else None):
            if not q:
                continue
            q, _ = besttry.fix_profile(name, q)
            if q not in out:
                out.append(q)
    if own and '-thumb' in own.split():
        out = [own] + [p + ' -thumb' for p in out if p.startswith('1.2/') and '-thumb' not in p]
        # -O1 keeps loop-invariant `/` `%` (_s32_div_f) inside a loop where the default level hoists them, and drops
        # the u64-helper stack slot (HoM r59 b5 func_ov123_020a80b8: 158 -> 2 diffs with 1.2/base -O1 -thumb)
        for v in ('1.2/base', '1.2/sp2p3', '1.2/sp3'):
            for o in ('-O1', '-O1,p'):
                q = f'{v} {o} -thumb'
                if q not in out:
                    out.append(q)
    # a `movs r0,#0` right after a `bl` (an assert written `(void)(ok || (f(), 0));`) survives on 2.0 -O4 only with
    # the three flags together (no single or paired flag keeps it; HoM r59 list15: WH_StartScan, WH_StateInStartScan,
    # WH_ChildConnect, WH_ParentConnect all MATCH), or at -O1 (list12, but -O1 breaks the rest of those functions).
    try:
        import auto_match as am
        asm = am.function_asm(name) or ''
    except Exception:
        asm = ''
    if re.search(r'\n\s*bl\s+\S+\s*\n\s*movs\s+r0,\s*#0x0\s*\n', asm):
        three = '-flag no-opt_propagation -flag no-opt_dead_assignments -flag no-opt_optimizecontrolflow'
        for p in (f'2.0/sp1p5 {three}', '2.0/sp1p5 -O1', f'2.0/sp1p5 {extra} -O1'.replace('  ', ' ')):
            q, _ = besttry.fix_profile(name, p)
            if q not in out:
                out.append(q)
    # a moveq/movne pair on one register in the target (`moveq r0,#1; movne r0,#0`) where 2.0 emits movne then moveq: every source form gives the same
    # order, only `-flag no-opt_rebuildconditionals` keeps the written if/else order (HoM r59 OverLayControl 4 -> 0)
    if re.search(r'\n\s*moveq\s+(\w+),\s*#\S+\s*\n\s*movne\s+\1,\s*#', asm):
        q, _ = besttry.fix_profile(name, f'2.0/sp1p5 {extra} -flag no-opt_rebuildconditionals'.replace('  ', ' '))
        if q not in out:
            out.append(q)
    # 64-bit fixed-point code (smull/umull + `lsr #12`) where the target recomputes `d*i` each pass and a shifted
    # product twice: the PAIR no-opt_strength_reduction + no-opt_common_subs (each alone does not; HoM r59 b25
    # func_ov117_020e5f50 358 -> 49)
    if re.search(r'\b[su]mull\b', asm):
        pair = '-flag no-opt_strength_reduction -flag no-opt_common_subs'
        for p in (f'2.0/sp1p5 {pair}', f'2.0/sp1p5 {extra} {pair}'.replace('  ', ' ')):
            q, _ = besttry.fix_profile(name, p)
            if q not in out:
                out.append(q)
    return out


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__); sys.exit(1)
    name, f = a[0], a[1]
    j = int(a[a.index('-j') + 1]) if '-j' in a else 6
    raw = open(f, encoding='utf-8-sig').read()
    m = re.match(r'\s*/\*\s*compiler:\s*(.*?)\s*\*/[ \t]*\n', raw)
    own, src = (m.group(1), raw[m.end():]) if m else (None, raw)
    profs = profiles(name, own, f)
    if own and own not in profs:
        profs.insert(0, own)
    with Pool(j, initializer=hunt._init, initargs=(True,)) as pool:
        res = pool.map(job, [(name, src, p) for p in profs])
    base = dict((p, s) for s, p in res).get(own)
    for s, p in sorted(res):
        print(f'{"MATCH" if s == 0 else s:>10}  {p}{"   <- file" if p == own else ""}', flush=True)
    s, p = min(res)
    if base is not None and s < base:
        Path(f).replace(f + '.preprof')
        open(f, 'w', encoding='utf-8', newline='\n').write(f'/* compiler: {p} */\n' + src)
        print(f'header -> {p} ({base} -> {s})', flush=True)
    sys.stdout.flush(); os._exit(0)
