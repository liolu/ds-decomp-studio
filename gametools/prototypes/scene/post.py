# scene/post.py (HoM r59 s2). Layout: D = work dir holding D/t/NAME.s and D/t/NAME.body (scene2c.py NAME --out D/t),
# D/protos.h.txt (hand-fixed prototypes, preferred) and D/EXAMPLE_func_ov014_020d08e8.c.txt (matched sibling: types).
# Chain: scene2c.py -> ifconv.py -> post.py D NAME (args, stack args, counted loops -> NAME.body2) -> compose.py -> post2.py FILE.
# resolve call args (regs, stack sp0/sp4/sp8) and simple counted loops from the asm
import sys,re
D,N=sys.argv[1],sys.argv[2]
asm=[l.rstrip() for l in open(D+'/t/'+N+'.s')]
pool={}
for l in asm:
    m=re.match(r'(\.L_\w+): \.word (\S+)',l)
    if m: pool[m.group(1)]=m.group(2)
def imm(x):
    x=x.strip()
    if x.startswith('#'): return int(x[1:],0)
    return None
def simulate(lo,hi,loopreg=None):
    """registers at each bl between lo..hi; returns list of (name,args dict)"""
    regs={}; stk={}; calls=[]
    for k in range(lo,hi):
        l=asm[k].strip()
        if l.startswith('.L') and l.endswith(':'): continue
        m=re.match(r'(\w+)\s+(.*)',l)
        if not m: continue
        op,ops=m.group(1),[o.strip() for o in re.split(r',(?![^{\[]*[}\]])',m.group(2))]
        if op=='bl':
            calls.append((ops[0],dict(regs),dict(stk))); 
            for r in ('r0','r1','r2','r3'): regs.pop(r,None)
            stk={}
            continue
        if op in('mov','mvn') and len(ops)==2:
            v=imm(ops[1])
            if v is not None: regs[ops[0]]=str(v if op=='mov' else ~v)
            elif ops[1] in regs: regs[ops[0]]=regs[ops[1]]
            elif loopreg and ops[1]==loopreg: regs[ops[0]]='i'
            else: regs.pop(ops[0],None)
        elif op=='ldr' and ops[1].startswith('.L'):
            v=pool.get(ops[1]); 
            if v and not v.startswith(('data','func')): regs[ops[0]]=str(int(v,0))
            else: regs[ops[0]]='&'+v if v else None
        elif op=='add' and len(ops)==3 and imm(ops[2]) is not None:
            src=ops[1]; c=imm(ops[2])
            if loopreg and src==loopreg: regs[ops[0]]=('i',c)
            elif src in regs:
                v=regs[src]
                if isinstance(v,tuple): regs[ops[0]]=('i',v[1]+c)
                else:
                    try: regs[ops[0]]=str(int(v)+c)
                    except: regs.pop(ops[0],None)
            elif src=='sp': regs[ops[0]]='&sp%x'%c
            else: regs.pop(ops[0],None)
        elif op=='sub' and len(ops)==3 and imm(ops[2]) is not None and ops[1] in regs and not isinstance(regs[ops[1]],tuple):
            try: regs[ops[0]]=str(int(regs[ops[1]])-imm(ops[2]))
            except: regs.pop(ops[0],None)
        elif op=='str' and ops[1].startswith('[sp'):
            off=re.search(r'#(\w+)',ops[1]); off=int(off.group(1),0) if off else 0
            stk[off]=regs.get(ops[0])
        elif op in('stmib','stm','stmia') and ops[0].startswith('sp'):
            rl=re.findall(r'r\d+',ops[1]); base=4 if op=='stmib' else 0
            for j,r in enumerate(rl): stk[base+4*j]=regs.get(r)
        elif op in ('ldm','stm','ldr','lsl','lsr','and','orr','bic','cmp','b','push','sub','rsb','mul','smull','strh','ldrh','lsls','lsrs','addls','mla','tst') :
            if op not in('cmp','b','push','tst','stm','str','strh') and ops and re.match(r'r\d+$',ops[0]): regs.pop(ops[0],None)
            if op=='ldm' and ops[0].endswith('!'): regs.pop(ops[0][:-1],None)
            if op=='ldm':
                for r in re.findall(r'r\d+',ops[1]): regs.pop(r,None)
        else:
            if ops and re.match(r'r\d+$',ops[0]): regs.pop(ops[0],None)
    return calls
