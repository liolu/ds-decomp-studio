# scene/compose.py (HoM r59 s2). Layout: D = work dir holding D/t/NAME.s and D/t/NAME.body (scene2c.py NAME --out D/t),
# D/protos.h.txt (hand-fixed prototypes, preferred) and D/EXAMPLE_func_ov014_020d08e8.c.txt (matched sibling: types).
# Chain: scene2c.py -> ifconv.py -> post.py D NAME (args, stack args, counted loops -> NAME.body2) -> compose.py -> post2.py FILE.
import sys,re
D,N,P,a1,a2=sys.argv[1:6]
fix={}
for l in open(D+'/protos.h.txt'):
    m=re.search(r'(\w+)\(',l)
    if m: fix[m.group(1)]=l.rstrip()
out=['/* compiler: 2.0/sp1p5 */','#include "m2c.h"','']
for l in open(P):
    m=re.search(r'(\w+)\(',l)
    if not m: continue
    out.append(fix.get(m.group(1),l.rstrip()))
ex=open(D+'/EXAMPLE_func_ov014_020d08e8.c.txt').read()
i=ex.index('typedef struct {'); j=ex.index('extern UTab')
out.append(ex[i:j].rstrip())
out.append('extern Copy7 %s;\nextern Copy7 %s;\n'%(a1,a2))
out.append('''void %s(void) {
    Copy7 A;
    Copy7 B;
    s32 hp;
    s32 max;
    s32 i;
    SceneWork *w;

    A = %s;
    B = %s;
    for (;;) {
        switch (data_ov000_02051548->step) {'''%(N,a1,a2))
body=open(D+'/t/'+N+'.body2').read()
body=body.replace('/*ret void?*/ ','')
out.append(body.rstrip())
out.append('        }\n    }\n}\n')
s='\n'.join(out)
s=s.replace('M2C_UNK','s32')
s=re.sub(r'^u32 (func_\w+\(void\);)',r'void \1',s,flags=re.M)
open(D+'/'+N+'.c','w').write(s)
