"""Checks of a whole transplanted region that the per-function judge cannot see (it masks references and sizes).

Run from the game folder:  python regioncheck.py VER strict|shift|bss|order [--write]
  strict  every built function against the ROM word by word, only relocated words apart
          (finds wrong constants, wrong SDK version, literal addresses, sizes that differ)
  order   sources whose functions come out in another order than the ROM's; --write reorders the definitions
          (older mwcc profiles emit a file in source order, newer ones reversed)
  bss     each array of the generated .bss files against the distance to the next symbol
  shift   linked symbols: where the shift against their address changes (needs build/VER/arm9.o)
"""
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regionalign as R
import relocfill as F


def strict(ver, write):
    W = Path('.'); mods=R.modules(W, ver); at={}
    for m,(c,b,i) in mods.items():
        for l in (c/'symbols.txt').read_text(encoding='utf8').splitlines():
            q=re.match(r'(\S+) kind:function\((\w+),size=0x(\w+)\S* addr:0x(\w+)',l)
            if q: at[m,q[1]]=int(q[4],16),int(q[3],16)
    bad=0;seen=set()
    for m,(c,b,img) in mods.items():
        for rel in re.findall(r'(?m)^(src/\S+):\n    complete',(c/'delinks.txt').read_text(encoding='utf8')):
            o=(W/'build'/ ver/rel).with_suffix('.o')
            if not o.exists(): continue
            d=o.read_bytes()
            so,=struct.unpack_from('<I',d,32);n,=struct.unpack_from('<H',d,48)
            sec=[struct.unpack_from('<10I',d,so+40*i) for i in range(n)];st=next(s for s in sec if s[1]==2);sr=sec[st[6]][4]
            rels=dict(F.named(d))
            for y in (struct.unpack_from('<IIIBBH',d,o2) for o2 in range(st[4],st[4]+st[5],16)):
                if y[3]&15!=2 or not y[2] or y[5]>=n: continue
                nm=d[sr+y[0]:d.index(b'\0',sr+y[0])].decode('latin-1')
                if (m,nm) not in at: 
                    if (y[3]>>4): print('no symbol',rel,nm)
                    continue
                seen.add((m,nm)); a,s=at[m,nm]; s0=y[2]; off=sec[y[5]][4]+(y[1]&~1)
                A=d[off:off+s0];B=img[a-b:a-b+s]; r=rels.get(nm,{})
                w=[k for k in range(0,min(len(A),len(B))-3,4) if A[k:k+4]!=B[k:k+4] and k not in r and k+2 not in r and k-2 not in r]
                if w or s0!=s: bad+=1; print('diff',m,rel,nm,'size',s0,s,'words',len(w),[hex(x) for x in w[:4]])
    print(bad,'different',len(seen))


def shift(ver, write):
    d=(Path('build') / ver / 'arm9.o').read_bytes()
    so,=struct.unpack_from('<I',d,32);n,=struct.unpack_from('<H',d,48)
    sec=[struct.unpack_from('<10I',d,so+40*i) for i in range(n)];st=next(s for s in sec if s[1]==2);sr=sec[st[6]][4]
    at={}
    for o in range(st[4],st[4]+st[5],16):
        a,v,z,i,_,x=struct.unpack_from('<IIIBBH',d,o); at.setdefault(d[sr+a:d.index(b'\0',sr+a)].decode('latin-1'),set()).add(v&~1)
    last={}
    names = [''] + [p.name for p in sorted((Path('config') / ver / 'arm9' / 'overlays').iterdir())]
    for m in['itcm','dtcm',*names]:
        L=[]
        for l in (Path('config') / ver / 'arm9'/m/'symbols.txt' if m in('','itcm','dtcm') else Path('config') / ver / 'arm9' / 'overlays'/m/'symbols.txt').read_text(encoding='utf8').splitlines():
            q=re.match(r'(\S+) kind:(\w+).*addr:0x(\w+)',l)
            if q: L.append((int(q[3],16),q[1],q[2]))
        s=0;c=0
        for a,nm,k in sorted(L):
            if nm not in at: continue
            t=min((v-a for v in at[nm]),key=lambda v:abs(v-s) if len(at[nm])>1 else 0)
            if t!=s: 
                c+=1
                if c<45: print(m or 'main',hex(a),nm,k,s,'->',t)
            s=t


