"""equiv.py - idea 3: is a non-matching C at least the SAME PROGRAM? Run target and candidate in unicorn (2026-11-28).

    cd projets/<game>
    python <sonnet>/equiv.py NAME FILE.c [--profile P] [--trials 24]      # EQUIVALENT / DIFFERENT + first divergence
    python <sonnet>/equiv.py --batch DIR [-n 100]                          # every DIR/NAME.c -> build/sonnet/equiv/
    python <sonnet>/equiv.py --selftest [-n 40]                            # matched functions must come out EQUIVALENT

Both versions run on the same machine state: main RAM with the game's arm9 binary (+ the overlay of the function),
random arguments (pointers into a random heap, small integers, the same per trial), a random stack. Every call
(`bl`, `blx`, tail `b` to another function) is stubbed: the callee (relocs.txt for the target, the object's
relocations for the candidate, both named by symbol) and r0-r3 are logged and r0/r1 get a value hashed from
(callee, arguments, call number), so the two runs stay in step as long as they do the same thing. Compared per
trial: the call log, every non-stack memory write (final value per byte), r0/r1 at return.
EQUIVALENT means: same behaviour on all trials, not a proof. Then the C is right and only the codegen differs
(-> linediff, flagsweep, permuters); DIFFERENT says where the logic is wrong (call k args, store at heap+off).
Thumb functions are skipped (prototype). The candidate's literal pool is relocated to the target's real symbol
addresses (symbols.txt), so global loads read the same bytes.
"""
import argparse
import hashlib
import json
import random
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_UNMAPPED  # noqa: E402
from unicorn import UC_PROT_ALL  # noqa: E402
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,  # noqa: E402
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R4, UC_ARM_REG_R12)

RAM = 0x02000000
RAM_SIZE = 0x00800000          # 0x02000000-0x02800000 (main RAM + mirrors used by DSi games)
DTCM = 0x027E0000
CAND = 0x0A000000              # candidate code
HEAP = 0x0B000000
HEAP_SIZE = 0x40000
STACK = 0x0C000000
STACK_SIZE = 0x20000
MAGIC = 0x0D000000             # return address of the run
ITCM_LO, ITCM_SIZE = 0x01FF8000, 0x8000
MAXINS = 300000
ARGREGS = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]


def mix(*xs) -> int:
    return int.from_bytes(hashlib.sha1(repr(xs).encode()).digest()[:4], "little")


class Image:
    """main RAM bytes + overlay, built once per module."""

    def __init__(self):
        import probe_compiler as pc
        w = common.wb()
        self.parts = []
        main_bin, main_base = w._MAIN_STATE[2], w._MAIN_STATE[3]
        if main_bin and Path(main_bin).exists():
            self.parts.append((main_base, Path(main_bin).read_bytes()))
        if pc.ARM9_BIN != main_bin and Path(pc.ARM9_BIN).exists():
            self.parts.append((pc.ARM9_BASE, Path(pc.ARM9_BIN).read_bytes()))


_GLOBAL = None


def global_symbols() -> dict:
    """symbols of main, dtcm and itcm (a candidate in an overlay loads them too)."""
    global _GLOBAL
    if _GLOBAL is None:
        import re
        import project
        _GLOBAL = {}
        arm9 = project.ARM9 if hasattr(project, "ARM9") else project.SYMBOLS.parent
        for p in [arm9 / "symbols.txt", arm9 / "dtcm" / "symbols.txt", arm9 / "itcm" / "symbols.txt"]:
            if p.exists():
                for m in re.finditer(r"^(\S+) kind:\S+ addr:0x([0-9a-f]+)", p.read_text(encoding="utf-8", errors="replace"), re.M):
                    _GLOBAL.setdefault(m.group(1), int(m.group(2), 16))
    return _GLOBAL


def symbol_addr(name: str) -> int | None:
    w = common.wb()
    base, _, add = name.partition("+")
    s = w.find(base)
    if s is not None:
        a = s["addr"]
    elif base in global_symbols():
        a = global_symbols()[base]
    else:
        return None
    return a + (int(add.replace("0x-", "-0x"), 16) if add else 0)


