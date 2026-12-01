"""portblock.py --from DONOR_DIR [--apply] : port the donor's matched files whose code is not delinked here yet.

For every donor delinks block (main + itcm) whose source file is absent here, the donor bytes are searched at the
same address shifted by the offset of the nearest common neighbour, then anywhere in the module (unique hit only).
When the bytes are identical and no delinks block here touches the range, --apply copies the file, adds the block
and replaces the symbols of the range with the donor's (shifted). Run `ninja` / workbench verify after.
Why (Tom and Jerry USA, 2026-12-01): the region port left the MSL runtime (_fadd, _fsub, _ll_mod...) merged into one
func_ per file here (size = sum of the donor's functions): portsame/clone_match judge per function and never split.
"""
import argparse
import re
import shutil
from pathlib import Path

BLOCK = re.compile(r'^(\S+):\n((?:[ \t]+.*\n?)*)', re.M)
SEC = re.compile(r'^\s+(\.\w+)\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)', re.M)
ADDR = re.compile(r' addr:0x([0-9a-f]+)')
AUTO = re.compile(r'\b(func|data|\.L)_([0-9a-f]{8})\b')


def ver_dir(game: Path) -> Path:
    return next(d for d in sorted((game / 'config').iterdir()) if (d / 'arm9' / 'symbols.txt').exists())


def blocks(path: Path):
    t = path.read_text(encoding='utf-8', errors='replace') if path.exists() else ''
    out = []
    for m in BLOCK.finditer(t):
        secs = [(s, int(a, 16), int(b, 16)) for s, a, b in SEC.findall(m.group(2))]
        if secs:
            out.append((m.group(1), secs, m.group(0)))
    return out


