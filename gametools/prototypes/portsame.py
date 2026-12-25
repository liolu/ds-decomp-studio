"""portsame.py OUT --from DONOR_DIR [-j 8] : port the matched source files of another version of the same game, by name.

For every unmatched function of this project (any module) whose name is also a matched file of the donor
(src/**/NAME.c|.cpp, e.g. the -profile functions renamed to their real names by profrename, or functions at the same
address), the donor's file is judged here with the donor's profile (its `/* compiler: */` first line, else the
donor's default). Files that name a func_/data_ symbol this project does not have are skipped (they would fail the
link: Undefined). Matches go to OUT/NAME.c + OUT/results.json for `workbench.py submit-many OUT`.
Why (HoM USA/JP, 2026-11-29): clone_overlays found 991 ov003 twins and matched 0, while the EU files judged
byte-identical as they are; region versions share most names after profrename.
"""
import argparse
import json
import re
import sys
from multiprocessing import Pool
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GT))

MARK = re.compile(r'/\*\s*compiler:\s*([^*]+?)\s*\*/')
SYM = re.compile(r'\b((?:func|data)_(?:ov\d+_)?[0-9a-f]{8}(?:_\w+)?)\b')


def used(text):
    """the func_/data_ names of the code (a `/* func_X from ... */` comment names the donor's own symbols)"""
    return SYM.findall(re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S))


def _job(args):
    name, path, prof = args
    import workbench as wb
    src = Path(path).read_text(encoding='utf-8', errors='replace').lstrip('﻿')
    try:  # select_module/judge may sys.exit: a dead pool worker hangs imap_unordered forever
        wb.select_module(name)
        r = wb.judge(name, src, prof)
    except BaseException as e:  # noqa: BLE001
        return name, path, prof, 'error ' + str(e)[:80]
    return name, path, prof, r.get('status')


RELOC = re.compile(r'^from:0x([0-9a-f]+) kind:(\w+) to:0x([0-9a-f]+)(?: module:(\S+))?', re.M)
FUNC = re.compile(r'^(\S+) kind:function\((?:arm|thumb),size=0x([0-9a-f]+)\) addr:0x([0-9a-f]+)', re.M)
ANY = re.compile(r'^(\S+) kind:(\S+?) addr:0x([0-9a-f]+)', re.M)


class Layout:
    """Symbols and relocations of every module of one version (config/<ver>/arm9)."""

    def __init__(self, arm9: Path):
        self.mods = {'main': arm9}
        if (arm9 / 'itcm').is_dir():
            self.mods['itcm'] = arm9 / 'itcm'
        for d in sorted((arm9 / 'overlays').glob('ov*')):
            self.mods[f'overlay({int(d.name[2:])})'] = d
        self.func, self.byaddr, self.relocs = {}, {}, {}
        for m, d in self.mods.items():
            t = (d / 'symbols.txt').read_text(encoding='utf-8', errors='replace') if (d / 'symbols.txt').exists() else ''
            for x in FUNC.finditer(t):
                self.func[x.group(1)] = (m, int(x.group(3), 16), int(x.group(2), 16))
            ba = {}
            for x in ANY.finditer(t):
                if not x.group(1).startswith('.'):
                    ba.setdefault(int(x.group(3), 16), x.group(1))
            self.byaddr[m] = ba
            r = (d / 'relocs.txt').read_text(encoding='utf-8', errors='replace') if (d / 'relocs.txt').exists() else ''
            self.relocs[m] = sorted((int(x.group(1), 16), x.group(2), int(x.group(3), 16), x.group(4) or m) for x in RELOC.finditer(r))

    def refs(self, name):
        """[(offset, kind, target name or None, target module)] of the relocations inside function `name`."""
        if name not in self.func:
            return None
        m, a, s = self.func[name]
        out = []
        for fr, k, to, tm in self.relocs.get(m, []):
            if a <= fr < a + s:
                out.append((fr - a, k, self.at(tm, to), tm))
        return out

    def at(self, mod, addr):
        """Name of the symbol at `addr`, else of the data symbol that contains it (`&table.field`, `table + 8`)."""
        ba = self.byaddr.get(mod, {})
        if addr in ba:
            return ba[addr]
        if not hasattr(self, '_sorted'):
            self._sorted = {}
        if mod not in self._sorted:
            self._sorted[mod] = sorted(ba)
        import bisect
        keys = self._sorted[mod]
        i = bisect.bisect_right(keys, addr) - 1
        if i >= 0 and addr - keys[i] < 0x1000 and not ba[keys[i]].startswith('func_'):
            return ba[keys[i]]
        return None


