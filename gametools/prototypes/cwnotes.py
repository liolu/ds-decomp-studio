"""cwnotes : mettre en forme ce que hom_callwatch a releve, pour un humain (callwatch.md) et pour les agents
(build/hunt/callwatch/notes/NAME.json, affiche par `hunt.py show NAME`).

Pour chaque fonction :
  - signature probable : arguments vraiment lus (cwsig, lecture de l'asm), type devine sur les exemples
    (pointeur vers tel symbole, f64 sur deux mots, petit entier, fx32), void si aucun appelant ne lit r0 ;
  - valeurs lues en clair : symbole+decalage, registre materiel (palette, moteur 2D, DIV...), entier, fx32, f64 ;
  - champs ecrits : memoire pointee par les arguments et donnees globales du pool, avant / apres l'appel.

  cwnotes.py <jeu> <callwatch.json> <sortie.md>     -> refait le rapport et les notes a partir d'un releve
"""
import json, os, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HW = [  # (debut, fin, nom) : regions et registres materiels de la DS (ARM9)
    (0x04000000, 0x04000004, "DISPCNT (moteur 2D principal)"), (0x04000008, 0x04000010, "BGxCNT principal"),
    (0x04000010, 0x04000020, "BGxHOFS/VOFS principal"), (0x04000020, 0x04000040, "BG2/BG3 affine principal"),
    (0x04000040, 0x04000060, "fenetres/mosaique/blend principal"), (0x04000060, 0x04000064, "DISP3DCNT"),
    (0x040000B0, 0x040000E0, "DMA"), (0x04000100, 0x04000110, "timers"), (0x04000130, 0x04000134, "KEYINPUT"),
    (0x04000180, 0x040001C0, "IPC"), (0x04000204, 0x04000208, "EXMEMCNT"), (0x04000208, 0x04000220, "IME/IE/IF"),
    (0x04000240, 0x0400024A, "VRAMCNT"), (0x04000280, 0x040002B0, "DIV (division materielle)"),
    (0x040002B0, 0x040002C0, "SQRT (racine materielle)"), (0x04000304, 0x04000308, "POWCNT1"),
    (0x04000320, 0x04000400, "3D : brouillard, toon, clear color..."), (0x04000400, 0x04000700, "3D : commandes geometrie"),
    (0x04001000, 0x04001004, "DISPCNT (moteur 2D secondaire)"), (0x04001000, 0x04001070, "registres 2D secondaires"),
    (0x04000000, 0x04001100, "registres E/S"),
    (0x05000000, 0x05000200, "palette BG principale"), (0x05000200, 0x05000400, "palette OBJ principale"),
    (0x05000400, 0x05000600, "palette BG secondaire"), (0x05000600, 0x05000800, "palette OBJ secondaire"),
    (0x05000000, 0x06000000, "palette (miroir)"),
    (0x06000000, 0x06200000, "VRAM BG principal"), (0x06200000, 0x06400000, "VRAM BG secondaire"),
    (0x06400000, 0x06600000, "VRAM OBJ principal"), (0x06600000, 0x06800000, "VRAM OBJ secondaire"),
    (0x06800000, 0x06A00000, "VRAM LCDC"), (0x07000000, 0x07000400, "OAM principal"),
    (0x07000400, 0x07000800, "OAM secondaire"), (0x027FFC3C, 0x027FFC40, "compteur de VBlank (OS, sert de graine)"),
    (0x027FF000, 0x02800000, "zone partagee ARM7/OS"), (0x027E0000, 0x027E4000, "DTCM (pile)"),
]


def hw_name(v):
    best = None
    for a, b, n in HW:
        if a <= v < b and (best is None or b - a < best[1] - best[0]):
            best = (a, b, n)
    if not best:
        return None
    return best[2] + (f" +0x{v - best[0]:x}" if v != best[0] else "")


def ram(v):
    return 0x02000000 <= v < 0x02400000 or 0x027E0000 <= v < 0x027E4000 or 0x01FF8000 <= v < 0x02000000


def nice_double(lo, hi):
    """une paire de mots qui fait un double 'propre' (peu de chiffres significatifs, ordre de grandeur raisonnable)"""
    v = struct.unpack("<d", struct.pack("<II", lo, hi))[0]
    if lo == 0 and hi == 0:
        return 0.0
    if v == 0 or v != v or abs(v) > 1e12 or abs(v) < 1e-6:
        return None
    mant = ((hi & 0xFFFFF) << 32) | lo
    return v if (mant & ((1 << 28) - 1)) == 0 else None  # au plus 24 bits de mantisse : nombre "rond"


