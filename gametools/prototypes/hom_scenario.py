"""hom_scenario : lancer Heroes of Mana (EU) directement a un scenario, dans melonDS, et noter les overlays.

Comment : melonDS a un debogueur GDB integre. On met un point d'arret sur SetUpSenarioScript (0x02098ec8, ov003).
Le script touche l'ecran titre puis "New Game" ; la nouvelle partie appelle SetUpSenarioScript(1), et le
debogueur remplace 1 par le scenario voulu (0 a 101 : overlays ov005 a ov106). Ensuite il touche "Go!" et
avance les dialogues, photographie la fenetre et lit la zone des overlays par le debogueur.

Le melonDS de l'utilisateur n'est pas touche : une copie portable est preparee dans <sortie>/melon
(debogueur actif, JIT coupe, son coupe). Les touchers passent par PostMessage : pas besoin du focus,
mais la fenetre doit rester ouverte (pas reduite).

  hom_scenario.py <melonDS.exe> <rom EU> <overlays.yaml> <sortie> 10 25 60     -> <sortie>/index.html
"""
import ctypes, ctypes.wintypes as wt, json, os, re, shutil, socket, struct, threading, subprocess, sys, time

SCEN = 0x02098EC8   # SetUpSenarioScript (ov003)
GDB_PORT = 3333

# ---------------------------------------------------------------- debogueur (protocole GDB)

class Rsp:
    def __init__(self, port=GDB_PORT, tries=200):
        for _ in range(tries):
            try:
                self.s = socket.create_connection(("127.0.0.1", port), timeout=2)
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise RuntimeError("debogueur melonDS injoignable")
        self.s.settimeout(None)
        self.buf = b""

    def send(self, cmd):
        b = cmd.encode("latin1")
        self.s.sendall(b"$" + b + b"#" + b"%02x" % (sum(b) & 0xFF))
        r = self.recv(15)
        if r is None:
            raise RuntimeError(f"pas de reponse du debogueur a {cmd[:12]}")
        return r

    def recv(self, timeout=None):
        self.s.settimeout(timeout)
        try:
            while True:
                i = self.buf.find(b"$")
                j = self.buf.find(b"#", i + 1) if i >= 0 else -1
                if i >= 0 and j >= 0 and len(self.buf) >= j + 3:
                    pkt, self.buf = self.buf[i + 1:j], self.buf[j + 3:]
                    self.s.sendall(b"+")
                    return pkt.decode("latin1")
                chunk = self.s.recv(65536)
                if not chunk:
                    raise RuntimeError("connexion fermee")
                self.buf += chunk
        except socket.timeout:
            return None
        finally:
            self.s.settimeout(None)

    def stop(self):
        for _ in range(4):  # le premier \x03 se perd parfois
            self.s.sendall(b"\x03")
            r = self.recv(5)
            if r is not None:
                return r
        raise RuntimeError("melonDS ne s'arrete pas")

    def cont(self):
        self.s.sendall(b"$c#63")

    def reg(self, n):
        return int.from_bytes(bytes.fromhex(self.send(f"p{n:x}")), "little")

    def setreg(self, n, v):
        return self.send(f"P{n:x}={(v & 0xFFFFFFFF).to_bytes(4, 'little').hex()}")

    def mem(self, addr, size):
        out = b""
        while size:
            n = min(size, 0x100)  # melonDS refuse plus (E02)
            out += bytes.fromhex(self.send(f"m{addr:x},{n:x}"))
            addr, size = addr + n, size - n
        return out


# ---------------------------------------------------------------- fenetre (touchers et captures)

u32 = ctypes.windll.user32


def find_window(pid):
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        p = wt.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u32.IsWindowVisible(h):
            found.append(h)
        return True

    u32.EnumWindows(cb, 0)
    return found[0] if found else None


def screen_geom(h):
    r = wt.RECT()
    u32.GetClientRect(h, ctypes.byref(r))
    menu = 29  # barre de menus Qt de melonDS
    s = min(r.right / 256, (r.bottom - menu) / 384)
    return (r.right - 256 * s) / 2, menu + (r.bottom - menu - 384 * s) / 2, s


def tap(h, x, y):
    x0, y0, s = screen_geom(h)
    lp = (int(y0 + (192 + y) * s) << 16) | int(x0 + x * s)
    u32.PostMessageW(h, 0x200, 0, lp)
    u32.PostMessageW(h, 0x201, 1, lp)
    time.sleep(0.12)
    u32.PostMessageW(h, 0x202, 0, lp)


