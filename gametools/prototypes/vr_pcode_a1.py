"""vr.py: vreg numbers of the two swapped values (g pointer, v) in the CheckOne*lineNinja family, from mwcc's pcode."""
import sys, os, time
from pathlib import Path
P=Path(os.environ['G'])/'prototypes'/'mwcc_ra' if 'G' in os.environ else Path('../../../../studio/gametools/prototypes/mwcc_ra')
sys.path.insert(0,str(P.resolve())); import radump, frida
_t=(P/'pcdump.py').read_text(); JS=_t.split('JS = r"""')[1].split('"""')[0]
D=Path('build/hunt/x1/g/a1').resolve()
def pcode(src,func,extra=()):
    f=D/'_vr.c'; f.write_text(src); dev=frida.get_local_device()
    fl=radump.flags_for(f)+list(extra)
    pid=dev.spawn([str(radump.MWCC)]+fl+["-i",str(radump.INCLUDE),"-c",f.name,"-o","_vr.o"],cwd=str(D)); s=dev.attach(pid); ev=[]
    sc=s.create_script(JS); sc.on("message",lambda m,d: ev.append(m.get("payload"))); sc.load()
    done=[]; s.on("detached",lambda *a: done.append(1)); dev.resume(pid); t=time.time()
    while not done and time.time()-t<40: time.sleep(0.02)
    ev=[e for e in ev if e and e.get('fn')==func]
    return ev[0]['blocks'] if ev else None
def gv(src,func):
    bl=pcode(src,func)
    if not bl: return None
    for b in bl:
        pc=b['pc'][::-1]; L=[(p['raw'][0x28],[(o[3],o[2]) for o in p['ops'] if o[0]==0]) for p in pc]
        if not any(op==0xee and o[0][0]==0 for op,o in L): continue
        lds=[o for op,o in L if op==0xa5]
        v=[o for o in lds if len(o)==3]
        if not v: continue
        v=v[-1]; base=v[1][0]; g=[o[1][0] for o in lds if o[0][0]==base]
        return 'g',g,'v',v[0][0]
    return 'nf'
