"""aliaspad.py FILE.c [OUT.c] : pad the struct types of a file's extern globals up to the globals' real data size.

mwcc 2.0's alias pass (Alias.c) treats a field access as vague, may-alias-everything, when
`sizeof(struct) < 2 * (offset + size)`, so a draft that declares a global with a small struct (only the fields the
function uses) gets its stores pinned before unrelated loads, or loads held after unrelated stores. The real object is
usually larger: its size is the distance to the next symbol in symbols.txt. Padding the type to that size makes the
accesses precise (HoM r59: func_ov120_020f02b8 matched once data_ov120_020f4228 went 0x18 -> 0x40;
func_ov122_02055af0 56 -> 46 with padding + volatile bitfields).

For each `extern T name;` (T a typedef'd struct defined in FILE, name a data symbol of the game) it:
  1. reads sizeof(T) by compiling FILE plus a probe array of sizeofs (the build's mwcc rule and FILE's profile);
  2. reads the size of `name` to the next symbol in symbols.txt (often SMALLER than the object: data symbols split
     objects; shown for information);
  3. pads T to max(2 * sizeof(T), that size): with sizeof >= 2 * (offset + size) for every field, no access is
     vague any more (b6 needed 0x18 -> 0x40 while the next symbol was 0x1c away). `--real` pads to the symbol size only.
     It appends `u8 _aliaspad[N];` to T's definition (the largest need over all globals of type T).
Without OUT.c it only prints the table. `--judge NAME [--profile P]` judges FILE with each type padded alone, then
all of them together (workbench judge; FILE's profile by default), and writes OUT.c with the best. Run from the game dir. Judge OUT.c: padding can also make things worse (an
access that was vague now moves freely); in that case keep the padding and add `volatile` to the members whose
order must stay (technique volatile-bitfield-chain).
Technique id: alias-object-size. Origin: Heroes of Mana r59 b6 / b1b (2026-12-09).
"""
import struct
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ehsplit  # noqa: E402  compile_obj (the build's mwcc rule) + read_elf

EXTERN = re.compile(r'^\s*extern\s+(?:const\s+|volatile\s+)*([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*;', re.M)
TYPEDEF_END = r'\}}\s*{}\s*;'  # str.format: `}}` = a literal brace


def symbol_table(name: str) -> list[tuple[int, str]]:
    m = re.match(r'data_ov(\d{3})_', name)
    cfg = Path('config') / ehsplit.project.VERSION
    path = cfg / 'arm9' / ('overlays/ov' + m.group(1) if m else '') / 'symbols.txt'
    if not path.exists():
        path = cfg / 'arm9' / 'symbols.txt'
    out = []
    for line in path.read_text(encoding='utf-8').splitlines():
        p = re.match(r'(\S+)\s+kind:(\w+)\S*.*?addr:(0x[0-9a-fA-F]+)', line)
        if p and p.group(2) in ('data', 'bss', 'label', 'function'):
            out.append((int(p.group(3), 16), p.group(1)))
    return sorted(out)


def real_size(name: str):
    syms = symbol_table(name)
    for i, (a, n) in enumerate(syms):
        if n == name:
            nxt = next((b for b, _ in syms[i + 1:] if b > a), None)
            return None if nxt is None else nxt - a
    return None


