"""linkfix.py NINJA.LOG [--drop] | --sources DIR : repair the `Undefined` link errors of agent matches that judge cannot see (it masks bl and
literal names). From the game dir, on a log of a failed `ninja`.
 - `func_x(void*)`: a C++ source declares a callee without extern "C", so the name is mangled: adds extern "C" to the declaration.
 - `data_0212F9C4`: upper-case address, symbols are lower-case: lower-cases the name in the source.
 - `func_0202d478` renamed since the attempt was written (names.apply: _s32_div_f): the symbol at that address in
   symbols.txt replaces the name in the source (HoM r51, 2026-12-03).
 - `data_ov112_020ec4f4` that symbols.txt only has as a label (a word read inside another object): added as an absolute
   symbol to config/<v>/arm9/lcf_symbols.txt, like the earlier hand fixes (HoM r51 `i`, split-symbol-pool).
 - anything else (`func_020e33ac`, a call to a label inside a function, or a symbol that does not exist): with --drop the
   referencing file goes to build/culprits/ like find_culprits does, otherwise it is only listed.
Technique id: linkfix. Rerun ninja after it: the linker reports new names once the first ones are gone."""
import re, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import find_culprits  # noqa: E402
import project  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")
UNDEF = re.compile(r'Undefined : "([^"]+)"')
REF = re.compile(r'Referenced from "([^"]+)" in (\S+)\.o')


def parse(text):
    out, cur = {}, None
    for line in ANSI.sub('', text).splitlines():
        m = UNDEF.search(line)
        if m:
            cur = m.group(1)
            out.setdefault(cur, set())
            continue
        m = REF.search(line)
        if m and cur:
            out[cur].add(m.group(2))
    return out


def source_of(obj):
    for sub in ('auto', 'data'):
        p = project.ROOT / 'src' / sub / f'{obj}.c'
        if p.exists():
            return p
        p = p.with_suffix('.cpp')
        if p.exists():
            return p
    return None


def add_extern_c(text, name):
    """Puts extern "C" on the file-level declaration of `name`; False when none is found."""
    pat = re.compile(r'^(?!extern "C")((?:extern\s+)?[\w \t\*]+?\b' + re.escape(name) + r'\s*\([^;{]*\)\s*;)', re.M)
    new, n = pat.subn(lambda m: 'extern "C" ' + re.sub(r'^extern\s+', '', m.group(1)), text, count=1)
    return new if n else None


ADDR = re.compile(r'(?:func|data)_(?:ov(\d+)_)?([0-9a-fA-F]{8})$')


def symbol_table():
    """{(overlay or None, addr): (name, kind)} from every symbols.txt of the version."""
    tab = {}
    for f in project.ARM9.rglob('symbols.txt'):
        ov = re.search(r'ov(\d+)', f.parent.name)
        ov = int(ov.group(1)) if ov and f.parent.parent.name == 'overlays' else None
        for m in re.finditer(r'^(\S+) kind:(\w+)\S* addr:0x([0-9a-fA-F]+)', f.read_text(encoding='utf-8', errors='replace'), re.M):
            tab[(ov, int(m.group(3), 16))] = (m.group(1), m.group(2))
    return tab


def by_address(sym, tab):
    """('rename', new) | ('absolute', line) | None for an undefined func_/data_ name."""
    m = ADDR.match(sym)
    if not m:
        return None
    ov = int(m.group(1)) if m.group(1) else None
    addr = int(m.group(2), 16)
    hit = tab.get((ov, addr))
    if hit is None:
        return None
    name, kind = hit
    if name != sym and kind in ('function', 'data', 'bss'):
        return ('rename', name)
    if name == sym and kind == 'label' and sym.startswith('data_'):
        return ('absolute', f'{sym} = 0x{addr:08x};')
    return None


DONOR_NAME = re.compile(r'^/\* (\w+) from \S')


