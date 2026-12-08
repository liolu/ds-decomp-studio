"""pr.py FILE.c FUNC : per scheduler pass, print (limit, live) pressure counters at each pick (class 0)."""
import sys, time
from pathlib import Path
import frida
sys.path.insert(0, r"D:/... logiciel/decomp/decomp ds/studio/gametools/prototypes/mwcc_ra"); import radump
JS = r"""
const PICK = ptr('0x004ff590'), SCHED = ptr('0x004ff750'), CURFN = ptr('0x0063a79c');
function fname() { try { return CURFN.readPointer().add(8).readPointer().add(10).readCString(); } catch (e) { return '?'; } }
let pass = 0, cur = '';
Interceptor.attach(SCHED, { onEnter(a) { const f = fname(); if (f !== cur) { cur = f; pass = 0; } pass++; } });
Interceptor.attach(PICK, { onEnter(a) { this.c = a[1].toInt32() & 0xffff; },
  onLeave(r) { if (r.isNull()) return; const p = r.add(0xc).readPointer();
    send([cur, pass, this.c, ptr('0x0061667c').readS32(), ptr('0x00616680').readS32(), p.add(0x28).readU16()]); } });
"""
f, func = sys.argv[1], sys.argv[2]; dev = frida.get_local_device()
args = [str(radump.MWCC)] + radump.flags_for(f) + ["-i", str(radump.INCLUDE), "-c", Path(f).name, "-o", "radump_tmp.o"]
pid = dev.spawn(args, cwd=str(Path(f).resolve().parent)); s = dev.attach(pid); ev = []
sc = s.create_script(JS); sc.on("message", lambda m, d: ev.append(m["payload"]) if m["type"] == "send" else print(m)); sc.load()
done = []; s.on("detached", lambda *x: done.append(1)); dev.resume(pid)
t0 = time.time()
while not done and time.time() - t0 < 120: time.sleep(0.05)
last = None
for fn, p, c, lim, live, op in ev:
    if fn != func: continue
    if p != last: print(f"\npass {p}:", end=' '); last = p
    print(f"{op:x}:{live}/{lim}", end=' ')
print()
