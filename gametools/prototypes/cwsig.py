"""cwsig : lire l'asm d'une fonction (octets de la ROM extraite) pour savoir ce qu'elle lit vraiment a l'entree.

Pour chaque fonction :
  - args      : registres r0-r3 lus avant d'etre ecrits sur un chemin depuis l'entree (vrais arguments) ;
  - via_call  : registres r0-r3 jamais ecrits avant un appel (bl/blx) : passes tels quels, argument probable ;
  - stack     : arguments de pile lus ([sp,#K] au-dela du cadre : 5e argument = index 0) ;
  - literals  : mots du pool de litteraux (adresses de donnees, constantes) ;
  - writes_r0 : la fonction ecrit-elle r0 avant chaque retour (necessaire, pas suffisant, pour rendre une valeur) ;
et pour un appelant (adresse de retour lr) : `caller_uses_r0` dit si l'appelant lit r0 apres l'appel
(sinon la fonction est void pour lui).

Analyse : graphe d'instructions depuis l'entree, ensemble "ecrit a coup sur" = intersection sur les chemins.
Une ecriture conditionnelle (moveq...) ne compte pas comme sure. Approximation volontairement prudente.

  cwsig.py <jeu> NAME...        -> JSON (utilise par hom_callwatch.py)
"""
import json, os, re, subprocess, sys
from functools import lru_cache

OBJDUMP = r"C:\Program Files (x86)\Arm GNU Toolchain arm-none-eabi\14.2 rel1\bin\arm-none-eabi-objdump.exe"
REGS = {f"r{i}": i for i in range(13)}
REGS.update({"sb": 9, "sl": 10, "fp": 11, "ip": 12, "sp": 13, "lr": 14, "pc": 15})
COND = ("eq", "ne", "cs", "hs", "cc", "lo", "mi", "pl", "vs", "vc", "hi", "ls", "ge", "lt", "gt", "le")
LINE = re.compile(r"^\s*([0-9a-f]+):\s+([0-9a-f]{4,8})(?: ([0-9a-f]{4}))?\s+(\S+)\s*(.*)$")


def regs_in(text):
    """registres cites dans un texte d'operandes, listes {r4-r7} comprises"""
    out = set()
    for a, b in re.findall(r"\b(r\d+|sb|sl|fp|ip|sp|lr|pc)\s*-\s*(r\d+)\b", text):
        out |= set(range(REGS[a], REGS[b] + 1))
    for r in re.findall(r"\b(r1[0-5]|r\d|sb|sl|fp|ip|sp|lr|pc)\b", text):
        out.add(REGS[r])
    return out


def split_ops(ops):
    ops = ops.split("@")[0].split(";")[0].strip()
    parts, depth, cur = [], 0, ""
    for c in ops:
        if c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        if c == "," and depth == 0:
            parts.append(cur.strip()); cur = ""
        else:
            cur += c
    if cur.strip():
        parts.append(cur.strip())
    return parts


def base_mn(mn):
    """mnemonique sans condition ni suffixe s : ('ldr', cond?)"""
    mn = mn.split(".")[0]
    for c in COND:
        for stem in ("ldm", "stm", "push", "pop", "b", "bl", "blx", "bx", "ldr", "str", "mov", "mvn", "add", "sub",
                     "rsb", "and", "orr", "eor", "bic", "cmp", "cmn", "tst", "teq", "mul", "mla", "adc", "sbc",
                     "rsc", "lsl", "lsr", "asr", "ror", "smull", "umull", "smlal", "umlal", "clz", "swi", "svc",
                     "mrs", "msr", "mcr", "mrc", "neg"):
            if mn.startswith(stem + c):
                return stem + mn[len(stem) + 2:], True
    return mn, False


OPP = {"eq": "ne", "ne": "eq", "cs": "cc", "cc": "cs", "hs": "lo", "lo": "hs", "mi": "pl", "pl": "mi", "vs": "vc",
       "vc": "vs", "hi": "ls", "ls": "hi", "ge": "lt", "lt": "ge", "gt": "le", "le": "gt"}


def cond_of(mn):
    m = mn.split(".")[0]
    for c in COND:
        if c in m[1:] and re.search(c + r"(s|b|h|sb|sh|d)?$", m):
            return c
    return None


class Insn:
    __slots__ = ("addr", "size", "mn", "ops", "cond", "uses", "defs", "kind", "target", "word")


