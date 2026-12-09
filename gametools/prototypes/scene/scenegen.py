# scenegen.py NAME : asm (NAME.s) -> NAME.body (case labels + idioms), using a2c.py/cases.py/protos.h
import re,sys,subprocess
n=sys.argv[1]
subprocess.run([sys.executable,'a2c.py',n+'.s','protos.h',n+'.a2c'],check=True)
cs=subprocess.run([sys.executable,'cases.py',n+'.s'],capture_output=True,text=True,check=True).stdout
cm={}
for l in cs.splitlines():
    p=l.split()
    if p[0]=='default': cm[p[1][1:]]='default'
    elif p[0]!='None': cm[p[0][1:]]='case '+' '.join(p[1:])
out=[]
for l in open(n+'.a2c'):
    m=re.match(r'(L_\w+):',l)
    if m and m.group(1) in cm: out.append('        '+cm[m.group(1)]+':  /* '+m.group(1)+' */\n'); continue
    out.append(l)
s=''.join(out)
i=s.find('        default:')
s=s[i:] if i>=0 else s
s=re.sub(r"    // ldr r2, \[r1, #0x0\]\n    // ldr r1, \[r2, #0x760\]\n    // bic r1, r1, #0x1\n    // str r1, \[r2, #0x760\]\n","    data_ov000_02051548->b0 = 0;\n",s)
s=re.sub(r"(    // ldr \w+, \[\w+, #0x0\]\n)?    // ldr r1, \[r(\d), #0xd4\]\n    // and r0, r1, r0\n    // orr r0, r0, #(0x\w+)\n    // orr r0, r0, #(0x\w+)\n    // str r0, \[r\d, #0xd4\]\n    // b \.L_\w+\n",
 lambda m:"    data_ov000_02051548->step = %s; continue;\n"%hex(int(m.group(3),16)|int(m.group(4),16)),s)
s=re.sub(r"(    // ldr \w+, \[\w+, #0x0\]\n)?    // ldr r1, \[r\d, #0xd4\]\n    // and r0, r1, r0\n    // orr r0, r0, #(0x\w+)\n    // str r0, \[r\d, #0xd4\]\n    // b \.L_\w+\n",lambda m:"    data_ov000_02051548->step = %s; continue;\n"%m.group(2),s)
s=s.replace("/*ret s32*/ ","").replace("/*ret u32*/ ","")
open(n+'.body','w').write(s)
print(cs)
print(s.count('//'),'comment lines')