def rename_map(donor: 'Layout', here: 'Layout', name: str, hname: str | None = None) -> dict | None:
    """{donor symbol: this project's symbol} for the relocations of `name` (`hname` here), paired by offset (same
    code), else None."""
    d, h = donor.refs(name), here.refs(hname or name)
    if d is None or h is None or len(d) != len(h):
        return None
    mp = {}
    for (o1, k1, n1, m1), (o2, k2, n2, m2) in zip(d, h):
        if o1 != o2 or k1 != k2:
            return None
        if n1 and n2 and n1 != n2:
            if mp.get(n1, n2) != n2:
                return None
            mp[n1] = n2
    return mp


_STEMS = None


def donor_stems_of(donor: Path) -> set:
    """Names of the donor's source files (a donor file of the same name wins over a position pair)."""
    global _STEMS
    if _STEMS is None:
        _STEMS = {p.stem for p in (donor / 'src').rglob('*.c*')}
    return _STEMS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out'); ap.add_argument('--from', dest='frm', required=True); ap.add_argument('-j', type=int, default=8)
    ap.add_argument('--map-relocs', action='store_true',
                    help='rename the donor symbols to this version\'s, pairing the relocations of the function by offset')
    ap.add_argument('--pair-order', action='store_true',
                    help='also pair functions whose names differ (region versions with shifted addresses): each '
                         'module function lists are aligned by size, the donor file is renamed to this version name '
                         'and its symbols mapped through the relocations (implies --map-relocs)')
    a = ap.parse_args()
    if a.pair_order:
        a.map_relocs = True
    import project
    import hunt
    donor = Path(a.frm).resolve()
    unmatched = set(hunt.unmatched_sizes()) - hunt.matched_names()
    known = set()
    for f in project.ARM9.rglob('symbols.txt'):
        known |= set(re.findall(r'^(\S+) kind:', f.read_text(encoding='utf-8', errors='replace'), re.M))
    lcf = project.ARM9 / 'lcf_symbols.txt'
    if lcf.exists():
        known |= set(re.findall(r'^(\S+)\s*=', lcf.read_text(encoding='utf-8', errors='replace'), re.M))
    dver = sorted(p.name for p in (donor / 'config').iterdir() if (p / 'arm9').is_dir())[0]
    dcomp = donor / 'config' / dver / 'compilers.txt'
    toml = donor / 'game.toml'  # the donor's own default compiler, for its files without a marker
    m = re.search(r'^mwcc_version\s*=\s*"([^"]+)"', toml.read_text(encoding='utf-8'), re.M) if toml.exists() else None
    ddef = m.group(1) if m else '2.0/sp1p5'
    dprof = {}
    if dcomp.exists():
        for line in dcomp.read_text(encoding='utf-8').splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[0].startswith('src/'):
                dprof[Path(parts[0]).stem] = ' '.join(parts[1].split())
    # a -profile function whose name record still sits inside a data file (not its own _profrec_ file) cannot
    # integrate: its TU defines the record again and the build fails; skip it instead of failing a whole batch
    swallowed = set()
    pf = project.ROOT / 'build' / 'profnames.json'
    if pf.exists():
        prof = json.loads(pf.read_text(encoding='utf-8'))
        ranges = {}
        for d in (project.ARM9 / 'overlays').glob('ov*'):
            t = (d / 'delinks.txt').read_text(encoding='utf-8')
            rr = []
            for m in re.finditer(r'^(src/data/\S+\.c):\n((?:[ \t]+\S.*\n?)*)', t, re.M):
                if '_profrec_' in m.group(1):
                    continue
                rr += [(int(s, 16), int(e, 16)) for sec, s, e in
                       re.findall(r'(\.\w+)\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)', m.group(2)) if sec == '.data']
            ranges[d.name] = rr
        for n, v in prof.items():
            mo = re.match(r'func_(ov\d{3})_', v.get('old', ''))
            if not mo:
                continue
            s, e = v['rec'][0], v.get('end4', v['rec'][1])
            if any(a < e and s < b for a, b in ranges.get(mo.group(1), [])):
                swallowed.add(n)
        unmatched -= swallowed
        print(f'{len(swallowed)} -profile functions skipped: their name record is inside a data file', flush=True)
    jobs, skipped, mapped = [], 0, 0
    dl = hl = None
    if a.map_relocs:
        dl, hl = Layout(donor / 'config' / dver / 'arm9'), Layout(project.ARM9)
    pair = {}  # donor function name -> this version's name, for --pair-order
    if a.pair_order:
        import difflib
        for m in dl.mods:
            df = sorted((v[1], v[2], k) for k, v in dl.func.items() if v[0] == m)
            hf = sorted((v[1], v[2], k) for k, v in hl.func.items() if v[0] == m)
            sm = difflib.SequenceMatcher(None, [x[1] for x in df], [x[1] for x in hf], autojunk=False)
            for i, j, n in sm.get_matching_blocks():
                for k in range(n):
                    if df[i + k][2] != hf[j + k][2]:
                        pair[df[i + k][2]] = hf[j + k][2]
        print(f'{len(pair)} functions paired by position with a different name', flush=True)
    gmap = {}  # donor symbol -> this version's, from the relocations of every paired function (named data, SDK names)
    if dl is not None:
        votes = {}
        for dn_ in dl.func:
            hn_ = pair.get(dn_, dn_ if dn_ in hl.func else None)
            if hn_ is None:
                continue
            for k_, v_ in (rename_map(dl, hl, dn_, hn_) or {}).items():
                votes.setdefault(k_, set()).add(v_)
            if hn_ != dn_:
                votes.setdefault(dn_, set()).add(hn_)
        gmap = {k_: next(iter(v_)) for k_, v_ in votes.items() if len(v_) == 1 and k_ not in known}
        print(f'{len(gmap)} donor names translated through the relocations of the paired functions', flush=True)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    (out / 'src').mkdir(exist_ok=True)
    for f in list((donor / 'src').rglob('*.c')) + list((donor / 'src').rglob('*.cpp')):
        n = dn = f.stem
        if n not in unmatched and pair.get(n) in unmatched and pair[n] not in (donor_stems := donor_stems_of(donor)):
            n = pair[dn]
        if n not in unmatched:
            continue
        text = f.read_text(encoding='utf-8', errors='replace')
        if n != dn:
            text = re.sub(r'\b' + re.escape(dn) + r'\b', n, text)
        bad = [s for s in used(text) if s != n and s not in known]
        if (bad or n != dn) and dl is not None:
            mp = rename_map(dl, hl, dn, n)
            if mp is None and n != dn:
                skipped += 1
                continue
            if mp:
                text = re.sub(r'\b(' + '|'.join(map(re.escape, sorted(mp, key=len, reverse=True))) + r')\b',
                              lambda x: mp[x.group(1)], text)
                bad = [s for s in used(text) if s != n and s not in known]
                if not bad:
                    mapped += 1
                    p2 = out / 'src' / (n + f.suffix)
                    p2.write_text(text, encoding='utf-8', newline='\n')
                    f = p2
        if gmap:
            ids = set(re.findall(r'\b[A-Za-z_@][\w@$]*\b', text))
            g = {k_: gmap[k_] for k_ in ids if k_ in gmap and k_ != n}
            if g:
                text = re.sub(r'\b(' + '|'.join(map(re.escape, sorted(g, key=len, reverse=True))) + r')\b',
                              lambda x: g[x.group(1)], text)
                bad = [s for s in used(text) if s != n and s not in known]
                p2 = out / 'src' / (n + f.suffix)
                p2.write_text(text, encoding='utf-8', newline='\n')
                f = p2
        if bad:
            skipped += 1
            continue
        m = MARK.match(text.lstrip('﻿').split('\n', 1)[0])
        prof = ' '.join(m.group(1).split()) if m else dprof.get(dn, dprof.get(n, ddef))
        jobs.append((n, str(f), prof))
    if a.map_relocs:
        print(f'{mapped} donor files renamed through the relocations', flush=True)
    print(f'{len(jobs)} donor files to judge, {skipped} skipped (unknown symbols)', flush=True)
    res, miss = {}, {}
    with Pool(a.j) as pool:
        for n, path, prof, st in pool.imap_unordered(_job, jobs):
            if st == 'match' and n not in res:
                src = Path(path).read_text(encoding='utf-8', errors='replace').lstrip('﻿')
                (out / (n + '.c')).write_text(src, encoding='utf-8', newline='\n')
                res[n] = {'status': 'match', 'match': True, 'profile': prof, 'k': [0, 0]}
            elif n not in res:  # the donor's matching C, renamed for here: the best start for an agent
                (out / 'miss').mkdir(exist_ok=True)
                (out / 'miss' / Path(path).name).write_text(
                    Path(path).read_text(encoding='utf-8', errors='replace').lstrip('﻿'), encoding='utf-8', newline='\n')
                miss[n] = {'status': st, 'profile': prof, 'donor': path}
    (out / 'miss.json').write_text(json.dumps(miss, indent=0), encoding='utf-8')
    (out / 'results.json').write_text(json.dumps(res, indent=0), encoding='utf-8')
    print(f'{len(res)} matches -> {out} (workbench.py submit-many {out})')


if __name__ == '__main__':
    main()
