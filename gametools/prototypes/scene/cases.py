# cases.py ASM : simulate the scene dispatch for every step value -> {label: [values]}
import re,sys,collections
L=[l.split(';')[0].strip() for l in open(sys.argv[1]).read().split('\n')]
pool={};lab={}
ins=[]
for l in L:
    m=re.match(r'(\.L_\w+):\s*\.word\s+(\S+)',l)
    if m: pool[m.group(1)]=m.group(2);continue
    m=re.match(r'(\.L_\w+):$',l)
    if m: lab[m.group(1)]=len(ins);continue
    if l and not l.endswith(':') and not l.startswith('arm_'): ins.append(l)
# find dispatch start: first ldr of data_ov000_02051548 after the ldm/stm copies
start=next(i for i,l in enumerate(ins) if re.match(r'ldr \w+, \.L_',l) and pool.get(l.split(', ')[1])=='data_ov000_02051548' and any('#0xd4' in x for x in ins[i+1:i+4]))
def run(v):
    R={};i=start;N=Z=C=0;cur=None;inv={v:k for k,v in lab.items()}
    def cond(c):
        return {'':1,'eq':Z,'ne':not Z,'hi':C and not Z,'hs':C,'cs':C,'lo':not C,'cc':not C,'ls':(not C) or Z,
                'lt':N,'ge':not N,'gt':(not Z) and not N,'le':Z or N,'mi':N,'pl':not N}[c]
    def op2(s):
        s=s.strip()
        if s.startswith('#'): return int(s[1:],0)
        m=re.match(r'(\w+), (lsr|lsl) #(\w+)',s)
        if m:
            x=R[m.group(1)];k=int(m.group(3),0);return (x>>k) if m.group(2)=='lsr' else (x<<k)&0xffffffff
        return R[s]
    for _ in range(200):
      try:
          l=ins[i];p=l.split(None,1);op=p[0];a=p[1] if len(p)>1 else ''
          ar=[x.strip() for x in a.split(',',1)]
          if op=='ldr':
              src=ar[1]
              if src in pool:
                  w=pool[src]
                  R[ar[0]]=int(w,0) if not w.startswith('data') else 0
              elif '#0xd4' in src: R[ar[0]]=v
              else: R[ar[0]]=R.get(ar[0],0)
          elif op in('lsl','lsr'):
              x=[y.strip() for y in a.split(',')];R[x[0]]=v<<16 if op=='lsl' else v
          elif op=='cmp':
              x=R[ar[0]]&0xffffffff;y=op2(ar[1])&0xffffffff;r=(x-y)&0xffffffff
              Z=x==y;C=x>=y;N=r>>31
          elif op in('sub','add','subs'):
              x=[y.strip() for y in a.split(',')];b=R[x[1]];c=op2(x[2]) if len(x)==3 else 0
              R[x[0]]=(b-c if op!='add' else b+c)&0xffffffff
              if op=='subs': N=R[x[0]]>>31
          elif re.match(r'add(\w\w)$',op) and a.startswith('pc'):
              # jump table `add<cond> pc, pc, rI, lsl #2` (addpl, addls...: HoM r59 ov021/ov030 cases came out as bare labels)
              if cond(op[3:]): return ins[i+2+R[a.split(',')[2].strip()]].split()[1]
          elif op.startswith('b') and op!='bl':
              c=op[1:];t=a
              take=cond(c)
              if take:
                  if t not in lab: return t
                  i=lab[t];cur=t;continue
          elif op=='bl': return cur
          else: return cur
          i+=1
          if i in inv: cur=inv[i]
      except KeyError:
        return cur
    return '?'
res=collections.defaultdict(list)
for v in range(0,0x3000):
    res[run(v)].append(v)
dflt=max(res,key=lambda k:len(res[k]))
for k,vs in sorted(res.items(),key=lambda kv:kv[1][0]):
    if k==dflt: print('default',k,len(vs));continue
    print(k,' '.join(hex(x) for x in vs))