def donor_aliases(tab=None):
    """Runtime helpers matched from a donor under their placeholder name (src/donor/func_0202c014.c: `_dfix from
    kh-recoded-decomp`): code the compiler generates calls the real name (`_dfix` for a double -> int conversion), and
    the link fails with `Undefined : "_dfix"` though the function is there (HoM r59 func_ov111_020e4cfc, judged MATCH,
    refused). Adds `NAME = addr;` to lcf_symbols.txt for each such helper whose real name is no symbol yet."""
    tab = tab or symbol_table()
    names = set(tab['names']) if isinstance(tab, dict) and 'names' in tab else None
    sym_txt = (project.ARM9 / 'symbols.txt').read_text(encoding='utf-8')
    lcf = project.ARM9 / 'lcf_symbols.txt'
    old = lcf.read_text(encoding='utf-8') if lcf.exists() else ''
    added, seen = [], set()
    for f in sorted((project.ROOT / 'src' / 'donor').glob('func_*.c')):
        head = f.read_text(encoding='utf-8', errors='replace').split('\n')[:4]
        m = next((DONOR_NAME.match(l) for l in head if DONOR_NAME.match(l)), None)
        if not m or not re.fullmatch(r'_?[A-Za-z_]\w*', m.group(1)):
            continue
        real = m.group(1)
        # compiler runtime helpers only (`_dfix`, `_dflt`, `_ll_udiv`, `_s32_div_f`): the names code the compiler
        # generates calls. Other donor names (another game's func_X, SDK names) are not called implicitly, and
        # several donor files can claim the same SDK name (two OS_SNPrintf): never alias those.
        if not re.fullmatch(r'_[a-z][a-z0-9_]*', real) or real in seen:
            continue
        seen.add(real)
        if re.search(r'(?m)^' + re.escape(real) + r' ', sym_txt) or re.search(r'(?m)^' + re.escape(real) + r' =', old):
            continue
        a = re.search(r'(?m)^' + re.escape(f.stem) + r' kind:\S+ addr:(0x[0-9a-f]+)', sym_txt)
        if not a:
            continue
        added.append(f'{real} = {a.group(1)};')
    if added:
        lcf.write_text(old.rstrip('\n') + '\n' + '\n'.join(added) + '\n', encoding='utf-8', newline='\n')
        print('donor aliases:', ' '.join(added))
    return added


def main():
    if sys.argv[1] == '--aliases':  # only the donor aliases (runtime helpers under their placeholder name)
        donor_aliases()
        return
    if sys.argv[1] == '--sources':  # linkfix.py --sources DIR: fix_source on every DIR/*.c|.cpp, before submit-many
        tab = symbol_table()
        donor_aliases(tab)
        for f in sorted(Path(sys.argv[2]).glob('*.c*')):
            t = f.read_text(encoding='utf-8')
            new, notes = fix_source(t, tab)
            if new != t:
                f.write_text(new, encoding='utf-8', newline='\n')
            if notes:
                print(f.name, notes)
        return
    und = parse(Path(sys.argv[1]).read_text(encoding='utf-8', errors='replace'))
    bad, fixed = set(), 0
    tab = symbol_table()
    lcf = project.ARM9 / 'lcf_symbols.txt'
    for sym, objs in sorted(und.items()):
        mangled = re.match(r'(\w+)\(', sym)
        for obj in sorted(objs):
            p = source_of(obj)
            if p is None:
                print('no source', sym, obj)
                continue
            t = p.read_text(encoding='utf-8')
            if mangled:
                new = add_extern_c(t, mangled.group(1))
            elif re.fullmatch(r'data_(ov\d+_)?[0-9A-Fa-f]{8}', sym) and sym != sym.lower():
                new = t.replace(sym, sym.lower())
            else:
                new, act = None, by_address(sym, tab)
                if act and act[0] == 'rename':
                    new = re.sub('(?<![0-9A-Za-z_])' + re.escape(sym) + '(?![0-9A-Za-z_])', act[1], t)
                elif act and act[0] == 'absolute':
                    old = lcf.read_text(encoding='utf-8') if lcf.exists() else ''
                    if act[1] not in old:
                        lcf.write_text(old.rstrip('\n') + '\n' + act[1] + '\n', encoding='utf-8', newline='\n')
                    print('absolute', act[1])
                    fixed += 1
                    continue
            if new is None or new == t:
                print('unfixable', sym, '<-', obj)
                bad.add(p.relative_to(project.ROOT).as_posix())
                continue
            p.write_text(new, encoding='utf-8', newline='\n')
            fixed += 1
    print(f'{len(und)} undefined names, {fixed} sources fixed, {len(bad)} unfixable: {sorted(bad)}')
    if bad and '--drop' in sys.argv:
        find_culprits.drop(sorted(bad), project.BUILD.parent / 'culprits' / time.strftime('%Y%m%d-%H%M%S'))
        print('dropped', len(bad))



