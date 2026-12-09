# a2c.py ASM PROTOS OUT : linear asm -> C-ish call script for scene machines
import re,sys
asm=open(sys.argv[1]).read().split('\n')
protos={}
for l in open(sys.argv[2]):
    m=re.match(r'(?:/\*.*?\*/ )?(.+?)\s*\b(\w+)\((.*)\);',l.strip())
    if m:
        a=m.group(3).strip()
        n=0 if a in('void','') else a.count(',')+1
        protos[m.group(2)]=(m.group(1),n)
pool={}
for l in asm:
    m=re.match(r'(\.L_\w+):\s*\.word\s+(\S+)',l.strip())
    if m: pool[m.group(1)]=m.group(2)
def val(v):
    if v.startswith('#'): v=v[1:]
    return int(v,0)
def fmt(x):
    if isinstance(x,str): return x
    if x<0: return str(x)
    return hex(x) if x>9 else str(x)
out=[];reg={};stk={}
for l in asm:
    s=l.strip()
    if not s: continue
    if re.match(r'\.L_\w+:\s*\.word',s): continue
    m=re.match(r'(\.L_\w+):$',s)
    if m:
        out.append(m.group(1)[1:]+':'); reg={};continue
    s=s.split(';')[0].strip()
    p=s.split(None,1); op=p[0]; ar=[x.strip() for x in p[1].split(',')] if len(p)>1 else []
    if op=='mov' and ar[1].startswith('#'): reg[ar[0]]=val(ar[1]);continue
    if op=='mvn' and ar[1].startswith('#'): reg[ar[0]]=~val(ar[1]);continue
    if op=='mov' and ar[1] in reg: reg[ar[0]]=reg[ar[1]];continue
    if op=='ldr' and ar[1] in pool:
        w=pool[ar[1]]
        try: reg[ar[0]]=int(w,0)
        except: reg[ar[0]]='&'+w if not w.startswith('data_') else w
        continue
    if op in('add','sub','orr','lsl','lsr','rsb') and len(ar)==3 and ar[1] in reg and ar[2].startswith('#') and isinstance(reg[ar[1]],int):
        a,b=reg[ar[1]],val(ar[2])
        reg[ar[0]]={'add':a+b,'sub':a-b,'orr':a|b,'lsl':a<<b,'lsr':(a&0xffffffff)>>b,'rsb':b-a}[op];continue
    if op=='str' and re.match(r'\[sp(, #\w+)?\]',', '.join(ar[1:])) and ar[0] in reg:
        o=re.search(r'#(\w+)',', '.join(ar[1:])); off=int(o.group(1),0) if o else 0
        stk[off]=reg[ar[0]]; continue
    if op=='bl':
        f=ar[0]; r,n=protos.get(f,('void?',4))
        args=[]
        for i in range(n):
            if i<4: args.append(fmt(reg.get('r%d'%i,'r%d'%i)))
            else: args.append(fmt(stk.get((i-4)*4,'sp%x'%((i-4)*4))))
        call=f'{f}({", ".join(args)});'
        out.append(('    /*ret '+r+'*/ ' if r not in('void',) else '    ')+call)
        for k in('r0','r1','r2','r3','ip'): reg.pop(k,None)
        stk={}
        continue
    kn=[] if not op.startswith('str') else [f'{r}={fmt(reg[r])}' for r in ar[:1]+[x for x in ar[1:] if x in reg] if r in reg and not isinstance(reg[r],str)]
    out.append('    // '+s+(('   ['+' '.join(kn)+']') if kn else ''))
    if ar: reg.pop(ar[0],None)
open(sys.argv[3],'w').write('\n'.join(out)+'\n')