def interp(v, G=None, prefer=()):
    """lecture en clair d'un mot"""
    if G is not None and ram(v):
        s = G.symbolize(v, prefer)
        if s:
            return s
    h = hw_name(v)
    if h:
        return h
    s = v - (1 << 32) if v & 0x80000000 else v
    if -0x10000 < s < 0x10000:
        return str(s)
    if s % 0x100 == 0 and abs(s) < 0x10000000:
        return f"{s / 4096:g} en fx32"
    hi16, lo16 = (v >> 16), (v & 0xFFFF)
    return f"0x{v:08x}"


# ---------------------------------------------------------------- signature probable

def slots(ex):
    """mots d'arguments d'un exemple : r0-r3 puis la pile"""
    r = [int(x, 16) for x in ex["r"]]
    p = bytes.fromhex(ex.get("pile", ""))
    return r + [int.from_bytes(p[i:i + 4], "little") for i in range(0, len(p) - 3, 4)]


def guess(sig, exemples, G=None, prefer=()):
    """liste de (registres, type, commentaire) + type de retour"""
    if not sig:
        return None
    read = sorted(set(sig["args"]) | {4 + k for k in sig["stack"]})
    if not read:
        return []
    n = max(read) + 1
    out, k = [], 0
    names = ["r0", "r1", "r2", "r3"] + [f"pile+{4 * j:#x}" for j in range(n)]
    while k < n:
        vals = [slots(e)[k] for e in exemples if len(slots(e)) > k]
        nxt = [slots(e)[k + 1] for e in exemples if len(slots(e)) > k + 1]
        if vals and len(nxt) == len(vals) and k + 1 < n and all(nice_double(a, b) is not None for a, b in zip(vals, nxt)) \
                and any(nice_double(a, b) for a, b in zip(vals, nxt)) and not all(ram(x) for x in vals):
            ds = sorted({nice_double(a, b) for a, b in zip(vals, nxt)})
            out.append((f"{names[k]}:{names[k + 1]}", "f64", "ex. " + ", ".join(f"{d:g}" for d in ds[:4])))
            k += 2
            continue
        if k not in read and k < 4:
            k += 1
            continue
        if not vals:
            out.append((names[k], "s32", "jamais vu"))
        elif all(ram(x) for x in vals):
            syms = [G.symbolize(x, prefer) if G else None for x in vals]
            bases = {s.split("+")[0] for s in syms if s}
            t = "void *" if len(bases) != 1 else f"{bases.pop()} *"
            out.append((names[k], t, "ex. " + ", ".join(sorted({s or f"0x{x:08x}" for s, x in zip(syms, vals)})[:4])))
        elif all(hw_name(x) for x in vals):
            out.append((names[k], "volatile void *", "ex. " + ", ".join(sorted({hw_name(x) for x in vals})[:3])))
        else:
            sv = [x - (1 << 32) if x & 0x80000000 else x for x in vals]
            small = all(-0x8000 <= x < 0x10000 for x in sv)
            out.append((names[k], "s32", ("petit, " if small else "") + "ex. " + ", ".join(interp(x, G, prefer) for x in sorted(set(vals))[:5])))
        k += 1
    return out


def ret_type(st, G=None, own=()):
    """void si aucun appelant connu ne lit r0 apres l'appel"""
    if not G or not st.get("appelants"):
        return None, {}
    uses = {}
    for lr in st["appelants"]:
        seen = next((tuple(e.get("overlays", ())) for e in st["exemples"] if e.get("overlays")), ())
        prefer = tuple(own) + tuple(x for x in seen if x not in own)  # l'overlay de la fonction d'abord
        try:
            uses[lr] = G.caller_r0(int(lr, 16), prefer)
        except Exception:
            uses[lr] = None
    if any(v for v in uses.values()):  # un seul appelant qui lit r0 suffit
        return "s32", uses
    if uses and all(v is False for v in uses.values()):
        return "void", uses
    if any(v is False for v in uses.values()):
        return "void", uses  # aucun appelant ne lit r0 ; les autres rendent r0 tel quel (enrobeurs)
    return None, uses


