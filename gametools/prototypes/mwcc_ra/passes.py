"""passes.py FILE.c FUNC [--full] : mwcc 2.0/sp1p5 pcode after EVERY backend pass (program order); prints only the passes that change something."""
import os, sys, time
from pathlib import Path
import frida
sys.path.insert(0, str(Path(__file__).resolve().parent)); import radump
P = ['5002d0','502290','505100','5078a0','509d00','50b610','50ba40','50bda0','50e500','511080','509cb0','511ec0','5134f0','4ff8c0','4fce80','513ca0','4fd380','4fbf70','503bf0','503c10','4fe660']
JS = r"""
const BLOCKS = ptr('0x0063a828'), CURFN = ptr('0x0063a79c');
function fname() { try { return CURFN.readPointer().add(8).readPointer().add(10).readCString(); } catch (e) { return '?'; } }
function snap() { const out = []; let b = BLOCKS.readPointer(); let g = 0;
  while (!b.isNull() && g++ < 500) { const l = []; let p = b.add(0x18).readPointer(); let k = 0;
    while (!p.isNull() && k++ < 3000) { const n = p.add(0x2c).readS16(); const ops = [];
      for (let q = 0; q < n && q < 10; q++) { const o = p.add(0x2e + q * 0xe); ops.push([o.readU8(), o.add(2).readU16(), o.add(4).readS16(), o.add(6).readS32()]); }
      l.push([p.add(0x28).readU16(), ops]); p = p.add(4).readPointer(); }
    out.push([b.add(0x1c).readS32(), l.reverse()]); b = b.readPointer(); } return out; }
const P = PASSES;
P.forEach(n => Interceptor.attach(ptr('0x' + n), { onLeave() { send({fn: fname(), pass: n, b: snap()}); } }));
""".replace("PASSES", repr(P))
def run(f, func):
    dev = frida.get_local_device()
    args = [str(radump.MWCC)] + radump.flags_for(f) + ["-i", str(radump.INCLUDE), "-c", Path(f).name, "-o", "radump_tmp.o"]
    pid = dev.spawn(args, cwd=str(Path(f).resolve().parent)); s = dev.attach(pid); ev = []
    sc = s.create_script(JS); sc.on("message", lambda m, d: ev.append(m["payload"]) if m["type"] == "send" else print(m)); sc.load()
    done = []; s.on("detached", lambda *x: done.append(1)); dev.resume(pid); t0 = time.time()
    while not done and time.time() - t0 < 60: time.sleep(0.05)
    return [e for e in ev if e['fn'] == func]
def txt(b):
    out = []
    for i, l in b:
        out.append('B%d' % i)
        for op, ops in l:
            out.append('  %02x ' % op + ' '.join(('v%d' % o[2] if o[0] == 0 else '#%d' % o[3] if o[0] == 2 else 'k%d' % o[0]) + ('=' if o[1] & 2 and o[0] == 0 else '') for o in ops))
    return out
if __name__ == '__main__':
    import difflib
    prev = None
    for e in run(sys.argv[1], sys.argv[2]):
        t = txt(e['b'])
        if prev is None or '--full' in sys.argv: print('#### after', e['pass']); print('\n'.join(t))
        elif t != prev:
            print('#### after', e['pass']); print('\n'.join(l for l in difflib.unified_diff(prev, t, lineterm='', n=0) if l[:3] not in ('---', '+++') ))
        prev = t