def fix_source(text, tab=None, lcf=None):
    """Before a submit, with no build: renames every func_/data_ placeholder that is no longer a symbol name to the
    symbol at its address, and adds absolute lcf symbols for data placeholders that are only labels. Returns
    (text, notes)."""
    tab = tab if tab is not None else symbol_table()
    notes = []
    # `#define func_0202071c MATH_QSort` (an agent writes the SDK name, the game still calls it func_X): the link
    # fails with `Undefined : "MATH_QSort"` (HoM r59 func_ov112_020e72cc). When NAME is no symbol of the version,
    # drop the define and call the placeholder; when it is one, keep the define out and call NAME.
    names = {v[0] for v in tab.values()}
    # C++ source (a .c the tools build as C++, or a .cpp): a file-level prototype of a C symbol of the game gets
    # extern "C", else its name is mangled and the link fails (HoM r59 func_ov123_020d13a8: func_ov123_020d2758(void*))
    try:
        import auto_match
        cpp = auto_match.is_cpp_source(text)
    except Exception:
        cpp = False
    if cpp:
        for m in list(re.finditer(r'(?m)^(?!extern "C")(?:extern\s+)?[A-Za-z_][\w \t\*]*?\b([A-Za-z_]\w*)\s*\([^;{]*\)\s*;', text)):
            if m.group(1) in names:
                new = add_extern_c(text, m.group(1))
                if new:
                    text = new
                    notes.append(f'extern "C" {m.group(1)}')
    for m in list(re.finditer(r'(?m)^#define\s+((?:func|data)_(?:ov\d+_)?[0-9a-f]{8})\s+([A-Za-z_]\w*)\s*\n', text)):
        ph, real = m.group(1), m.group(2)
        text = text.replace(m.group(0), '', 1)
        keep = real if real in names else ph
        gone = ph if keep == real else real
        text = re.sub('(?<![0-9A-Za-z_])' + re.escape(gone) + '(?![0-9A-Za-z_])', keep, text)
        notes.append(f'#define {ph} {real} -> {keep}')
    for sym in sorted(set(re.findall(r'(?<![0-9A-Za-z_])((?:func|data)_(?:ov\d+_)?[0-9a-fA-F]{8})(?![0-9A-Za-z_])', text))):
        act = by_address(sym, tab)
        if act and act[0] == 'rename':
            text = re.sub('(?<![0-9A-Za-z_])' + re.escape(sym) + '(?![0-9A-Za-z_])', act[1], text)
            notes.append(f'{sym} -> {act[1]}')
        elif act and act[0] == 'absolute':
            lcf = lcf or project.ARM9 / 'lcf_symbols.txt'
            old = lcf.read_text(encoding='utf-8') if lcf.exists() else ''
            if act[1] not in old:
                lcf.write_text(old.rstrip('\n') + '\n' + act[1] + '\n', encoding='utf-8', newline='\n')
            notes.append(act[1])
    return text, notes


if __name__ == '__main__':
    main()
