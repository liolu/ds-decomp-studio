"""nd.py NEAR.json - FUNC... : the near drafts of armsweep / normsweep next to the target, the lines that differ only, pools and
branch targets hidden: read twenty at once, the same difference comes back and becomes a rule of shapes.py."""
import sys,json,tempfile,difflib,re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import versionsweep as vs, abisweep as ab
import capstone
am,pc=vs.am,vs.pc
md=capstone.Cs(capstone.CS_ARCH_ARM,capstone.CS_MODE_ARM)
def dis(b,addr):
    out=[]
    for i in range(0,len(b)-3,4):
        x=next(md.disasm(b[i:i+4],addr+i),None)
        if not x: out.append('.word '+b[i:i+4][::-1].hex()); continue
        s=f'{x.mnemonic} {x.op_str}'
        if x.mnemonic.startswith('bl'): s=x.mnemonic
        elif x.mnemonic[0]=='b' and '#0x' in s and x.mnemonic[:3] not in('bic','bfi','bfc'):
            s=x.mnemonic+' '+('+' if int(x.op_str[1:],16)>addr+i else '-')
        s=re.sub(r'\[pc, #\S+\]','[pool]',s); out.append(s)
    while out and (out[-1].startswith('.word') or out[-1].split()[0].startswith(('andseq','andeq','strdeq'))): out.pop()
    return out
def comp(name,src,ver,extra,cpp=False):
    pc_flags=ab.CPP_FLAGS if cpp else ab._c_flags
    with tempfile.TemporaryDirectory() as t:
        w=Path(t);(w/'f.c').write_text(src,encoding='utf-8')
        r=am.run_limited(f'"{am.MWCC_ROOT/ver/"mwccarm.exe"}" -O4,p {pc_flags} {extra} -i "{am.ROOT/"include"}" -c f.c -o f.o',cwd=w,shell=True,timeout=20)
        if not (w/'f.o').exists(): return None,(r.stdout or '')+(r.stderr or '')
        return pc.compiled_function(w/'f.o',name),''
if __name__=='__main__':
    near={x[0]:x for x in json.load(open(sys.argv[1]))}
    ver,extra='1.2/sp4',(sys.argv[2] if sys.argv[2]!='-' else '')
    for n in sys.argv[3:]:
        n0,bad,size,addr,src,*cpp=near[n]
        c,e=comp(n,src,ver,extra,bool(cpp and cpp[0]))
        print('='*20,n,bad,size,hex(addr) if isinstance(addr,int) else addr)
        print('\n'.join(l for l in src.split('\n') if not l.startswith(('extern','#','/*')))[:1500])
        if c is None: print(e[:500]);continue
        t=dis(pc.target_bytes(addr,size),addr);c=dis(c,addr)
        for l in difflib.unified_diff(t,c,'target','mine',lineterm='',n=2): print('  ',l)
