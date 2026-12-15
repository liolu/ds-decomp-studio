"""hom_callwatch : pendant un scenario de Heroes of Mana (EU) dans melonDS, noter chaque appel des fonctions
pas encore matchees : qui l'appelle, avec quels arguments, ce qu'elle rend, et la memoire pointee.

Comment : meme pilotage que hom_scenario.py (ecran titre, New Game, SetUpSenarioScript(1) remplace par N).
Un point d'arret GDB est pose sur l'entree de chaque fonction cible. A chaque arret :
  - on verifie les 8 premiers octets au PC (plusieurs overlays partagent les memes adresses) ;
  - on note r0-r3, sp, lr, 4 mots de pile (arguments 5+), et 0x80 octets derriere chaque registre
    qui pointe en RAM (structures) ;
  - un point d'arret provisoire sur lr donne la valeur de retour (meme sp = meme appel).
Au plus --samples exemples notes et --cap appels comptes par fonction ; ensuite son point d'arret est retire
(sinon les fonctions appelees a chaque image ralentiraient tout).

Cibles : les fonctions < 100 % de build/eu/report.json (ou --funcs nom1,nom2), adresses lues dans config/eu.

Depuis 2026-12-15 : cwsig.py lit l'asm de chaque cible (vrais arguments, pile, donnees du pool) ; on relit la
memoire des vrais arguments pointeurs et des donnees du pool avant ET apres l'appel (champs ecrits) ; cwnotes.py
ecrit le rapport et une note par fonction dans <jeu>/build/hunt/callwatch/notes/NAME.json (hunt.py show l'affiche).

  hom_callwatch.py <jeu> <melonDS.exe> <sortie> 13 18 50 [--secs 60] [--samples 6] [--cap 300] [--funcs a,b]
  -> <sortie>/callwatch.json + <sortie>/callwatch.md + notes
"""
import argparse, json, os, re, struct, sys, time, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hom_scenario import Rsp, SCEN, find_window, tap, prepare_melon, kill, load_overlays, loaded  # noqa: E402
import subprocess  # noqa: E402

SYM = re.compile(r"^(\S+) kind:function\((arm|thumb)[^)]*size=0x([0-9a-f]+)\) addr:0x([0-9a-f]+)", re.M)


def ram(v):
    return 0x02000000 <= v < 0x02400000 or 0x027E0000 <= v < 0x027E4000 or 0x01FF8000 <= v < 0x02000000


# ---------------------------------------------------------------- cibles

def globals_of(G, sig):
    """donnees RAM citees dans le pool de la fonction : [(nom, adresse, taille)] (au plus 6, 0x100 o chacune)"""
    mod = sig["module"]
    out = {}
    for v in sig["literals"].values():
        v = int(v, 16)
        if not ram(v):
            continue
        for m in ([mod] if mod.startswith("ov") else []) + ["main", "itcm"]:
            for a, sz, name, kind, _ in G.symbols().get(m, []):
                if a <= v < a + max(sz, 1) and kind != "function":
                    out[name] = (name, a, min(sz, 0x100))
                    break
            else:
                continue
            break
    return sorted(out.values(), key=lambda x: x[1])[:6]


def targets(game, only=None, G=None):
    cfg = os.path.join(game, "config", "eu", "arm9")
    ext = os.path.join(game, "extract", "eu")
    mods = {"main": (os.path.join(cfg, "symbols.txt"), os.path.join(ext, "arm9", "arm9.bin"), 0x02000000),
            "itcm": (os.path.join(cfg, "itcm", "symbols.txt"), os.path.join(ext, "arm9", "itcm.bin"), 0x01FF8000)}
    ovs = {o["id"]: o for o in load_overlays(os.path.join(ext, "arm9_overlays", "overlays.yaml"))}
    for i, o in ovs.items():
        mods[f"ov{i:03d}"] = (os.path.join(cfg, "overlays", f"ov{i:03d}", "symbols.txt"), None, o["base"])
    if only is None:
        rep = json.load(open(os.path.join(game, "build", "eu", "report.json")))
        only = {f["name"] for u in rep["units"] for f in (u.get("functions") or [])
                if f.get("fuzzy_match_percent", 0) < 100}
    out = []
    for mod, (sym, binp, base) in mods.items():
        if not os.path.exists(sym):
            continue
        data = ovs[int(mod[2:])]["data"] if mod.startswith("ov") else open(binp, "rb").read()
        for m in SYM.finditer(open(sym, encoding="utf-8").read()):
            name, mode, size, addr = m.group(1), m.group(2), int(m.group(3), 16), int(m.group(4), 16)
            if name in only:
                off = addr - base
                out.append({"name": name, "module": mod, "addr": addr, "size": size, "thumb": mode == "thumb",
                            "head": data[off:off + 8].hex()})
    if G is not None:  # ce que l'asm lit vraiment (cwsig) et les donnees globales a relire avant/apres
        for f in out:
            try:
                f["sig"] = G.sig(f["name"])
                f["globals"] = globals_of(G, f["sig"])
            except Exception as e:
                f["sig"], f["globals"] = None, []
                print(f"cwsig {f['name']} : {e}", flush=True)
    return out