def candidate_code(src: str, name: str, profile: str):
    """(code bytes relocated for CAND, {offset: callee name} of its calls) or (None, error)."""
    w = common.wb()
    objbytes, msg, obj, tmp = w.compile_one(src, profile)
    try:
        if objbytes is None:
            return None, msg[-600:]
        d = objbytes
        secs = w.elf_sections(d)
        syms = w.elf_symbols(d, secs)
        rel = w.elf_relocs(d, secs, syms)
        me = next((s for s in syms if s["name"] == name and s["type"] == 2), None)
        if me is None:
            return None, "function not in object"
        sec = secs[me["shndx"]]
        code = bytearray(d[sec["off"] + me["value"]: sec["off"] + me["value"] + me["size"]])
        relmap = rel.get(me["shndx"], {})
        # reloc types are not kept by elf_relocs: tell calls from data words by the instruction itself
        calls = {}
        for off, sym in relmap.items():
            o = off - me["value"]
            if not (0 <= o < len(code)):
                continue
            word = struct.unpack_from("<I", code, o)[0]
            if (word & 0x0E000000) == 0x0A000000:  # b / bl (any condition) / blx imm
                nm = sym.partition("+")[0]
                ad = symbol_addr(nm)
                calls[o] = f"0x{ad:08x}" if ad is not None else nm
            else:  # a pool word: the symbol's real address + the addend already in the word (REL)
                a = symbol_addr(sym)
                if a is None:
                    a = 0x0E000000 + (mix(sym) & 0xFFF0)  # unknown symbol: a fixed fake address, same in a rerun
                struct.pack_into("<I", code, o, (a + word) & 0xFFFFFFFF if "+" not in sym else a)
        return (bytes(code), calls), None
    finally:
        tmp.cleanup()


def target_calls(f: dict) -> dict:
    w = common.wb()
    out = {}
    for frm, kind, to, mod in w.relocs_in(f["addr"], f["addr"] + f["size"]):
        if kind.startswith(("arm_call", "arm_branch", "thumb_call")):
            out[frm - f["addr"]] = f"0x{to:08x}"
    return out