def fmt(v):
    if v is None: return None
    if isinstance(v,tuple): return 'i + 0x%X'%v[1] if v[1] else 'i'
    if v.startswith('&') or v=='i': return v
    n=int(v); return str(n) if -16<n<10 else ('0x%X'%n if n>0 else str(n))
# loops
lab={}
for k,l in enumerate(asm):
    m=re.match(r'(\.L_\w+):',l)
    if m: lab[m.group(1)]=k
loops={}
for k,l in enumerate(asm):
    m=re.match(r'\s+blt (\.L_\w+)',l)
    if m and m.group(1) in lab and lab[m.group(1)]<k:
        a=re.match(r'\s+add (r\d+), \1, #0x1$',asm[k-2]); c=re.match(r'\s+cmp (r\d+), #(\w+)',asm[k-1])
        if a and c: loops[m.group(1)[1:]]=(lab[m.group(1)],k,a.group(1),int(c.group(2),0))
# simulate with loop awareness: piecewise
calls=[]; pos=0
rng=sorted(loops.values())
segs=[]; prev=0
for (h,e,r,n) in rng:
    segs.append((prev,h,None)); segs.append((h,e,r)); prev=e
segs.append((prev,len(asm),None))
for lo,hi,r in segs:
    # include preceding context for register values: start from lo-60 but only keep calls >= lo
    ctx=max(0,lo-60)
    pre=simulate(ctx,lo)
    allc=simulate(ctx,hi,r)
    calls+=allc[len(pre):]
body=open(D+'/t/'+N+'.body').read().split('\n')
KW={'if','for','switch','while','return','sizeof'}
ci=0; out=[]
for line in body:
    if line.strip().startswith('//') or line.strip().startswith('case') or line.strip().startswith('default'):
        out.append(line); continue
    def sub(m):
        global ci
        name=m.group(1)
        if name in KW or name.startswith('data_'): return m.group(0)
        if ci>=len(calls): return m.group(0)
        cn,regs,stk=calls[ci]; ci+=1
        if cn!=name:
            sys.stderr.write('MISMATCH %s vs %s at call %d\n'%(name,cn,ci))
        return m.group(0)+'\x00%d\x00'%(ci-1)
    line2=re.sub(r'\b([A-Za-z_]\w*)\(',sub,line)
    # replace args
    def fixargs(m):
        idx=int(m.group(1)); args=m.group(2)
        cn,regs,stk=calls[idx]
        parts=[a.strip() for a in args.split(',')] if args.strip() else []
        new=[]
        for j,a in enumerate(parts):
            v=None
            if re.fullmatch(r'r[0-3]',a): v=fmt(regs.get(a))
            elif re.fullmatch(r'sp[0-9a-f]+',a): v=fmt(stk.get(int(a[2:],16)))
            if v and v.startswith('&sp'): v=None
            new.append(v if v else a)
        return '('+', '.join(new)+')'
    line2=re.sub(r'\(\x00(\d+)\x00([^()]*)\)',fixargs,line2)
    line2=re.sub(r'\x00\d+\x00','',line2)
    out.append(line2)
sys.stderr.write('calls body %d asm %d\n'%(ci,len(calls)))
s='\n'.join(out)
# loops in body
for lname,(h,e,r,n) in loops.items():
    pat=re.compile(r'L_%s:\n((?:.*\n)*?)    // blt \.L_%s\n'%(lname[2:],lname[2:]))
    m=pat.search(s)
    if not m: continue
    blk=m.group(1)
    if 'if (' in blk or 'L_' in blk: continue
    stm=[l.strip() for l in blk.split('\n') if l.strip() and not l.strip().startswith('//')]
    if any(re.search(r'\br\d\b|\bsp\d',x) for x in stm): continue
    s=s[:m.start()]+'    for (i = 0; i < %d; i++) {\n'%n+''.join('        %s\n'%x for x in stm)+'    }\n'+s[m.end():]
open(D+'/t/'+N+'.body2','w').write(s)
