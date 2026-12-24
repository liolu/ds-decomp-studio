"""relcheck.py NAME FILE.c [PROFILE] : compile FILE.c and compare the order/addresses of its .text ABS32 relocations
(literal pool) with the target's .word list. The judge MASKS pool words (and bl targets), so a judge MATCH with a
different pool order / addend / swapped arguments links to a different ROM ("ROM differs", silently undone by
workbench commit). Run it on every match before submitting. In protorun it runs only when the start C matches.
Technique id: pool-check. Origin: TnJ build/hunt/w/relcheck.py (func_02032c40 `b = a = 0`, func_02040094 +0x18)."""
import json, re, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from project import ROOT  # noqa: E402

HERE = Path(__file__).resolve().parent


def symbols():
    syms = {}
    # every module: config/<ver>/arm9/symbols.txt, itcm/, overlays/ovNNN/ (the old */*/* glob never reached overlays,
    # so every overlay symbol was None and None == None passed: false SAME, HoM r45 2026-11-30)
    for f in sorted(ROOT.glob('config/**/symbols.txt')):
        for line in open(f, encoding='utf-8', errors='replace'):
            m = re.match(r'(\S+)\s.*addr:0x([0-9a-fA-F]+)', line)
            if m: syms.setdefault(m.group(1), int(m.group(2), 16))
    return syms


def check(name, src, prof):
    """(same?, target pool, candidate relocs, message)"""
    import workbench as wb
    objbytes, msg, obj, tmp = wb.compile_one(src, prof)
    if obj is None: return None, [], [], 'compile failed: ' + msg[:300]
    r = subprocess.run(['arm-none-eabi-objdump', '-r', str(obj)], capture_output=True, text=True)
    cand, sec, every = [], '', set()
    for line in r.stdout.splitlines():
        ms = re.match(r'RELOCATION RECORDS FOR \[(\S+)\]', line)
        if ms: sec = ms.group(1)
        m = re.match(r'([0-9a-f]+)\s+R_ARM_ABS32\s+(\S+)', line)
        if m and sec == '.text': cand.append(m.group(2))
        m = re.match(r'[0-9a-f]+\s+R_ARM_\w+\s+([^\s+-]+)', line)
        if m and sec == '.text': every.add(m.group(1))
    # a .cpp whose prototypes sit outside extern "C" calls the C++-mangled name (_Z13func_0200b8acPv): the judge masks
    # bl targets and the pool check only sees ABS32, so it passed, then the ROM link failed (Sims 2 func_020150f4,
    # 2026-12-22). Any mangled name the game does not define is refused here.
    known = symbols()
    mangled = sorted(s for s in every if re.search(r'^_Z\d|__F|__\d+[A-Za-z_]', s) and s not in known)
    if mangled:
        return False, [], cand, f'MANGLED: {mangled} not in symbols.txt (declare them inside extern "C")'
    # any other name the game does not have (a template placeholder left in, `CALL(...)`): the judge masks bl targets,
    # the link then fails (Valkyrie func_ov008_020c7164, 2026-12-24). Names the object defines itself are fine.
    nm = subprocess.run(['arm-none-eabi-nm', '-u', str(obj)], capture_output=True, text=True).stdout
    undefined = {l.split()[-1] for l in nm.splitlines() if l.split()} & every
    lcf = {m for f in ROOT.glob('config/**/lcf_symbols.txt')
           for m in re.findall(r'^(\S+)\s*=', f.read_text(encoding='utf-8'), re.M)}
    unknown = sorted(u for u in undefined - set(known) - lcf if not re.fullmatch(r'OVERLAY_\d+_ID', u))  # dsd's lcf has these
    if unknown:
        return False, [], cand, f'UNKNOWN NAME: {unknown} not in symbols.txt'
    info = json.loads(subprocess.run([sys.executable, str(HERE / 'workbench.py'), 'info', name], capture_output=True,
                                     text=True, cwd=ROOT).stdout.lstrip('\ufeff'))
    if not (info.get('asm') or '').strip():
        if info.get('matched') is False:  # a version where `ninja dis` never ran (Sims 2 JP, 2026-12-22)
            return None, [], cand, 'no target asm: no disassembly yet, run `ninja dis` in the game folder'
        return None, [], cand, 'no target asm: the function is already matched (relcheck is for candidates)'
    words = [w for w in re.findall(r'\.L_[0-9a-f]+: \.word (\S+)', info['asm']) if not w.startswith('0x')]
    syms = symbols()

    def addr(expr):
        m = re.match(r'(.+?)([+-]0x[0-9a-fA-F]+)?$', expr)
        a = syms.get(m.group(1))
        if a is None:
            m2 = re.match(r'0x([0-9a-fA-F]+)$', m.group(1)); a = int(m2.group(1), 16) if m2 else None
        return expr if a is None else a + (int(m.group(2), 16) if m.group(2) else 0)  # unknown: compare by name
    ta = [addr(w) for w in words]
    ca = [addr(c) for c in cand if not c.startswith('.')]  # '@N' (own string literal) never equals a data symbol
    # constant pool words (`.word 0x479c`) are masked by the judge too and carry no relocation: a C constant left at
    # another version's value (struct offset shifted by 8 in Sims 2 JP, 2026-12-22) passed judge + this check, then
    # the ROM checksum failed. Compare them with the candidate's bytes at the same offset.
    base = int(str(info.get('addr', '0')), 0)
    fb = wb.pc.compiled_function(obj, name) if ta == ca else None  # this function's bytes, not the whole .o
    if ta == ca and fb and base:
        for la, w in re.findall(r'\.L_([0-9a-f]+): \.word (0x[0-9a-fA-F]+)\b', info['asm']):
            off = int(la, 16) - base
            if 0 <= off and off + 4 <= len(fb):
                got = int.from_bytes(fb[off:off + 4], 'little')
                if got != int(w, 16):
                    return False, words, cand, f'POOL CONSTANT at +{off:#x}: target {w}, candidate {got:#x}'
    return ta == ca, words, cand, ''


def proto_run(ctx):
    if not ctx['base'].get('match'): return {'result': 'skip', 'note': 'start C does not match yet'}
    same, words, cand, msg = check(ctx['name'], ctx['src'], ctx['profile'])
    if same is None: return {'result': 'skip', 'note': msg[:200]}
    if same: return {'result': 'ok', 'diffs': 0, 'profile': ctx['profile'], 'note': 'pool identical'}
    return {'result': 'fail', 'diffs': 0, 'profile': ctx['profile'], 'note': msg or f'POOL DIFFERS target {words} cand {cand}'[:200]}


if __name__ == '__main__':
    name, path = sys.argv[1], sys.argv[2]
    prof = sys.argv[3] if len(sys.argv) > 3 else '2.0/sp1p5'
    same, words, cand, msg = check(name, open(path, encoding='utf-8').read(), prof)
    if msg: print(msg); sys.exit(1)
    print('target pool :', words)
    print('cand relocs :', cand)
    print('SAME' if same else 'DIFFERENT')