def decode(addr, word, mn, ops, thumb):
    i = Insn()
    i.addr, i.word, i.mn, i.ops = addr, word, mn, ops
    i.size = 2 if thumb and len(word) == 4 else 4
    m, cond = base_mn(mn)
    i.cond = cond
    i.kind, i.target = "op", None
    p = split_ops(ops)
    uses, defs = set(), set()
    stem = re.sub(r"(s|ia|ib|da|db|fd|ed|fa|ea|b|h|sb|sh|d|t)*$", "", m) if not m.startswith(("bl", "bx", "b")) else m
    if m.startswith(("push", "stmdb", "stm")) or m.startswith("str"):
        uses = regs_in(ops)
        if m.startswith(("str",)) and "!" in ops or "]," in ops:
            defs |= regs_in(p[1]) if len(p) > 1 else set()
        if m.startswith("push") or (m.startswith("stm") and "!" in ops):
            defs.add(13)
        if m.startswith("str"):
            i.kind = "store"
    elif m.startswith(("pop", "ldm")):
        lst = regs_in(ops[ops.find("{"):]) if "{" in ops else set()
        defs = set(lst)
        if m.startswith("ldm"):
            uses = regs_in(p[0])
        if m.startswith("pop") or "!" in ops:
            defs.add(13)
        if 15 in lst:
            i.kind = "ret"
    elif m.startswith("ldr"):
        defs = regs_in(p[0])
        if m.startswith("ldrd") and defs:
            defs.add(min(defs) + 1)
        rest = ",".join(p[1:])
        uses = regs_in(rest)
        if "!" in ops or "]," in ops:
            defs |= regs_in(p[1])
        if 15 in defs:
            i.kind = "jump"
        if "[pc" in rest:
            i.kind = "lit"
    elif m in ("bl", "blx") or (m.startswith("bl") and not m.startswith("bls") and not m.startswith("blt")
                                and not m.startswith("ble") and not m.startswith("bic")):
        i.kind = "call"
        defs = {0, 1, 2, 3, 12, 14}
        if p and re.match(r"r\d|ip|lr", p[0]):
            uses = regs_in(p[0])
        elif p:
            try: i.target = int(p[0].split()[0], 16)
            except ValueError: pass
    elif m == "bx":
        uses = regs_in(ops)
        i.kind = "ret" if "lr" in ops else "jump"
    elif m == "b" or (m.startswith("b") and m[1:] in COND):
        i.kind = "branch"
        try: i.target = int(p[0].split()[0], 16)
        except (ValueError, IndexError): i.kind = "jump"
    elif m.startswith(("cmp", "cmn", "tst", "teq")):
        uses = regs_in(ops)
    elif m.startswith(("swi", "svc")):
        uses, defs = {0, 1, 2, 3}, {0, 1, 2, 3}
    elif m.startswith(("smull", "umull", "smlal", "umlal")):
        defs = regs_in(p[0]) | regs_in(p[1])
        uses = regs_in(",".join(p[2:])) | (defs if "mla" in m else set())
    elif m.startswith(("mcr", "msr")):
        uses = regs_in(ops)
    elif m.startswith(("mrc", "mrs")):
        defs = regs_in(p[2] if m.startswith("mrc") and len(p) > 2 else p[0])
    elif m.startswith("mla"):
        defs = regs_in(p[0]); uses = regs_in(",".join(p[1:]))
    elif p:
        defs = regs_in(p[0])
        uses = regs_in(",".join(p[1:]))
        if len(p) == 2 and m.startswith(("add", "sub", "and", "orr", "eor", "bic", "lsl", "lsr", "asr", "ror",
                                         "adc", "sbc", "mul")) and thumb:
            uses |= defs  # thumb 2 operandes : rd = rd op rm
        if 15 in defs:
            i.kind = "jump"  # mov pc / add pc (table de sauts)
            if p[0] == "pc" and "lr" in ops and m.startswith("mov"):
                i.kind = "ret"
    i.uses, i.defs = uses - {15}, defs
    return i


@lru_cache(None)
def disasm(binpath, base, thumb):
    """tout le module d'un coup, mis en cache : {adresse: Insn}"""
    args = [OBJDUMP, "-D", "-b", "binary", "-marm", f"--adjust-vma=0x{base:x}"]
    if thumb:
        args.append("-Mforce-thumb")
    txt = subprocess.run(args + [binpath], capture_output=True, text=True).stdout
    out = {}
    for ln in txt.splitlines():
        m = LINE.match(ln)
        if m:
            a = int(m.group(1), 16)
            out[a] = decode(a, m.group(2) + (m.group(3) or ""), m.group(4), m.group(5), thumb)
    return out