def writes(ex):
    """champs ecrits pendant l'appel : [(zone, decalage, taille, avant, apres)]"""
    out = []
    for key, (addr, before) in ex.get("avant", {}).items():
        after = ex.get("apres", {}).get(key)
        if not after:
            continue
        a, b = bytes.fromhex(before), bytes.fromhex(after[1] if isinstance(after, (list, tuple)) else after)
        i = 0
        while i < min(len(a), len(b)):
            if a[i] != b[i]:
                j = i
                while j < len(a) and (a[j] != b[j] or (j + 1 < len(a) and a[j + 1] != b[j + 1] and (j + 1) % 4)):
                    j += 1
                s, e = i & ~3 if j - i > 1 else i, j
                if (e - s) in (3,):
                    e = s + 4
                out.append((key, s, e - s, a[s:e].hex(), b[s:e].hex()))
                i = e
            else:
                i += 1
    return out


# ---------------------------------------------------------------- sorties

def groups(sig, G=None, gap=0x200):
    """donnees du pool proches les unes des autres : probablement les champs d'une meme structure (ou d'un tableau)"""
    if not sig:
        return []
    pts = sorted({int(v, 16) for v in sig.get("literals", {}).values() if ram(int(v, 16))})
    out, cur = [], []
    for p in pts:
        if cur and p - cur[-1] > gap:
            out.append(cur); cur = []
        cur.append(p)
    if cur:
        out.append(cur)
    prefer = (int(sig["module"][2:]),) if sig["module"].startswith("ov") else ()
    res = []
    for g in out:
        if len(g) < 3:
            continue
        base = g[0]
        name = (G.symbolize(base, prefer) if G else None) or f"0x{base:08x}"
        res.append({"base": name, "offsets": [f"+{p - base:#x}" for p in g], "span": f"{g[-1] - base:#x}"})
    return res


def note(f, st, G=None):
    """dict pour build/hunt/callwatch/notes/NAME.json"""
    sig = f.get("sig")
    prefer = tuple(next((e.get("overlays", ()) for e in st.get("exemples", []) if e.get("overlays")), ()))
    if sig and sig["module"].startswith("ov"):
        prefer = (int(sig["module"][2:]),) + tuple(x for x in prefer if x != int(sig["module"][2:]))
    g = guess(sig, st.get("exemples", []), G, prefer) if sig else None
    rt, uses = ret_type(st, G, prefer)
    fields = {}
    for e in st.get("exemples", []):
        for key, off, size, a, b in writes(e):
            fields.setdefault((key, off, size), []).append(f"{a}->{b}")
    params = ", ".join(f"{t} a{i} /* {r} */" for i, (r, t, _) in enumerate(g or [])) or "void"
    proto = f"{rt or '?'} {f['name']}({params});" if g is not None else None
    return {
        "name": f["name"], "module": f["module"], "addr": f"{f['addr']:08x}", "size": f["size"],
        "prototype": proto,
        "args_read": [f"r{r}" for r in (sig or {}).get("args", [])] + [f"pile+{4 * k:#x}" for k in (sig or {}).get("stack", [])],
        "passes_through_to_call": [f"r{r}" for r in (sig or {}).get("via_call", [])],
        "params": [{"where": r, "type": t, "seen": c} for r, t, c in (g or [])],
        "return": rt, "callers_read_r0": uses,
        "globals": {k: v for k, v in (sig or {}).get("literal_syms", {}).items() if v},
        "global_groups": groups(sig, G),
        "strides": [f"{x:#x}" for x in (sig or {}).get("strides", [])],
        "profile_prologue": bool((sig or {}).get("profile_prologue")),
        "compares": {"unsigned": (sig or {}).get("cmp_unsigned", 0), "signed": (sig or {}).get("cmp_signed", 0)},
        "calls": st.get("appels", 0), "scenarios": st.get("scenarios", {}),
        "callers": st.get("appelants", {}),
        "fields_written": [{"where": k[0], "offset": f"{k[1]:#x}", "size": k[2], "seen": sorted(set(v))[:4]}
                           for k, v in sorted(fields.items())],
        "warning": "r0-r3 hors args_read et le r0 au retour d'une fonction void sont des restes de l'appelant.",
    }


