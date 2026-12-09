# ifconv.py BODY : fold simple `cond; bne/beq .L_T ... L_T:` skip-blocks of a scene body into C ifs
import re,sys
p=sys.argv[1]; s=open(p).read()
NEG={'bne':'==','beq':'!=','bgt':'<=','blt':'>=','bge':'<','ble':'>'}
def fld(o): return 'data_ov000_02051548->w%x'%int(o,16)
def cond_of(lines):
    # returns C condition and the jump target/op, or None
    t=[l.strip()[3:] for l in lines]
    m=None
    # call form: previous line is a call `F(args);`, then cmp r0,#K ; bxx
    return None
out=s
# form A: CALL; cmp r0,#K; bxx .L_T  -> if (CALL OP K) {
pat=re.compile(r"\n    (\w+\([^;\n]*\));\n    // cmp r0, #(0x\w+|\d+)\n    // (bne|beq|bgt|blt|bge|ble) \.L_(\w+)\n(.*?)\nL_\4:\n",re.S)
pat2=re.compile(r"\n    // ldr r0, \[r0, #0x0\]\n    // ldr r0, \[r0, #(0x\w+)\]\n    // cmp r0, #(0x\w+|\d+)\n    // (bne|beq|bgt|blt|bge|ble) \.L_(\w+)\n(.*?)\nL_\4:\n",re.S)
pat3=re.compile(r"\n    // ldr r1, \[r0, #0x0\]\n((?:    // (?:ldr|ldreq) r0, \[r1, #0x\w+\]\n    // (?:cmp|cmpeq) r0, #(?:0x\w+|\d+)\n)+)    // (bne) \.L_(\w+)\n(.*?)\nL_\4:\n",re.S)
def ok(body,lab):
    return ('L_' not in body) and ('.L_%s'%lab not in body) and body.count('{')==body.count('}')
def ind(b): return '\n'.join(('    '+l if l.strip() else l) for l in b.split('\n'))
def fA(m):
    c,k,op,lab,b=m.groups()
    if not ok(b,lab): return m.group(0)
    return '\n    if (%s %s %s) {\n%s\n    }\n'%(c,NEG[op],k,ind(b))
def fB(m):
    o,k,op,lab,b=m.groups()
    if not ok(b,lab): return m.group(0)
    return '\n    if (%s %s %s) {\n%s\n    }\n'%(fld(o),NEG[op],k,ind(b))
def fC(m):
    ch,op,lab,b=m.group(1),m.group(2),m.group(3),m.group(4)
    if not ok(b,lab): return m.group(0)
    cs=re.findall(r"\[r1, #(0x\w+)\]\n    // (?:cmp|cmpeq) r0, #(0x\w+|\d+)",ch)
    c=' && '.join('%s == %s'%(fld(o),k) for o,k in cs)
    return '\n    if (%s) {\n%s\n    }\n'%(c,ind(b))
for _ in range(5):
    n0=out
    out=pat.sub(fA,out); out=pat2.sub(fB,out); out=pat3.sub(fC,out)
    if out==n0: break
open(p,'w').write(out)
print(out.count('//'),'comment lines left')