def run_once(img: Image, code: bytes, base: int, calls: dict, seed: int, fsize: int):
    rnd = random.Random(seed)
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(RAM, RAM_SIZE, UC_PROT_ALL)
    mu.mem_map(ITCM_LO, ITCM_SIZE, UC_PROT_ALL)
    for b, data in img.parts:
        if RAM <= b < RAM + RAM_SIZE:
            mu.mem_write(b, data[:RAM + RAM_SIZE - b])
        elif ITCM_LO <= b < ITCM_LO + ITCM_SIZE:
            mu.mem_write(b, data[:ITCM_LO + ITCM_SIZE - b])
    if base == CAND:
        mu.mem_map(CAND, 0x10000, UC_PROT_ALL)
        mu.mem_write(CAND, code)
    heap = bytearray()
    for _ in range(HEAP_SIZE // 4):  # half pointers into the heap, half small values
        v = HEAP + (rnd.randrange(HEAP_SIZE // 2) & ~3) if rnd.random() < 0.4 else rnd.choice(
            [0, 1, 2, 3, 0xFF, rnd.randrange(256), rnd.randrange(1 << 16), rnd.getrandbits(32)])
        heap += struct.pack("<I", v)
    mu.mem_map(HEAP, HEAP_SIZE, UC_PROT_ALL)
    mu.mem_write(HEAP, bytes(heap))
    mu.mem_map(STACK, STACK_SIZE, UC_PROT_ALL)
    mu.mem_write(STACK, bytes(heap[:STACK_SIZE]))
    mu.mem_map(MAGIC, 0x1000, UC_PROT_ALL)
    sp = STACK + STACK_SIZE // 2
    for r in ARGREGS:
        mu.reg_write(r, HEAP + (rnd.randrange(HEAP_SIZE // 4) & ~3) if rnd.random() < 0.6 else rnd.choice([0, 1, 5, rnd.getrandbits(16)]))
    mu.reg_write(UC_ARM_REG_SP, sp)
    mu.reg_write(UC_ARM_REG_LR, MAGIC)
    log = {"calls": [], "writes": {}, "ins": 0, "fault": None}
    end = base + fsize

    def on_code(uc, addr, size, _):
        log["ins"] += 1
        if log["ins"] > MAXINS:
            log["fault"] = "too many instructions (loop?)"
            uc.emu_stop()
            return
        if not (base <= addr < end):
            return
        o = addr - base
        if o in calls:
            word = struct.unpack("<I", uc.mem_read(addr, 4))[0]
            cond = word >> 28
            if cond != 0xE and cond != 0xF and not cond_passes(uc, cond):
                return
            is_link = bool(word & 0x01000000) or cond == 0xF
            args = tuple(uc.reg_read(r) for r in ARGREGS)
            k = len(log["calls"])
            log["calls"].append((calls[o], *[norm_val(x) for x in args]))
            uc.reg_write(UC_ARM_REG_R0, mix(calls[o], args, k) & 0xFFFF)
            uc.reg_write(UC_ARM_REG_R1, mix(calls[o], args, k, 1) & 0xFFFF)
            uc.reg_write(UC_ARM_REG_R2, 0)
            uc.reg_write(UC_ARM_REG_R3, 0)
            uc.reg_write(UC_ARM_REG_R12, 0)
            uc.reg_write(UC_ARM_REG_PC, addr + 4 if is_link else uc.reg_read(UC_ARM_REG_LR))

    def on_write(uc, access, addr, size, value, _):
        if STACK <= addr < STACK + STACK_SIZE:
            return
        for i in range(size):
            log["writes"][addr + i] = (value >> (8 * i)) & 0xFF

    def on_unmapped(uc, access, addr, size, value, _):
        page = addr & ~0xFFF
        try:
            uc.mem_map(page, 0x1000, UC_PROT_ALL)
        except UcError:
            return False
        log.setdefault("unmapped", set()).add(page)
        return True

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.hook_add(UC_HOOK_MEM_WRITE, on_write)
    mu.hook_add(UC_HOOK_MEM_UNMAPPED, on_unmapped)
    try:
        mu.emu_start(base, MAGIC)
    except UcError as e:
        log["fault"] = f"{e} at pc=0x{mu.reg_read(UC_ARM_REG_PC):08x}"
    log["ret"] = (mu.reg_read(UC_ARM_REG_R0), mu.reg_read(UC_ARM_REG_R1))
    log["callee_saved"] = tuple(mu.reg_read(UC_ARM_REG_R4 + i) for i in range(7))
    log.pop("unmapped", None)
    return log


def norm_val(x):
    """a stack address depends on the frame layout, not on the logic: all stack pointers compare equal (what they
    point to is compared through the callee's stub only, a known blind spot)."""
    if STACK <= x < STACK + STACK_SIZE:
        return "STACK"
    if CAND <= x < CAND + 0x10000:
        return "CODE"
    return x


def cond_passes(uc, cond):
    from unicorn.arm_const import UC_ARM_REG_CPSR
    c = uc.reg_read(UC_ARM_REG_CPSR)
    n, z, cf, v = (c >> 31) & 1, (c >> 30) & 1, (c >> 29) & 1, (c >> 28) & 1
    return [z, not z, cf, not cf, n, not n, v, not v, cf and not z, (not cf) or z, n == v, n != v,
            (not z) and n == v, z or n != v][cond]


def compare(t, c, ret_void):
    if t["fault"] != c["fault"] and (t["fault"] or c["fault"]):
        return f"fault: target {t['fault']} / candidate {c['fault']}"
    for k, (a, b) in enumerate(zip(t["calls"], c["calls"])):
        if a != b:
            what = "callee" if a[0] != b[0] else "args " + ", ".join(
                f"r{i} {x if isinstance(x, str) else hex(x)} vs {y if isinstance(y, str) else hex(y)}" for i, (x, y) in enumerate(zip(a[1:], b[1:])) if x != y)
            return f"call #{k}: target {a[0]} / candidate {b[0]}: {what}"
    if len(t["calls"]) != len(c["calls"]):
        return f"{len(t['calls'])} calls in the target, {len(c['calls'])} in the candidate"
    if t["writes"] != c["writes"]:
        keys = sorted(set(t["writes"]) ^ set(c["writes"]) | {k for k in t["writes"] if k in c["writes"] and t["writes"][k] != c["writes"][k]})
        a = keys[0]
        where = f"heap+0x{a - HEAP:x}" if HEAP <= a < HEAP + HEAP_SIZE else f"0x{a:08x}"
        return f"memory: {len(keys)} bytes differ, first at {where} (target {t['writes'].get(a)}, candidate {c['writes'].get(a)})"
    if not ret_void and t["ret"][0] != c["ret"][0]:
        return f"return r0 0x{t['ret'][0]:x} vs 0x{c['ret'][0]:x}"
    if t["callee_saved"] != c["callee_saved"]:
        return "callee-saved registers not restored the same way"
    return None


_IMG = {}


def check(name: str, src: str, profile: str | None = None, trials: int = 24, force: bool = False) -> dict:
    w = common.wb()
    mod = common.module_of(name)
    import probe_compiler as pc
    f = w.function(name)
    if f["mode"] == "thumb":
        return {"verdict": "skip", "why": "thumb"}
    if profile is None:
        j = w.judge(name, src)
        if not j or j["status"] in ("compile", "refused"):
            return {"verdict": "compile", "why": (j or {}).get("errors", "")[-400:]}
        if j["match"] and not force:
            return {"verdict": "MATCH"}
        profile = j["profile"]
    cc, err = candidate_code(src, name, profile)
    if cc is None:
        return {"verdict": "compile", "why": err}
    code, ccalls = cc
    if mod not in _IMG:
        _IMG[mod] = Image()
    img = _IMG[mod]
    tcalls = target_calls(f)
    tcode = pc.target_bytes(f["addr"], f["size"])
    import re as _re
    ret_void = bool(_re.search(rf"\bvoid\s+{_re.escape(name)}\s*\(", src))
    diffs = []
    for t in range(trials):
        lt = run_once(img, tcode, f["addr"], tcalls, 1000 + t, f["size"])
        lc = run_once(img, code, CAND, ccalls, 1000 + t, len(code))
        why = compare(lt, lc, ret_void)
        if why:
            diffs.append((t, why))
            if len(diffs) >= 3:
                break
    if diffs:
        return {"verdict": "DIFFERENT", "profile": profile, "first": diffs[0][1], "trials": len(diffs), "all": diffs}
    return {"verdict": "EQUIVALENT", "profile": profile, "trials": trials}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?")
    ap.add_argument("file", nargs="?")
    ap.add_argument("--profile")
    ap.add_argument("--trials", type=int, default=24)
    ap.add_argument("--batch")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("-n", type=int, default=100)
    a = ap.parse_args()
    if a.selftest:  # matched functions: their own C must be EQUIVALENT to the ROM (validates the harness)
        import distill
        w = common.wb()
        funcs = list(distill.matched_functions().items())
        random.Random(7).shuffle(funcs)
        tally, neg = {}, {}
        for n, body in funcs[:a.n]:
            try:
                common.module_of(n)
                f = w.function(n)
                file = w.covered(f["addr"])
                if not file:
                    continue
                src = (common.game_dir() / file).read_text(encoding="utf-8", errors="replace")
                prof = src.split("*/")[0].split("compiler:")[-1].strip() if src.startswith("/* compiler:") else None
                r = check(n, src, prof, 8, force=True)
            except (Exception, SystemExit) as e:  # noqa: BLE001
                r = {"verdict": "error", "why": str(e)[:160]}
            tally[r["verdict"]] = tally.get(r["verdict"], 0) + 1
            if r["verdict"] not in ("EQUIVALENT", "skip"):
                print(n, r.get("verdict"), r.get("first") or r.get("why"), flush=True)
            if r["verdict"] == "EQUIVALENT":  # negative test: one constant of the body + 1 must be DIFFERENT
                import re as _re
                sp = common.func_span(src, n)
                L = src.splitlines()
                for i in range(sp[0], sp[1]):
                    m = _re.search(r"(?<![\w.])([1-9]\d*)(?![\w.])", L[i])
                    if m and "[" not in L[i] and "case" not in L[i]:
                        L[i] = L[i][:m.start()] + str(int(m.group(1)) + 1) + L[i][m.end():]
                        r2 = check(n, "\n".join(L) + "\n", r["profile"], 8, force=True)
                        neg[r2["verdict"]] = neg.get(r2["verdict"], 0) + 1
                        break
        print("selftest (own C):", tally)
        print("negative (constant + 1, should be DIFFERENT):", neg)
        return
    if a.batch:
        outd = common.out_dir("equiv")
        res = {}
        for p in sorted(Path(a.batch).glob("*.c"))[:a.n]:
            try:
                r = check(p.stem, p.read_text(encoding="utf-8", errors="replace"), a.profile, a.trials)
            except (Exception, SystemExit) as e:  # noqa: BLE001
                r = {"verdict": "error", "why": str(e)[:200]}
            res[p.stem] = r
            print(p.stem, r["verdict"], r.get("first", r.get("why", "")), flush=True)
            common.jdump(outd / "results.json", res)
        tally = {}
        for r in res.values():
            tally[r["verdict"]] = tally.get(r["verdict"], 0) + 1
        print(tally)
        return
    print(json.dumps(check(a.name, Path(a.file).read_text(encoding="utf-8", errors="replace"), a.profile, a.trials), indent=1))


if __name__ == "__main__":
    main()
