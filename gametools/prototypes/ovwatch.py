"""ovwatch : quel overlay correspond a quel ecran du jeu, sans emulateur.

Deux methodes qui se completent :

1. static : lit le C decompile et trouve qui charge quel overlay (FS_LoadOverlay(x, N), ou une fonction
   d'enrobage loader(N) / loader(n + K) avec une table d'identifiants). Instantane, couvre tous les overlays,
   donne le nom de la fonction qui charge (CallMenuRoutine, PlayMovieRoutine...). Pas d'image.

2. run + scan : lance le module natif (Nds Game Studio) sans fenetre avec un script de touches et de touchers,
   copie la zone des overlays (--peek) et l'ecran (--dump) toutes les N images. scan compare chaque copie aux
   ovNNN.bin extraits : un overlay est charge si >= 97 % de son code est en place (les donnees, elles, bougent).
   Donne l'image de chaque ecran, mais seulement des ecrans atteints par le script.

Exemples (HoM EU) :
  ovwatch.py static <jeu> --loader func_02000f44 --table src/data/main_data_02035880.c --out rapport
  ovwatch.py run <AHEP.exe> <rom.nds> <extract/eu/arm9_overlays/overlays.yaml> rapport/r1 --frames 13000 --every 750
             [--keys touches.txt] [--save backup.sav]
  ovwatch.py scan <overlays.yaml> rapport rapport/r1 [rapport/r2 ...]   -> rapport/index.html

Script de touches (--keys, format du runtime) : "image:masque" (A=1 B=2 Select=4 Start=8 Droite=16 Gauche=32
Haut=64 Bas=128 R=256 L=512) ou "image:0/x/y" (stylet sur l'ecran du bas), separes par des virgules ;
"image:0" relache tout. Une sauvegarde (--save, copiee, jamais l'original) va bien plus loin qu'un script a l'aveugle.

Limites des modules d'avant decembre : ligne de commande coupee a 2047 caracteres (verifie ici avant de lancer)
et "--keys @fichier" qui bloque le jeu a l'image 0 ; le script est donc passe en ligne, tasse.
"""
import glob, json, os, re, shutil, subprocess, sys, struct, time

CMD_LIMIT = 2040


def load_overlays(yaml_path):
    text = open(yaml_path, encoding="utf-8").read()
    folder = os.path.dirname(yaml_path)
    out = []
    for block in text.split("- id:")[1:]:
        g = lambda k: int(re.search(k + r": (\d+)", block).group(1))
        name = re.search(r"file_name: (\S+)", block).group(1)
        out.append({"id": int(block.split()[0]), "base": g("base_address"), "size": g("code_size"),
                    "data": open(os.path.join(folder, name), "rb").read()})
    return out


def span(ovs):
    lo = min(o["base"] for o in ovs)
    hi = max(o["base"] + o["size"] for o in ovs)
    return lo, (hi - lo + 3) & ~3


# ---------------------------------------------------------------- 1. lecture du code

def static(game, loader=None, table=None, out=None):
    ids = None
    if table:
        ids = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{1,8})", open(os.path.join(game, table)).read())]
    num = r"(0x[0-9A-Fa-f]+|\d+)"
    pats = [(re.compile(r"FS_LoadOverlay\([^,()]*,\s*" + num + r"\)"), False)]
    if loader:
        pats.append((re.compile(re.escape(loader) + r"\(" + num + r"\)"), True))
        pats.append((re.compile(re.escape(loader) + r"\(\s*\w+\s*\+\s*" + num + r"\)"), "range"))
    found, ranges = {}, []
    for f in glob.glob(os.path.join(game, "src", "**", "*.c"), recursive=True):
        if os.sep + "donor" + os.sep in f:
            continue
        text = open(f, encoding="utf-8", errors="ignore").read()
        for pat, via in pats:
            for m in pat.finditer(text):
                # nom de la fonction qui contient l'appel : derniere definition avant lui
                defs = re.findall(r"^\w[\w\s\*]*?\b(\w+)\s*\([^;{]*\)\s*\{", text[:m.start()], re.M)
                who = defs[-1] if defs else os.path.basename(f)[:-2]
                k = int(m.group(1), 0)
                if via == "range":
                    if ids: ranges.append((ids[k:], who))
                    continue
                ov = ids[k] if (via and ids and k < len(ids)) else k
                found.setdefault(ov, set()).add(who)
    roles = {ov: sorted(w) for ov, w in found.items()}
    for ovl, who in ranges:
        for ov in ovl:
            roles.setdefault(ov, []).append(f"{who} (n)")
    for ov in sorted(roles):
        print(f"ov{ov:03d} <- {', '.join(roles[ov])}")
    print(f"{len(roles)} overlays relies a une fonction")
    if out:
        os.makedirs(out, exist_ok=True)
        json.dump({str(k): v for k, v in roles.items()}, open(os.path.join(out, "static.json"), "w"), indent=1)
    return roles