def note_lines(n):
    """resume lisible d'une note (pour hunt.py show et callwatch.md)"""
    L = []
    if n.get("prototype"):
        L.append(f"signature probable : {n['prototype']}")
    L.append("arguments vraiment lus (asm) : " + (", ".join(n["args_read"]) or "aucun")
             + (f" ; passes tels quels a un appel : {', '.join(n['passes_through_to_call'])}" if n["passes_through_to_call"] else ""))
    for p in n["params"]:
        L.append(f"  {p['where']} : {p['type']} ({p['seen']})")
    if n["return"]:
        L.append(f"retour : {n['return']} (appelants qui lisent r0 : " + ", ".join(f"{k}={v}" for k, v in n["callers_read_r0"].items()) + ")")
    if n.get("profile_prologue"):
        L.append("prologue -profile (push {r0,lr}; bl hook) : profil `2.0/sp1p5 -profile` (ou `... -flag ... -profile`), pas `2.0/sp1p5` seul")
    if n.get("strides"):
        L.append("index multiplie par " + ", ".join(n["strides"]) + " : tableau(x) de structures de cette taille")
    for g in n.get("global_groups", []):
        L.append(f"donnees groupees (probablement une seule structure/tableau) a partir de {g['base']} : "
                 + " ".join(g["offsets"][:16]))
    c = n.get("compares") or {}
    if c.get("unsigned") or c.get("signed"):
        L.append(f"comparaisons : {c.get('unsigned', 0)} non signees (hi/ls/lo/hs), {c.get('signed', 0)} signees (gt/le/lt/ge)"
                 + (" -> types non signes (u8/u16/u32)" if c.get("unsigned") and not c.get("signed") else ""))
    if n["globals"]:
        L.append("donnees du pool : " + ", ".join(sorted(set(n["globals"].values()))[:10]))
    if n["calls"]:
        L.append(f"appels en jeu : {n['calls']}, appelants " + ", ".join(f"0x{k} ({v})" for k, v in
                                                                   sorted(n["callers"].items(), key=lambda x: -x[1])[:4]))
    for w in n["fields_written"][:16]:
        L.append(f"  ecrit {w['where']}+{w['offset']} ({w['size']} o) : {', '.join(w['seen'][:2])}")
    return L


def write_all(funcs, stats, md_path, notes_dir, G=None):
    os.makedirs(notes_dir, exist_ok=True)
    seen = [f for f in funcs if stats.get(f["name"], {}).get("appels")]
    L = ["# HoM : appels des fonctions pas encore matchees", "",
         "Arguments vraiment lus = lecture de l'asm (cwsig) ; les autres registres sont des restes de l'appelant.",
         "Champs ecrits = memoire des arguments et donnees du pool, relue avant et apres l'appel.", "",
         f"{len(seen)} fonctions appelees sur {len(funcs)}.", ""]
    for f in sorted(funcs, key=lambda f: (not stats.get(f["name"], {}).get("appels"), f["module"], f["addr"])):
        st = stats.get(f["name"], {"appels": 0, "exemples": []})
        n = note(f, st, G)
        nf = os.path.join(notes_dir, f["name"] + ".json")
        try:  # ne jamais remplacer une note qui a plus d'appels releves (un petit essai ne doit pas l'effacer)
            old = json.load(open(nf)) if os.path.exists(nf) else None
        except Exception:
            old = None
        if not old or old.get("calls", 0) <= n["calls"]:
            json.dump(n, open(nf, "w"), indent=1)
        if not st.get("appels"):
            continue
        L.append(f"## {f['name']} ({f['module']}, 0x{f['addr']:08x}, {f['size']} o)")
        L += ["- " + x for x in note_lines(n)]
        for e in st["exemples"][:4]:
            prefer = tuple(e.get("overlays", ()))
            vals = slots(e)
            idx = [int(a[1]) if a.startswith("r") else 4 + int(a.split("+")[1], 16) // 4 for a in n["args_read"]]
            if not n["args_read"]:
                break
            L.append(f"- scen {e['scenario']} : " + ", ".join(
                f"{'r%d' % i if i < 4 else 'pile+%#x' % (4 * (i - 4))}={interp(vals[i], G, prefer)}" for i in idx if i < len(vals)))
        L.append("")
    L.append("## Jamais appelees dans ces scenarios (notes statiques ecrites quand meme)")
    L.append("")
    for f in sorted(funcs, key=lambda f: (f["module"], f["addr"])):
        if not stats.get(f["name"], {}).get("appels"):
            L.append(f"- {f['module']} {f['name']} ({f['size']} o)")
    open(md_path, "w", encoding="utf-8").write("\n".join(L) + "\n")


if __name__ == "__main__":
    import cwsig
    from hom_callwatch import targets
    game, jf, md = sys.argv[1:4]
    G = cwsig.Game(game)
    stats = json.load(open(jf))
    funcs = targets(game, set(stats), G=G)  # seulement les fonctions de ce releve
    write_all(funcs, stats, md, os.path.join(game, "build", "hunt", "callwatch", "notes"), G)