def order(ver, write):
    t='\n'.join(p.read_text(encoding='utf8') for p in (Path('config') / ver).rglob('delinks.txt'))
    A={}
    for p in (Path('config') / ver).rglob('symbols.txt'):
        for m in re.finditer(r'(?m)^(\S+) kind:function\S* addr:0x(\w+)',p.read_text(encoding='utf8')): A[m[1]]=int(m[2],16)
    for rel in re.findall(r'(?m)^(src/\S+):\n    complete',t):
        o=(Path('build') / ver/rel).with_suffix('.o')
        if not o.exists(): continue
        d=o.read_bytes();so,=struct.unpack_from('<I',d,32);n,=struct.unpack_from('<H',d,48)
        sec=[struct.unpack_from('<10I',d,so+40*i) for i in range(n)];st=next(s for s in sec if s[1]==2);sr=sec[st[6]][4]
        F=[]
        for q in range(st[4],st[4]+st[5],16):
            a,v,z,i,_,x=struct.unpack_from('<IIIBBH',d,q)
            if i&15==2 and z: F.append((x,v&~1,d[sr+a:d.index(b'\0',sr+a)].decode('latin-1')))
        F=[f[2] for f in sorted(F) if f[2] in A]
        if len(F)<2 or [A[f] for f in F]==sorted(A[f] for f in F): continue
        s=Path(rel).read_text(encoding='utf8'); B=[m for m in re.finditer(r'(?ms)^(?=\w)[^\n;{}#]*?\b(\w+)\([^;{}]*\)\s*\{.*?^\}\n',s) if m[1] in A and m[1] in F]
        src=[m[1] for m in B]; rev=src==F[::-1]; print(rel,'emits reversed' if rev else 'emits in order' if src==F else '??',src,F)
        if write and (rev or src==F):
            w=sorted(B,key=lambda m:A[m[1]],reverse=rev); out='';k=0
            for a,b in zip(B,w): out+=s[k:a.start()]+b[0]; k=a.end()
            Path(rel).write_text(out+s[k:],encoding='utf8',newline='\n')


def bss(ver, write):
    C=Path('config') / ver / 'arm9'
    for d in[C,C/'itcm',C/'dtcm',*sorted((C/'overlays').iterdir())]:
        if not (d/'symbols.txt').exists(): continue
        A=sorted({int(m[2],16):m[1] for m in re.finditer(r'(?m)^(\S+) kind:(?!function|label).*addr:0x(\w+)',(d/'symbols.txt').read_text(encoding='utf8'))}.items())
        pos={n:(a,A[i+1][0] if i+1<len(A) else None) for i,(a,n) in enumerate(A)}
        for m in re.finditer(r'(?m)^(src/\S+):\n    complete\n    \.bss\s+start:0x(\w+) end:0x(\w+)',(d/'delinks.txt').read_text(encoding='utf8')):
            t=Path(m[1]).read_text(encoding='utf8')
            for q in re.finditer(r'(?m)^(u8|u16|u32|s32) (\w+)\[(\w+)\];',t):
                if q[2] not in pos: continue
                a,b=pos[q[2]]; e=min(b or 1<<40,int(m[3],16)); z=int(q[3],0)*{'u8':1,'u16':2}.get(q[1],4)
                if a+z>e or (e-a-z>=4): print(d.name,m[1],q[0],'room',(e-a)/4)


if __name__ == '__main__':
    {'strict': strict, 'shift': shift, 'order': order, 'bss': bss}[sys.argv[2]](sys.argv[1], '--write' in sys.argv)
