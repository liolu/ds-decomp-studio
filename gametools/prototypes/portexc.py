"""portexc.py --from DONOR_DIR [--apply] : give this version the donor's C++ exception sections (.exception/.exceptix).

The linker builds the exception tables at the end of .text from per-file records: .exception (@ET@ action records,
owned by the functions that need them) and .exceptix (address, size, action) entries, emitted when the file is
compiled with -Cpp_exceptions on. Once the donor version has split them (Tom and Jerry EU commit 59e7141eba), this
copies the split here:
- the module header: .text ends where .exception starts, then .exception and .exceptix (shifted like .init);
- each donor block that owns a .exceptix range: the same range here (same shift) goes to the block whose .text
  holds the function addresses written in those entries (read from this version's ROM, so the files may be named
  or grouped differently here);
- that file's compilers.txt line gets -Cpp_exceptions on (or the donor's line when it has none here).
Entries whose functions are not delinked here are reported and left in the gap. .exception records stay with the
donor functions that own them (port those functions with their block, e.g. __pformatter, __strtold).
Why (Tom and Jerry USA, 2026-12-01): __pformatter/__strtold judged `match` but changed the ROM: their @ET@ record
and .exceptix entry had no section here.
Run `ninja` after --apply: the ROM must stay byte-identical (then match.py verify).
"""
import argparse
import re
import struct
from pathlib import Path

BLOCK = re.compile(r'^(\S+):\n((?:[ \t]+.*\n?)*)', re.M)
SEC = re.compile(r'^(\s+)(\.\w+)(\s+)start:0x([0-9a-f]+) end:0x([0-9a-f]+)(.*)$', re.M)


def ver_dir(game: Path) -> Path:
    return next(d for d in sorted((game / 'config').iterdir()) if (d / 'arm9' / 'symbols.txt').exists())


def header(text: str):
    head = text.split('\n\n', 1)[0]
    return {m.group(2): (int(m.group(4), 16), int(m.group(5), 16)) for m in SEC.finditer(head)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='donor', required=True)
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    here, donor = Path('.').resolve(), Path(a.donor).resolve()
    hv, dv = ver_dir(here), ver_dir(donor)
    hd, dd = hv / 'arm9' / 'delinks.txt', dv / 'arm9' / 'delinks.txt'
    ht, dt = hd.read_text(encoding='utf-8'), dd.read_text(encoding='utf-8')
    hh, dh = header(ht), header(dt)
    if '.exceptix' not in dh:
        raise SystemExit('the donor has no .exceptix section')
    if '.exceptix' in hh:
        raise SystemExit('this version already has .exceptix')
    delta = hh['.init'][0] - dh['.init'][0]
    hbin = (here / 'extract' / hv.name / 'arm9' / 'arm9.bin').read_bytes()
    dbin = (donor / 'extract' / dv.name / 'arm9' / 'arm9.bin').read_bytes()
    base = 0x02000000
    es, ee = dh['.exception']
    if hbin[es + delta - base:ee + delta - base] != dbin[es - base:ee - base]:
        raise SystemExit('the .exception records differ between the versions')
    word = lambda addr: struct.unpack_from('<I', hbin, addr - base)[0]
    # this version's blocks: name -> (text ranges, block text)
    hblocks = []
    for m in BLOCK.finditer(ht):
        texts = [(int(s, 16), int(e, 16)) for _, sec, _, s, e, _ in SEC.findall(m.group(2)) if sec == '.text']
        if texts:
            hblocks.append((m.group(1), texts))
    owner = lambda addr: next((f for f, texts in hblocks if any(s <= addr < e for s, e in texts)), None)
    add = {}  # here file -> [(start, end)]
    donor_file = {}
    missing = 0
    excrec = {}  # here file -> its @ET@ records (.exception), from the donor block that owns them
    for m in BLOCK.finditer(dt):
        secs = SEC.findall(m.group(2))
        rec = [(int(s, 16) + delta, int(e, 16) + delta) for _, sec, _, s, e, _ in secs if sec == '.exception']
        ix = [int(s, 16) + delta for _, sec, _, s, e, _ in secs if sec == '.exceptix']
        if rec and ix and (f := owner(word(ix[0]))):
            excrec[f] = rec
        for _, sec, _, s, e, _ in secs:
            if sec != '.exceptix':
                continue
            s, e = int(s, 16) + delta, int(e, 16) + delta
            for x in range(s, e, 12):  # one entry per function: files may be grouped differently here
                f = owner(word(x))
                if f is None:
                    print(f'  gap  {m.group(1)}: entry 0x{x:08x} (function 0x{word(x):08x} not delinked here)')
                    missing += 1
                    continue
                add.setdefault(f, []).append((x, x + 12))
                donor_file[f] = m.group(1)
    for f, rs in add.items():
        print(f'  {f}: ' + ', '.join(f'0x{s:08x}-0x{e:08x}' for s, e in rs))
    print(f'{sum(map(len, add.values()))} .exceptix ranges for {len(add)} files, {missing} left in the gap')
    if not a.apply:
        return
    # header
    tline = re.search(r'^(\s+\.text\s+start:0x[0-9a-f]+ end:)0x([0-9a-f]+)(.*)$', ht, re.M)
    hs = es + delta
    xs, xe = dh['.exceptix'][0] + delta, dh['.exceptix'][1] + delta
    assert int(tline.group(2), 16) == xe, 'this .text does not end where the donor .exceptix ends'
    new_head = (f'{tline.group(1)}0x{hs:08x}{tline.group(3)}\n'
                f'    .exception  start:0x{hs:08x} end:0x{xs:08x} kind:rodata align:1\n'
                f'    .exceptix   start:0x{xs:08x} end:0x{xe:08x} kind:rodata align:4')
    ht = ht[:tline.start()] + new_head + ht[tline.end():]

    def fix(m):
        f = m.group(1)
        if f not in add:
            return m.group(0)
        body = m.group(2).rstrip('\n')
        lines = ''.join(f'\n    .exception  start:0x{s:08x} end:0x{e:08x}' for s, e in excrec.get(f, []))
        lines += ''.join(f'\n    .exceptix   start:0x{s:08x} end:0x{e:08x}' for s, e in merge(add[f]))
        return f'{f}:\n{body}{lines}\n'
    ht = BLOCK.sub(fix, ht)
    hd.write_text(ht, encoding='utf-8', newline='\n')
    # compilers
    cp, dcp = hv / 'compilers.txt', dv / 'compilers.txt'
    dcomp = {l.split()[0]: l for l in dcp.read_text(encoding='utf-8').split('\n') if l.strip() and not l.startswith('#')}
    lines = cp.read_text(encoding='utf-8').rstrip('\n').split('\n')
    have = {l.split()[0]: i for i, l in enumerate(lines) if l.strip() and not l.startswith('#')}
    for f in add:
        if f in have:
            if '-Cpp_exceptions on' not in lines[have[f]]:
                lines[have[f]] += ' -Cpp_exceptions on'
        else:
            d = dcomp.get(donor_file[f])
            if not d:
                print(f'  no compilers line for {f}: add one with -Cpp_exceptions on')
                continue
            lines.append(f + d[len(donor_file[f]):])
    cp.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print('applied: run configure + ninja')


def merge(rs):
    out = []
    for s, e in sorted(rs):
        if out and out[-1][1] == s:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


if __name__ == '__main__':
    main()