def symbol_bytes(obj: Path, sym: str, n: int) -> bytes:
    """N bytes of SYM read from its OWN section (st_shndx). Before 2026-12-14 the probe was read from the first
    .rodata/.data section long enough: on a -profile function that is the __PROFILE_ENTRY name string (TrsModeSet:
    `sizeof 0x4d737254` = "TrsM"), so every aliaspad run on a -profile function padded and judged nothing (HoM r60 c8)."""
    b = obj.read_bytes()
    shoff, = struct.unpack_from('<I', b, 0x20)
    shentsize, shnum, _ = struct.unpack_from('<HHH', b, 0x2E)
    shs = [struct.unpack_from('<IIIIIIIIII', b, shoff + i * shentsize) for i in range(shnum)]
    st = next(s for s in shs if s[1] == 2)
    strt = shs[st[6]]
    for k in range(st[5] // 16):
        nm, v, _sz, _info, _oth, shn = struct.unpack_from('<IIIBBH', b, st[4] + 16 * k)
        s = strt[4] + nm
        if b[s:b.index(b'\0', s)].decode(errors='replace') == sym:
            sec = shs[shn]
            return b[sec[4] + v: sec[4] + v + n]
    raise KeyError(sym)


def sizeofs(src: Path, types: list[str]) -> dict[str, int]:
    text = src.read_text(encoding='utf-8')
    probe = text + '\nconst unsigned int __aliaspad_probe[] = {' + ', '.join(f'sizeof({t})' for t in types) + '};\n'
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / src.name
        f.write_text(probe, encoding='utf-8')
        data = symbol_bytes(ehsplit.compile_obj(f, Path(tmp)), '__aliaspad_probe', 4 * len(types))
    return {t: int.from_bytes(data[4 * i: 4 * i + 4], 'little') for i, t in enumerate(types)}


def main() -> None:
    real_only = '--real' in sys.argv
    argv = sys.argv[1:]
    jname = prof = None
    if '--judge' in argv:
        i = argv.index('--judge')
        jname = argv[i + 1]
        del argv[i:i + 2]
    if '--profile' in argv:
        i = argv.index('--profile')
        prof = argv[i + 1]
        del argv[i:i + 2]
    a = [x for x in argv if x != '--real']
    if not a:
        raise SystemExit(__doc__)
    src = Path(a[0])
    text = src.read_text(encoding='utf-8')
    globs = [(t, n) for t, n in EXTERN.findall(text)
             if re.search(TYPEDEF_END.format(re.escape(t)), text) and real_size(n) is not None]
    if not globs:
        raise SystemExit('no extern global of a struct type defined in the file')
    types = sorted({t for t, _ in globs})
    sz = sizeofs(src, types)
    need = {}
    for t, n in globs:
        r = real_size(n)
        want = r if real_only else max(r, 2 * sz[t])
        print(f'{n:28s} {t:20s} sizeof {sz[t]:#6x}  to next symbol {r:#6x}  ' + (f'pad to {want:#x}' if want > sz[t] else ''))
        if want > sz[t]:
            need[t] = max(need.get(t, 0), want - sz[t])
    if len(a) < 2:
        return

    def padded(chosen):
        out = text
        for t in chosen:
            m = list(re.finditer(TYPEDEF_END.format(re.escape(t)), out))[-1]
            out = out[:m.start()] + f'    u8 _aliaspad[{need[t]:#x}];\n' + out[m.start():]
        return out
    pick = list(need)
    if jname:
        # each type alone, then all: padding everything can undo what one type gains (func_ov120_020f02b8: none 37,
        # all 21, CursorA alone 0)
        import json
        import subprocess
        wb = Path(__file__).resolve().parent.parent / 'workbench.py'
        p = prof
        if p is None:
            p = text.split('\n', 1)[0][len('/* compiler:'):].split('*/')[0].strip() \
                if text.startswith('/* compiler:') else '2.0/sp1p5'

        def judge(t):
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / src.name
                f.write_text(t, encoding='utf-8')
                r = subprocess.run([sys.executable, str(wb), 'judge', '--profile', p, jname, str(f)],
                                   capture_output=True, text=True)
            try:
                j = json.loads(r.stdout.strip().splitlines()[-1])
            except (ValueError, IndexError):
                return 10 ** 9, 'error'
            return (0 if j.get('match') else j.get('diffs', 10 ** 8)), j.get('status', '?')
        best = (judge(text)[0], [])
        print(f'  none: {best[0]}', flush=True)
        for cand in [[t] for t in need] + ([list(need)] if len(need) > 1 else []):
            d, st = judge(padded(cand))
            print(f'  {"+".join(cand)}: {d} ({st})', flush=True)
            if d < best[0]:
                best = (d, cand)
        pick = best[1]
        print(f'best: {"+".join(pick) or "no padding"} ({best[0]} diffs)')
    Path(a[1]).write_text(padded(pick), encoding='utf-8')
    print(f'wrote {a[1]}: {len(pick)} type(s) padded')


if __name__ == '__main__':
    main()