# ---------------------------------------------------------------- 2. essai dans le runtime natif

def default_keys(frames, period=90):
    """A l'aveugle : surtout des touchers (jeux au stylet), puis A, parfois Start."""
    spots = [(128, 96), (128, 96), (128, 150), (60, 96), (196, 96), (128, 40)]
    ev = []
    for n, f in enumerate(range(300, frames, period)):
        if n % 3 == 2:
            ev.append(f"{f}:{8 if n % 9 == 8 else 1},{f + 4}:0")
        else:
            x, y = spots[(n // 3) % len(spots)]
            ev.append(f"{f}:0/{x}/{y},{f + 4}:0")
    return ",".join(ev)


def run(exe, rom, yaml_path, out, frames=6000, every=300, keys=None, save=None):
    lo, size = span(load_overlays(yaml_path))
    for d in ("img", "m"):
        os.makedirs(os.path.join(out, d), exist_ok=True)
    short = os.path.join(out, "r.nds")  # nom court : la ligne de commande est comptee
    if not os.path.exists(short):
        try: os.link(rom, short)
        except OSError: shutil.copyfile(rom, short)
    extra = []
    if save:  # toujours une copie : le runtime reecrit la sauvegarde
        shutil.copyfile(save, os.path.join(out, "s.sav"))
        extra = ["--save", "s.sav"]
    peeks = ",".join(f"{f}:{lo:x}:{size:x}:m/{f}" for f in range(every, frames, every))
    base = [exe, "r.nds", "--mute", *extra, "--frames", str(frames), "--dump", "img", "--every", str(every)]
    if keys:
        key_text = open(keys).read().strip()
    else:  # le plus d'actions qui tiennent dans la ligne de commande
        budget = CMD_LIMIT - len(subprocess.list2cmdline(base + ["--keys", "", "--peek", peeks]))
        period = 45
        while len(default_keys(frames, period)) > budget: period += 5
        key_text = default_keys(frames, period)
        print(f"une action toutes les {period} images")
    open(os.path.join(out, "keys.txt"), "w").write(key_text)
    args = base + ["--keys", key_text, "--peek", peeks]
    line = subprocess.list2cmdline(args)
    if len(line) > CMD_LIMIT:
        sys.exit(f"ligne de commande trop longue ({len(line)} > {CMD_LIMIT}) : --every plus grand ou script plus court")
    t = time.time()
    with open(os.path.join(out, "run.log"), "w") as log:
        try:
            code = subprocess.run(args, cwd=out, stdout=log, stderr=subprocess.STDOUT, timeout=frames / 30 + 60).returncode
        except subprocess.TimeoutExpired:
            code = "temps depasse"
    print(f"fini en {time.time() - t:.0f} s ({code}), {len(os.listdir(os.path.join(out, 'm')))} copies")


def resident(mem, lo, ovs):
    """Part du code de chaque overlay retrouvee mot par mot en memoire."""
    res = []
    for o in ovs:
        n = min(o["size"], len(o["data"])) // 4
        if n <= 8:  # 32 octets ou moins : ressemble a n'importe quoi
            continue
        a = struct.unpack_from(f"<{n}I", mem, o["base"] - lo)
        b = struct.unpack_from(f"<{n}I", o["data"], 0)
        res.append((sum(1 for x, y in zip(a, b) if x == y) / n, o["id"]))
    return res


def scan(yaml_path, report, runs):
    ovs = load_overlays(yaml_path)
    lo, _ = span(ovs)
    roles_path = os.path.join(report, "static.json")
    roles = {int(k): v for k, v in json.load(open(roles_path)).items()} if os.path.exists(roles_path) else {}
    os.makedirs(os.path.join(report, "png"), exist_ok=True)
    try:
        from PIL import Image
    except ImportError:
        Image = None
    first, screens = {}, []
    for run_dir in runs:
        prev = None
        for name in sorted(os.listdir(os.path.join(run_dir, "m")), key=int):
            frame = int(name)
            mem = open(os.path.join(run_dir, "m", name), "rb").read()
            ovl = tuple(sorted(i for s, i in resident(mem, lo, ovs) if s >= 0.97))
            bmp = os.path.join(run_dir, "img", f"{frame:06d}.bmp")
            if ovl == prev or not os.path.exists(bmp):
                continue
            prev = ovl
            new = [i for i in ovl if i not in first]
            for i in new:
                first[i] = (os.path.basename(run_dir), frame)
            png = f"png/{os.path.basename(run_dir)}_{frame:06d}.png"
            if Image: Image.open(bmp).save(os.path.join(report, png))
            screens.append((os.path.basename(run_dir), frame, ovl, new, png if Image else os.path.relpath(bmp, report)))
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;")
    h = ["<!doctype html><meta charset=utf-8><title>Overlays et ecrans</title><style>"
         "body{font-family:system-ui,sans-serif;background:#1d1f24;color:#e8e8e8;margin:24px}"
         "table{border-collapse:collapse}td,th{padding:6px 10px;border-bottom:1px solid #333;vertical-align:top;text-align:left}"
         "img{width:256px;image-rendering:pixelated}.new{color:#7fd17f;font-weight:600}.dim{color:#888}</style>",
         "<h1>Overlays et ecrans</h1><h2>Ecrans atteints</h2><table><tr><th>essai</th><th>image</th><th>ecran</th><th>overlays charges</th></tr>"]
    for run_name, frame, ovl, new, png in screens:
        cell = "<br>".join(f"<span class={'new' if i in new else 'dim'}>ov{i:03d}</span> "
                           f"<span class=dim>{esc(', '.join(roles.get(i, [])))}</span>" for i in ovl)
        h.append(f"<tr><td>{run_name}</td><td>{frame}<br><span class=dim>{frame / 60:.0f} s</span></td>"
                 f"<td><img src='{png}'></td><td>{cell}</td></tr>")
    h.append("</table><h2>Tous les overlays</h2><table><tr><th>overlay</th><th>vu a l'ecran</th><th>charge par</th></tr>")
    for o in ovs:
        i = o["id"]
        seen = f"{first[i][0]} image {first[i][1]}" if i in first else "<span class=dim>non</span>"
        h.append(f"<tr><td>ov{i:03d}</td><td>{seen}</td><td>{esc(', '.join(roles.get(i, [])))}</td></tr>")
    h.append("</table>")
    open(os.path.join(report, "index.html"), "w", encoding="utf-8").write("\n".join(h))
    print(f"{len(screens)} ecrans, {len(first)} overlays vus, {len(roles)} relies par le code, sur {len(ovs)}"
          f" -> {os.path.join(report, 'index.html')}")


if __name__ == "__main__":
    a = sys.argv[1:]
    opt = lambda k, d=None: (a[a.index(k) + 1] if d is None else type(d)(a[a.index(k) + 1])) if k in a else d
    if not a:
        sys.exit(__doc__)
    if a[0] == "static":
        static(a[1], opt("--loader"), opt("--table"), opt("--out"))
    elif a[0] == "run":
        run(a[1], a[2], a[3], a[4], opt("--frames", 6000), opt("--every", 300), opt("--keys"), opt("--save"))
    elif a[0] == "scan":
        scan(a[1], a[2], a[3:])
    else:
        sys.exit(__doc__)