def analyse(code, entry, size, literal_word):
    """dataflow sur la fonction [entry, entry+size)"""
    end = entry + size
    must = {}  # adresse -> registres ecrits a coup sur (avant l'instruction)
    soff = {}  # adresse -> decalage de sp depuis l'entree
    args, via_call, stack, lits = set(), set(), set(), {}
    writes_r0 = True
    work = [(entry, frozenset(), 0)]
    seen_ret = False
    while work:
        a, d, off = work.pop()
        if a in must:
            nd = must[a] & d
            if nd == must[a]:
                continue
            d = nd
        if a not in code or not (entry <= a < end):
            continue
        must[a] = d
        soff.setdefault(a, off)
        i = code[a]
        saves = i.mn.startswith(("push", "stmdb", "stmfd")) and "sp!" in i.ops or i.mn.startswith("push")
        rd = set(i.uses)
        if i.cond:  # andne r3,... ; orrne ip,ip,r3 : lu sous la meme condition que l'ecriture
            c = cond_of(i.mn)
            for back in (1, 2, 3):
                j = code.get(a - back * i.size)
                if not j or j.kind in ("call", "branch"):
                    break
                if j.cond and cond_of(j.mn) == c:
                    rd -= j.defs
        for r in (set() if saves else rd) & {0, 1, 2, 3}:
            if r not in d:
                args.add(r)
        if i.kind == "call":
            for r in {0, 1, 2, 3} - d:
                via_call.add(r)
        # pile : sp vu depuis l'entree
        mm = re.search(r"\[sp(?:,\s*#(-?\d+))?\]", i.ops)
        if mm and i.mn.startswith("ldr"):
            k = off + int(mm.group(1) or 0)
            if k >= 0:
                stack.add(k // 4)
        if i.kind == "lit":
            mm = re.search(r";\s*\(?0x([0-9a-f]+)|@\s*\(?0x([0-9a-f]+)", i.ops)
            # objdump binaire ne resout pas : calcul a la main
            pl = re.search(r"\[pc,\s*#(-?\d+)\]", i.ops)
            if pl:
                la = (a + (4 if i.size == 2 else 8) + int(pl.group(1))) & ~3
                w = literal_word(la)
                if w is not None:
                    lits[la] = w
        noff = off
        if i.cond:
            pass  # chemin ou la condition est fausse : sp inchange
        elif i.mn.startswith("push") or (i.mn.startswith("stmdb") and "sp!" in i.ops):
            noff -= 4 * len(regs_in(i.ops[i.ops.find("{"):]))
        elif re.match(r"(sub|add)s?$", base_mn(i.mn)[0]) and re.match(r"\s*sp,\s*sp,\s*#", i.ops):
            n = int(re.search(r"#(-?\d+)", i.ops).group(1))
            noff += -n if base_mn(i.mn)[0].startswith("sub") else n
        nd = d if i.cond else d | i.defs
        if i.cond:  # moveq rX / movne rX : les deux branches ecrivent rX -> ecrit a coup sur
            c = cond_of(i.mn)
            for back in (1, 2, 3):
                j = code.get(a - back * i.size)
                if not j or (j.mn.rstrip(".w").endswith("s") and not j.cond) or j.kind in ("call", "branch"):
                    break
                if j.cond and cond_of(j.mn) == OPP.get(c):
                    nd = d | (i.defs & j.defs)
                    break
        if i.kind == "ret":
            seen_ret = True
            if 0 not in d and not (0 in i.defs):
                writes_r0 = False
            if not i.cond:
                continue
        if i.kind == "jump" and not i.cond:
            continue
        if i.kind == "branch":
            if i.target is not None:
                work.append((i.target, frozenset(nd), noff))
            if not i.cond:
                continue
        work.append((a + i.size, frozenset(nd), noff))
    return {"args": sorted(args), "via_call": sorted(via_call - args), "stack": sorted(stack),
            "literals": {f"{k:08x}": f"{v:08x}" for k, v in sorted(lits.items())},
            "writes_r0": writes_r0 and seen_ret}


def caller_uses_r0(code, ret_addr, limit=40):
    """apres l'appel, l'appelant lit-il r0 avant de l'ecrire ? (lecture en ligne droite, suit les b)"""
    a, n, seen = ret_addr, 0, set()
    while n < limit and a in code and a not in seen:
        seen.add(a)
        i = code[a]
        if 0 in i.uses:
            return True
        if 0 in i.defs and not i.cond or i.kind in ("call", "ret"):
            return False if i.kind != "ret" else None  # un enrobeur qui rend r0 tel quel : on ne sait pas
        if i.kind == "branch" and not i.cond and i.target:
            a = i.target
        else:
            a += i.size
        n += 1
    return None


# ---------------------------------------------------------------- modules du jeu

class Game:
    def __init__(self, game):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from hom_scenario import load_overlays
        self.cfg = os.path.join(game, "config", "eu", "arm9")
        ext = os.path.join(game, "extract", "eu")
        self.mods = {"main": (os.path.join(ext, "arm9", "arm9.bin"), 0x02000000),
                     "itcm": (os.path.join(ext, "arm9", "itcm.bin"), 0x01FF8000)}
        self.ovs = {o["id"]: o for o in load_overlays(os.path.join(ext, "arm9_overlays", "overlays.yaml"))}
        for i, o in self.ovs.items():
            self.mods[f"ov{i:03d}"] = (os.path.join(ext, "arm9_overlays", f"ov{i:03d}.bin"), o["base"])
        self.data = {m: open(p, "rb").read() for m, (p, _) in self.mods.items()}
        self._syms = None

    def symfile(self, mod):
        return os.path.join(self.cfg, "symbols.txt" if mod == "main" else
                            os.path.join("itcm", "symbols.txt") if mod == "itcm" else
                            os.path.join("overlays", mod, "symbols.txt"))

    def symbols(self):
        """{module: [(adresse, taille, nom, genre)]} trie ; taille = jusqu'au suivant si absente"""
        if self._syms is None:
            self._syms = {}
            for mod in self.mods:
                f = self.symfile(mod)
                if not os.path.exists(f):
                    continue
                lst = []
                for m in re.finditer(r"^(\S+) kind:(\w+)(?:\(([^)]*)\))? addr:0x([0-9a-f]+)", open(f, encoding="utf-8").read(), re.M):
                    sz = re.search(r"size=0x([0-9a-f]+)", m.group(3) or "")
                    lst.append([int(m.group(4), 16), int(sz.group(1), 16) if sz else None, m.group(1), m.group(2),
                                "thumb" in (m.group(3) or "")])
                lst.sort()
                for k, s in enumerate(lst):
                    if s[1] is None:
                        s[1] = (lst[k + 1][0] - s[0]) if k + 1 < len(lst) else 4
                self._syms[mod] = lst
        return self._syms

    def module_of(self, addr, prefer=()):
        """module qui contient addr ; overlays charges (prefer) d'abord"""
        cands = []
        for mod, (p, base) in self.mods.items():
            if base <= addr < base + len(self.data[mod]) + (self.ovs[int(mod[2:])].get("bss", 0) if mod.startswith("ov") else 0x40000):
                cands.append(mod)
        for m in cands:
            if m.startswith("ov") and int(m[2:]) in prefer:
                return m
        nov = [m for m in cands if not m.startswith("ov")]
        return (nov or cands or [None])[0]

    def symbolize(self, addr, prefer=()):
        order = [f"ov{i:03d}" for i in prefer] + ["main", "itcm"]
        if not (0x02000000 <= addr < 0x02400000 or 0x01FF8000 <= addr < 0x02000000):
            return None
        for mod in order:
            r = self._sym_in(mod, addr)
            if r:
                return r
        if not prefer:  # sans overlay connu : seulement si un seul overlay a un symbole ici
            hits = {r for m in self.symbols() if m.startswith("ov") for r in [self._sym_in(m, addr)] if r}
            if len(hits) == 1:
                return hits.pop()
        return None

    def _sym_in(self, mod, addr):
        lst = self.symbols().get(mod, [])
        lo, hi = 0, len(lst)
        while lo < hi:
            mid = (lo + hi) // 2
            if lst[mid][0] <= addr:
                lo = mid + 1
            else:
                hi = mid
        if lo and lst[lo - 1][0] <= addr < lst[lo - 1][0] + max(lst[lo - 1][1], 1):
            s = lst[lo - 1]
            return s[2] + (f"+0x{addr - s[0]:x}" if addr != s[0] else "")
        return None

    def word(self, addr, mod):
        p, base = self.mods[mod]
        o = addr - base
        d = self.data[mod]
        return int.from_bytes(d[o:o + 4], "little") if 0 <= o <= len(d) - 4 else None

    def func(self, name):
        for mod, lst in self.symbols().items():
            for a, sz, n, kind, thumb in lst:
                if n == name and kind == "function":
                    return mod, a, sz, thumb
        return None

    def code(self, mod, thumb):
        p, base = self.mods[mod]
        return disasm(p, base, thumb)

    def sig(self, name):
        f = self.func(name)
        if not f:
            return None
        mod, a, sz, thumb = f
        r = analyse(self.code(mod, thumb), a, sz, lambda la: self.word(la, mod))
        r.update({"name": name, "module": mod, "addr": f"{a:08x}", "size": sz, "thumb": thumb})
        r["literal_syms"] = {k: self.symbolize(int(v, 16), prefer=(int(mod[2:]),) if mod.startswith("ov") else ())
                             for k, v in r["literals"].items()}
        return r

    def caller_r0(self, ret, prefer=()):
        mod = self.module_of(ret, prefer)
        if not mod:
            return None
        for thumb in (False,):
            res = caller_uses_r0(self.code(mod, thumb), ret & ~1)
            if res is not None:
                return res
        return None


if __name__ == "__main__":
    g = Game(sys.argv[1])
    for n in sys.argv[2:]:
        print(json.dumps(g.sig(n)))