SHOT_PS = r'''param([long]$h,[string]$out)
Add-Type @"
using System; using System.Runtime.InteropServices;
public class W { [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint f);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
  public struct RECT { public int L, T, R, B; } }
"@
Add-Type -AssemblyName System.Drawing
$r = New-Object W+RECT; [W]::GetClientRect([IntPtr]$h, [ref]$r) | Out-Null
$b = New-Object System.Drawing.Bitmap $r.R, $r.B
$g = [System.Drawing.Graphics]::FromImage($b); $dc = $g.GetHdc()
[W]::PrintWindow([IntPtr]$h, $dc, 3) | Out-Null; $g.ReleaseHdc($dc); $b.Save($out)
'''


def shot(h, path, ps):
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps, str(h), path], check=False)
    try:  # ne garder que les deux ecrans DS, a la taille DS
        from PIL import Image
        x0, y0, s = screen_geom(h)
        im = Image.open(path).crop((int(x0), int(y0), int(x0 + 256 * s), int(y0 + 384 * s)))
        im.resize((256, 384), Image.NEAREST if s >= 1 else Image.BILINEAR).save(path)
    except Exception:
        pass


# ---------------------------------------------------------------- overlays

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


def loaded(g, ovs):
    lo = min(o["base"] for o in ovs)
    hi = max(o["base"] + o["size"] for o in ovs)
    mem = g.mem(lo, (hi - lo + 3) & ~3)
    res = []
    for o in ovs:
        n = min(o["size"], len(o["data"])) // 4
        if n <= 8:
            continue
        a = struct.unpack_from(f"<{n}I", mem, o["base"] - lo)
        b = struct.unpack_from(f"<{n}I", o["data"], 0)
        if sum(1 for x, y in zip(a, b) if x == y) >= 0.97 * n:
            res.append(o["id"])
    return res


# ---------------------------------------------------------------- melonDS portable

def prepare_melon(melon_exe, folder, rom):
    os.makedirs(folder, exist_ok=True)
    exe = os.path.join(folder, "melonDS.exe")
    if not os.path.exists(exe):
        shutil.copyfile(melon_exe, exe)
    src = os.path.join(os.path.dirname(melon_exe), "melonDS.toml")
    t = open(src, encoding="utf-8").read() if os.path.exists(src) else ""
    t = re.sub(r"RecentROM = \[[^\]]*\]", "RecentROM = []", t)
    if "[Instance0.Gdb]" in t:
        t = re.sub(r"(\[Instance0\.Gdb\]\r?\n)Enabled = \w+", r"\1Enabled = true", t)
    else:
        t += f"\n[Instance0.Gdb]\nEnabled = true\n\n[Instance0.Gdb.ARM9]\nBreakOnStartup = false\nPort = {GDB_PORT}\n"
    t = re.sub(r"(\[JIT\]\r?\n)Enable = \w+", r"\1Enable = false", t)  # le debogueur ne marche pas avec le JIT
    t = re.sub(r"(?m)^Volume = \d+", "Volume = 0", t)
    t = re.sub(r'(?m)^Geometry = ".*"\r?\n', "", t)  # pas de fenetre agrandie : taille par defaut
    t = re.sub(r"(?m)^ShowOSD = true", "ShowOSD = false", t)  # pas de texte par-dessus les captures
    open(os.path.join(folder, "melonDS.toml"), "w", encoding="utf-8").write(t)
    shutil.copyfile(rom, os.path.join(folder, "hom.nds"))
    sav = os.path.join(folder, "hom.sav")
    if os.path.exists(sav):  # toujours une partie neuve
        os.remove(sav)
    open(os.path.join(folder, "shot.ps1"), "w").write(SHOT_PS)
    return exe


def kill(proc):
    proc.kill()
    try: proc.wait(5)
    except Exception: pass