def load_bin(extract: Path, mod: str):
    name = 'arm9' if mod == 'main' else mod
    b = extract / 'arm9' / f'{name}.bin'
    y = (extract / 'arm9' / f'{name}.yaml').read_text() if (extract / 'arm9' / f'{name}.yaml').exists() else ''
    m = re.search(r'base_address:\s*(\d+)', y)
    base = int(m.group(1)) if m else {'main': 0x02000000, 'itcm': 0x01ff8000}[mod]
    return b.read_bytes(), base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='donor', required=True)
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    here, donor = Path('.').resolve(), Path(a.donor).resolve()
    hv, dv = ver_dir(here), ver_dir(donor)
    hext, dext = here / 'extract' / hv.name, donor / 'extract' / dv.name
    have = {p.name for p in (here / 'src').rglob('*.c*')} | {p.name for p in (here / 'src').rglob('*.s')}
    ported = 0
    rd = lambda p: p.read_text(encoding='utf-8').split('\n') if p.exists() else []
    dcomp = {l.split()[0]: l for l in rd(dv / 'compilers.txt') if l.strip() and not l.startswith('#')}
    comp_add, written = [], []
    for mod, sub in (('main', ''), ('itcm', 'itcm')):
        hcfg, dcfg = hv / 'arm9' / sub, dv / 'arm9' / sub
        hb, db = blocks(hcfg / 'delinks.txt'), blocks(dcfg / 'delinks.txt')
        try:
            hbin, hbase = load_bin(hext, mod)
            dbin, dbase = load_bin(dext, mod)
        except FileNotFoundError:
            continue
        taken = [(s, e) for _, secs, _ in hb for _, s, e in secs]
        hnames = {Path(f).name: secs for f, secs, _ in hb}
        # offsets of common files (same name, same size) -> nearest neighbour shift
        anchors = sorted((secs[0][1], hnames[Path(f).name][0][1] - secs[0][1]) for f, secs, _ in db
                         if Path(f).name in hnames and secs[0][0] == '.text'
                         and secs[0][2] - secs[0][1] == hnames[Path(f).name][0][2] - hnames[Path(f).name][0][1])
        dsym = (dcfg / 'symbols.txt').read_text(encoding='utf-8').split('\n')
        hsp = hcfg / 'symbols.txt'
        hsym = hsp.read_text(encoding='utf-8').split('\n')
        REL = re.compile(r'^from:0x([0-9a-f]+) kind:\w+ to:0x([0-9a-f]+)', re.M)
        rel = lambda p: [(int(x, 16), int(y, 16)) for x, y in REL.findall(p.read_text(encoding='utf-8'))] \
            if p.exists() else []
        drel, hrel = rel(dcfg / 'relocs.txt'), rel(hcfg / 'relocs.txt')
        drel_text = (dcfg / 'relocs.txt').read_text(encoding='utf-8') if (dcfg / 'relocs.txt').exists() else ''
        rel_add = []
        at = lambda lines: {int(m.group(1), 16): l.split()[0] for l in lines
                            if (m := ADDR.search(l)) and not l.startswith('.')}
        dnames = at(dsym)
        hnames_at = at(hsym)
        if mod == 'itcm':  # itcm code calls main too
            dnames = {**at(rd(dv / 'arm9' / 'symbols.txt')), **dnames}
            hnames_at = {**at(rd(hv / 'arm9' / 'symbols.txt')), **hnames_at}
        add_blocks = []
        for f, secs, text in db:
            if Path(f).name in have or len(secs) != 1 or secs[0][0] != '.text':
                continue
            _, s, e = secs[0]
            want = dbin[s - dbase:e - dbase]
            near = min(anchors, key=lambda x: abs(x[0] - s), default=(0, 0))[1] if anchors else 0
            hs = s + near
            if hbin[hs - hbase:hs - hbase + len(want)] != want:
                i = hbin.find(want)
                if i < 0 or hbin.find(want, i + 1) >= 0 or len(want) < 16:
                    print(f'  skip {f}: bytes not found (uniquely)')
                    continue
                hs = hbase + i
            he, d = hs + (e - s), hs - s
            if any(x < he and hs < y for x, y in taken):
                continue  # already delinked here (under another name): nothing to do
            print(f'  port {f} {mod} 0x{s:08x} -> 0x{hs:08x}')
            ported += 1
            if not a.apply:
                continue
            inr = lambda l, lo, hi: (m := ADDR.search(l)) is not None and lo <= int(m.group(1), 16) < hi
            inner = lambda txt: AUTO.sub(lambda m: f'{m.group(1)}_{int(m.group(2), 16) + d:08x}'
                                         if s <= int(m.group(2), 16) < e else m.group(0), txt)  # names in the block
            # names outside the block: same relocation offset -> same target -> this project's name for it
            dr = sorted((fr - s, to) for fr, to in drel if s <= fr < e)
            hr = dict((fr - hs, to) for fr, to in hrel if hs <= fr < he)
            ext = {}
            for off, to in dr:
                dn_, hn_ = dnames.get(to), hnames_at.get(hr.get(off))
                if dn_ and hn_ and inner(dn_) != hn_ and not (s <= to < e):
                    ext[inner(dn_)] = hn_
            for l in dsym:  # a name this project already gives to the same code stays (other files use it)
                m = ADDR.search(l)
                if m and s <= int(m.group(1), 16) < e and not l.startswith('.'):
                    old = hnames_at.get(int(m.group(1), 16) + d)
                    if old and old != inner(l.split()[0]):
                        ext[inner(l.split()[0])] = old
            pat = re.compile(r'(?<![\w.])(' + '|'.join(map(re.escape, sorted(ext, key=len, reverse=True))) + r')\b') \
                if ext else None
            mv = lambda txt: pat.sub(lambda m: ext[m.group(1)], inner(txt)) if pat else inner(txt)
            hsym = [l for l in hsym if not inr(l, hs, he)]
            new = [mv(ADDR.sub(lambda m: ' addr:0x%08x' % (int(m.group(1), 16) + d), l)) for l in dsym if inr(l, s, e)]
            names = {l.split()[0] for l in new}
            hsym = [l for l in hsym if not l.split() or l.split()[0] not in names]  # a name moved here
            hsym += new
            # branches between the donor's functions of the block: one merged function here had no reloc for them
            hfrom = {fr for fr, _ in hrel}
            for fr, to in drel:
                if s <= fr < e and s <= to < e and fr + d not in hfrom:
                    k = re.search(r'^from:0x%08x kind:(\w+)' % fr, drel_text, re.M).group(1)
                    rel_add.append(f'from:0x{fr + d:08x} kind:{k} to:0x{to + d:08x} module:{mod}')
            hf = inner(f)
            add_blocks.append(f'{hf}:\n    complete\n    .text       start:0x{hs:08x} end:0x{he:08x}\n')
            dst = here / hf
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(mv((donor / f).read_text(encoding='utf-8', errors='replace')), encoding='utf-8', newline='\n')
            written.append(dst)
            if f in dcomp:
                comp_add.append(hf + dcomp[f][len(f):])
            taken.append((hs, he))
        if a.apply and rel_add:
            rp = hcfg / 'relocs.txt'
            lines = [l for l in rp.read_text(encoding='utf-8').split('\n') if l.strip()] + rel_add
            key = lambda l: int(l[7:15], 16) if l.startswith('from:0x') else -1
            rp.write_text('\n'.join(sorted(lines, key=key)) + '\n', encoding='utf-8', newline='\n')
            print(f'relocs {mod}: +{len(rel_add)}')
        if a.apply and add_blocks:
            key = lambda l: int(ADDR.search(l).group(1), 16) if ADDR.search(l) else -1
            body = [l for l in hsym if l.strip()]
            hsp.write_text('\n'.join(sorted(body, key=key)) + '\n', encoding='utf-8', newline='\n')
            dp = hcfg / 'delinks.txt'
            t = dp.read_text(encoding='utf-8')
            dp.write_text(t.rstrip('\n') + '\n\n' + '\n'.join(add_blocks), encoding='utf-8', newline='\n')
    # linker constants (not addresses) the ported files use: identical bytes = identical value
    lp, hlp = dv / 'arm9' / 'lcf_symbols.txt', hv / 'arm9' / 'lcf_symbols.txt'
    if a.apply and lp.exists():
        have_l = {l.split('=')[0].strip() for l in rd(hlp) if '=' in l}
        texts = ''.join(p.read_text(encoding='utf-8', errors='replace') for p in written)
        add = [l for l in rd(lp) if '=' in l and not l.startswith('#')
               and (n_ := l.split('=')[0].strip()) not in have_l and re.search(r'\b' + re.escape(n_) + r'\b', texts)
               and int(l.split('=')[1].strip(' ;'), 0) < 0x01000000]
        if add:
            old = hlp.read_text(encoding='utf-8').rstrip('\n') + '\n' if hlp.exists() else \
                '# linker-defined constants, from the donor version\n'
            hlp.write_text(old + '\n'.join(add) + '\n', encoding='utf-8', newline='\n')
            print(f'lcf_symbols: +{len(add)}')
    if comp_add:
        cp = hv / 'compilers.txt'
        cp.write_text(cp.read_text(encoding='utf-8').rstrip('\n') + '\n' + '\n'.join(comp_add) + '\n',
                      encoding='utf-8', newline='\n')
    print(f'{ported} donor file(s) {"ported" if a.apply else "portable (--apply)"}')


if __name__ == '__main__':
    main()