def regions(f, R, pile):
    """zones a relire avant/apres : memoire des vrais arguments pointeurs + donnees du pool"""
    sig = f.get("sig")
    real = sig["args"] if sig else [0, 1, 2, 3]
    out = {}
    for i in real:
        if ram(R[i]):
            out[f"*r{i}"] = (R[i] & ~3, 0x80)
    for k in (sig["stack"] if sig else []):
        w = int.from_bytes(pile[4 * k:4 * k + 4], "little") if len(pile) >= 4 * k + 4 else 0
        if ram(w):
            out[f"*pile+{4 * k:#x}"] = (w & ~3, 0x80)
    for name, a, sz in f.get("globals", []):
        out[name] = (a, (sz + 3) & ~3)
    return out


# ---------------------------------------------------------------- une partie

def bp(g, addr, thumb, on=True):
    return g.send(f"{'Z' if on else 'z'}0,{addr:x},{2 if thumb else 4}")


def watch(melon_folder, exe, ovs, n, funcs, stats, secs, samples, cap):
    by_addr = {}
    for f in funcs:
        by_addr.setdefault(f["addr"], []).append(f)
    proc = subprocess.Popen([exe, "hom.nds"], cwd=melon_folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    dog = threading.Timer(secs + 240, kill, [proc])
    dog.start()
    try:
        g = Rsp()
        g.stop()
        g.send(f"Z0,{SCEN:x},4")
        active = set()

        def arm_all():  # apres le saut au scenario : avant, les arrets ralentissent l'ecran titre et les touchers ratent
            for a, fs in by_addr.items():
                if all(stats[f["name"]]["appels"] < cap for f in fs) and bp(g, a, fs[0]["thumb"]) == "OK":
                    active.add(a)
        g.cont()
        h = None
        for _ in range(40):
            h = find_window(proc.pid)
            if h: break
            time.sleep(0.25)
        t0 = time.time()
        plan = [(4, 128, 178), (7, 128, 178), (10, 128, 178), (13, 128, 178), (16, 128, 178),
                (20, 128, 32), (23, 128, 32), (26, 128, 32), (29, 128, 32)]
        swapped, t_swap, k = False, None, 0
        pend, retkind = {}, {}  # adresse de retour -> [(sp, exemple)] ; -> thumb ?
        while True:
            now = time.time()
            if not swapped and now - t0 > 45:
                return "SetUpSenarioScript(1) jamais appele"
            if swapped and now - t_swap > secs:
                return None
            if plan and now - t0 >= plan[0][0]:
                tap(h, *plan.pop(0)[1:])
            if swapped and now - t_swap >= 8 + 4 * k:
                tap(h, 108, 168) if k % 3 == 0 else tap(h, 128, 96)
                k += 1
            r = g.recv(0.1)
            if r is None:
                continue
            regs = bytes.fromhex(g.send("g"))[:16 * 4]
            R = struct.unpack("<16I", regs)
            pc = R[15]
            if pc == SCEN and not swapped:
                if R[0] == 1:
                    g.setreg(0, n)
                    swapped, t_swap = True, time.time()
                    bp(g, SCEN, False, on=False)
                    arm_all()
                g.cont()
                continue
            # retour d'un appel note
            for ex in [e for s, e in pend.get(pc, []) if s == R[13]]:
                ex["rendu"] = f"{R[0]:08x}"
                ex["apres"] = {key: (ad, g.mem(ad, len(h) // 2).hex()) for key, (ad, h) in ex.get("avant", {}).items()}
            if pc in pend:
                left = [(s, e) for s, e in pend[pc] if s != R[13]]
                if left:
                    pend[pc] = left
                else:
                    del pend[pc]
                    if pc not in active:
                        bp(g, pc, retkind.pop(pc, False), on=False)
            if pc in by_addr and pc in active:
                head = g.mem(pc, 8).hex()
                for f in by_addr[pc]:
                    if f["head"] != head:
                        continue  # autre overlay a la meme adresse
                    st = stats[f["name"]]
                    st["appels"] += 1
                    st["scenarios"][str(n)] = st["scenarios"].get(str(n), 0) + 1
                    st["appelants"][f"{R[14] & ~1:08x}"] = st["appelants"].get(f"{R[14] & ~1:08x}", 0) + 1
                    if len(st["exemples"]) < samples and not any(e["scenario"] == n and e["r"] == [f"{x:08x}" for x in R[:4]] for e in st["exemples"]):
                        nst = max((f.get("sig") or {}).get("stack") or [3]) + 1
                        pile = g.mem(R[13], 4 * min(max(nst, 4), 8))
                        ex = {"scenario": n, "t": round(time.time() - t0, 1),
                              "r": [f"{x:08x}" for x in R[:4]], "sp": f"{R[13]:08x}", "lr": f"{R[14]:08x}",
                              "pile": pile.hex(), "avant": {}}
                        for key, (ad, sz) in regions(f, R, pile).items():
                            ex["avant"][key] = (ad, g.mem(ad, sz).hex())
                        try:
                            ex["overlays"] = loaded(g, ovs)
                        except Exception:
                            pass
                        st["exemples"].append(ex)
                        ret = R[14] & ~1
                        if ret not in pend and ret not in active:
                            retkind[ret] = bool(R[14] & 1)
                            bp(g, ret, retkind[ret])
                        pend.setdefault(ret, []).append((R[13], ex))
                    if all(stats[x["name"]]["appels"] >= cap for x in by_addr[pc]):
                        bp(g, pc, f["thumb"], on=False)
                        active.discard(pc)
            g.cont()
    finally:
        dog.cancel()
        kill(proc)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game"); ap.add_argument("melon"); ap.add_argument("out")
    ap.add_argument("scenarios", nargs="+", type=int)
    ap.add_argument("--secs", type=int, default=60)
    ap.add_argument("--samples", type=int, default=6)
    ap.add_argument("--cap", type=int, default=300)
    ap.add_argument("--funcs")
    a = ap.parse_args()
    import cwsig, cwnotes
    G = cwsig.Game(a.game)
    funcs = targets(a.game, set(a.funcs.split(",")) if a.funcs else None, G=G)
    notes_dir = os.path.join(a.game, "build", "hunt", "callwatch", "notes")
    print(f"{len(funcs)} fonctions cibles", flush=True)
    os.makedirs(a.out, exist_ok=True)
    jf = os.path.join(a.out, "callwatch.json")
    stats = json.load(open(jf)) if os.path.exists(jf) else {}
    for f in funcs:
        stats.setdefault(f["name"], {"appels": 0, "scenarios": {}, "appelants": {}, "exemples": []})
        stats[f["name"]]["cap"] = a.cap
    ovs = load_overlays(os.path.join(a.game, "extract", "eu", "arm9_overlays", "overlays.yaml"))
    folder = os.path.join(a.out, "melon")
    exe = prepare_melon(a.melon, folder, os.path.join(a.game, "heroes_of_mana_eu.nds"))
    for n in a.scenarios:
        t = time.time()
        for attempt in range(3):
            try:
                err = watch(folder, exe, ovs, n, funcs, stats, a.secs, a.samples, a.cap)
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
            if not err:
                break
            print(f"scenario {n} : essai {attempt + 1} rate ({err})", flush=True)
            time.sleep(5)
        hit = sum(1 for f in funcs if str(n) in stats[f["name"]]["scenarios"])
        print(f"scenario {n} : {time.time() - t:.0f} s, {hit} fonctions appelees", flush=True)
        json.dump(stats, open(jf, "w"), indent=1)
        cwnotes.write_all(funcs, stats, os.path.join(a.out, "callwatch.md"), notes_dir, G)