def one_scenario(melon_folder, exe, ovs, n, out, go_wait=40, variant=0):
    os.makedirs(out, exist_ok=True)
    ps = os.path.join(melon_folder, "shot.ps1")
    proc = subprocess.Popen([exe, "hom.nds"], cwd=melon_folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    dog = threading.Timer(240, kill, [proc])  # filet : jamais plus de 4 min par essai
    dog.start()
    try:
        g = Rsp()
        g.stop()
        g.send(f"Z0,{SCEN:x},4")
        g.cont()
        h = None
        for _ in range(40):
            h = find_window(proc.pid)
            if h: break
            time.sleep(0.25)
        t0 = time.time()
        # titre (zone vide en bas), puis New Game (y=32) jusqu'a l'appel de SetUpSenarioScript(1)
        plan = [(4, 128, 178), (7, 128, 178), (10, 128, 178), (13, 128, 178), (16, 128, 178),
                (20, 128, 32), (23, 128, 32), (26, 128, 32), (29, 128, 32)]
        swapped, steps = False, []
        while not swapped and time.time() - t0 < 45:
            if plan and time.time() - t0 >= plan[0][0]:
                _, x, y = plan.pop(0)
                tap(h, x, y)
            r = g.recv(0.2)
            if r is None:
                continue
            if g.reg(15) == SCEN:
                r0 = g.reg(0)
                if r0 == 1:
                    g.setreg(0, n)
                    swapped = True
            g.cont()
        if not swapped:
            return {"scenario": n, "erreur": "SetUpSenarioScript(1) jamais appele"}
        g.send(f"z0,{SCEN:x},4")

        def snap(tag):
            time.sleep(0.3)
            g.stop()
            ovl = loaded(g, ovs)
            g.cont()
            png = os.path.join(out, f"{tag}.png")
            shot(h, png, ps)
            steps.append({"moment": tag, "overlays": ovl, "img": os.path.relpath(png, os.path.dirname(out))})

        time.sleep(8); snap("carte")
        # Go! (108,168), puis avancer les dialogues et toucher le centre
        for k in range(go_wait // 4):
            # variante 0 : Go! + centre ; 1 : centre seulement ; 2 : ne rien toucher
            if variant == 0:
                tap(h, 108, 168) if k % 3 == 0 else tap(h, 128, 96)
            elif variant == 1:
                tap(h, 128, 96)
            time.sleep(4)
            if k in (2, 5, go_wait // 4 - 1):
                snap(f"t{k}")
        return {"scenario": n, "etapes": steps}
    finally:
        dog.cancel()
        kill(proc)


def report(results, ovs_count, path):
    h = ["<!doctype html><meta charset=utf-8><title>HoM : scenarios</title><style>"
         "body{font-family:system-ui,sans-serif;background:#1d1f24;color:#e8e8e8;margin:24px}"
         "td{padding:6px 10px;border-bottom:1px solid #333;vertical-align:top}img{width:192px;image-rendering:pixelated}"
         ".dim{color:#888}</style><h1>Heroes of Mana : lancer un scenario</h1><table>"]
    for r in results:
        if "erreur" in r:
            h.append(f"<tr><td>scenario {r['scenario']}</td><td colspan=9>{r['erreur']}</td></tr>")
            continue
        cells = "".join(f"<td><img src='{s['img']}'><br><span class=dim>{s['moment']}</span><br>"
                        + ", ".join(f"ov{i:03d}" for i in s["overlays"]) + "</td>" for s in r["etapes"])
        h.append(f"<tr><td>scenario {r['scenario']}<br><span class=dim>ov{r['scenario'] + 5:03d}</span></td>{cells}</tr>")
    h.append("</table>")
    open(path, "w", encoding="utf-8").write("\n".join(h))


if __name__ == "__main__":
    if len(sys.argv) < 6:
        sys.exit(__doc__)
    melon_exe, rom, yaml_path, out = sys.argv[1:5]
    scenarios = [int(x) for x in sys.argv[5:]]
    ovs = load_overlays(yaml_path)
    folder = os.path.join(out, "melon")
    exe = prepare_melon(melon_exe, folder, rom)
    results = []
    jf = os.path.join(out, "scenarios.json")
    if os.path.exists(jf):
        results = [r for r in json.load(open(jf)) if r["scenario"] not in scenarios]
    for n in scenarios:
        t = time.time()
        best = None
        for attempt in range(3):  # un PC charge peut rater l'ecran titre ou le debogueur : on recommence
            try:
                r = one_scenario(folder, exe, ovs, n, os.path.join(out, f"s{n:03d}"), variant=attempt)
            except Exception as e:
                r = {"scenario": n, "erreur": f"{type(e).__name__}: {e}"}
            if "erreur" not in r:
                got = {i for s in r["etapes"] for i in s["overlays"]}
                if 5 + n in got:
                    break
                r["note"] = f"ov{5 + n:03d} jamais vu"
            best = r if best is None or ("erreur" in best and "erreur" not in r) else best
            print(f"scenario {n} : essai {attempt + 1} rate ({r.get('erreur') or r['note']})", flush=True)
            time.sleep(5)
        else:
            r = best
        results.append(r)
        seen = sorted({i for s in r.get("etapes", []) for i in s["overlays"]})
        print(f"scenario {n} : {time.time() - t:.0f} s, " + (r.get("erreur") or "overlays " + " ".join(f"ov{i:03d}" for i in seen)), flush=True)
        results.sort(key=lambda r: r["scenario"])
        json.dump(results, open(jf, "w"), indent=1)
        report(results, len(ovs), os.path.join(out, "index.html"))
