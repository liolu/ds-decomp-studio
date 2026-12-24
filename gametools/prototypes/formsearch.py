# formsearch.py (Valkyrie vr1 agent 34, 2026-12-24) = fq.py NAME TEMPLATE SECS [PROFILE] [SEED]: in-process search (compiles through workbench.compile_one, no judge process: ~10x faster).
# TEMPLATE text: {{a||b}} = choice (may be nested one level inside a permutable line), %%PERM / %%END lines = permutable lines between them.
# Exhaustive when there are no PERM groups and few combinations, else random hill climb. Best source -> aK/tmp/fq_NAME.ext ; saved to aK/NAME.ext on 0.
import sys,re,random,time,itertools,os,struct,difflib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import workbench as wb
pc=wb.pc
# the agent's folder aK/ (template in aK/ or aK/tmp/)
_t=Path(sys.argv[2]).resolve().parent;A=(_t.parent if _t.name=='tmp' else _t).as_posix()+'/';os.makedirs(A+'tmp',exist_ok=True)
name,tpl,secs=sys.argv[1],sys.argv[2],float(sys.argv[3]);prof=sys.argv[4] if len(sys.argv)>4 else '2.0/sp2p2';rnd=random.Random(int(sys.argv[5]) if len(sys.argv)>5 else 1)
text=open(tpl).read();ext='.cpp' if tpl.endswith('.cpp') else '.c'
wb.select_module(name);f=wb.function(name);size,addr=f['size'],f['addr'];target=pc.target_bytes(addr,size)
perms=[]
def grab(m):
    L=[l+'\n' for l in m.group(1).split('\n') if l.strip()];perms.append(L);return '\x01%d\x02'%(len(perms)-1)
text=re.sub(r'%%PERM\n(.*?)%%END\n',grab,text,flags=re.S)
ch=[];lit=[]
def split(s):
    out=[]
    parts=re.split(r'\{\{(.*?)\}\}',s,flags=re.S)
    for i,x in enumerate(parts):
        if i%2: ch.append(x.split('||'));out.append(len(ch)-1)
        else: out.append(x)
    return out
body=split(text);perms=[[split(l) for l in L] for L in perms]
def rend(st):
    r=lambda q:''.join(x if isinstance(x,str) else ch[x][st[0][x]] for x in q)
    s=r(body)
    for i,o in enumerate(st[1]): s=s.replace('\x01%d\x02'%i,''.join(r(perms[i][k]) for k in o))
    return s
err=['']
def score(src):
    ob,msg,obj,tmp=wb.compile_one(src,prof)
    try:
        if ob is None: err[0]=msg[:600];return 9999
        c=pc.compiled_function(obj,name)
        if c is None: err[0]='no function';return 9999
        br=pc.branch_relocs(obj,name);bad,n=pc.compare(target,c,br)
        if bad and len(c)==len(target): c=wb.resolve_same_module_abs32(obj,name,c);bad,n=pc.compare(target,c,br)
        if len(c)==size: return bad
        t=struct.unpack('<%dI'%(size//4),target);d=struct.unpack('<%dI'%(len(c)//4),c)
        return 300+len(t)+len(d)-2*sum(b.size for b in difflib.SequenceMatcher(None,t,d,False).get_matching_blocks())
    finally: tmp.cleanup()
def run(st): return score(rend(st)),st
t0=time.time();n=1
for c in ch:n*=len(c)
st=([0]*len(ch),[list(range(len(L))) for L in perms]);best=run(st);tries=1
print('start',best[0],'combinations',n,'perm groups',[len(p) for p in perms]);
if best[0]==9999: print(err[0])
def mut(st):
    st=(list(st[0]),[list(o) for o in st[1]])
    for _ in range(rnd.choice((1,1,2,3))):
        w=[('c',i) for i in range(len(ch)) if len(ch[i])>1]+[('p',i) for i in range(len(perms)) if len(perms[i])>1]*4
        k,i=rnd.choice(w)
        if k=='c': st[0][i]=rnd.randrange(len(ch[i]))
        else:
            o=st[1][i]
            if rnd.random()<.1: rnd.shuffle(o)
            else: x=o.pop(rnd.randrange(len(o)));o.insert(rnd.randrange(len(o)+1),x)
    return st
seen=set();stats=[]
with ThreadPoolExecutor(10) as ex:
    if not perms and n<=2000:
        it=itertools.product(*[range(len(c)) for c in ch])
        while time.time()-t0<secs and best[0]:
            b=[(list(x),[]) for x in itertools.islice(it,40)]
            if not b: break
            for r in ex.map(run,b):
                tries+=1;stats.append(r)
                if r[0]<best[0]: best=r
        stats.sort(key=lambda r:r[0])
        for s,x in stats[:int(os.environ.get('TOP','3'))]: print(s,x[0])
    else:
        while time.time()-t0<secs and best[0]:
            b=[]
            for _ in range(200):
                if len(b)>=30: break
                d=mut(best[1])
                if repr(d) not in seen: seen.add(repr(d));b.append(d)
            if not b: break
            for r in ex.map(run,b):
                tries+=1
                if r[0]<best[0]: print(r[0],'%ds'%(time.time()-t0),flush=True)
                if r[0]<=best[0]: best=r
s=rend(best[1]);open(A+'tmp/fq_'+name+ext,'w',newline='\n').write(s)
if best[0]==0: open(A+name+ext,'w',newline='\n').write(s)
print('best',best[0],'tries',tries,'%.0fs'%(time.time()-t0),best[1][0],best[1][1])
