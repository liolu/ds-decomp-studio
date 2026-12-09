# scene/post2.py (HoM r59 s2). Layout: D = work dir holding D/t/NAME.s and D/t/NAME.body (scene2c.py NAME --out D/t),
# D/protos.h.txt (hand-fixed prototypes, preferred) and D/EXAMPLE_func_ov014_020d08e8.c.txt (matched sibling: types).
# Chain: scene2c.py -> ifconv.py -> post.py D NAME (args, stack args, counted loops -> NAME.body2) -> compose.py -> post2.py FILE.
import sys,re
p=sys.argv[1]; s=open(p).read()
W='data_ov000_02051548'
INV={'ble':'>','bne':'==','bge':'<','beq':'!=','blt':'>=','bgt':'<=','bls':'>','bhi':'<='}
s=re.sub(r"    // ldr r0, \[r0, #0x0\]\n    // ldr r0, \[r0, #0xd0\]\n    // lsl r0, r0, #0x1a\n    // lsrs r0, r0, #0x1f\n    // beq \.L_(\w+)\n    (\w+\(\);)\nL_\1:\n",
  lambda m:"    if (%s->f5) {\n        %s\n    }\n"%(W,m.group(2)),s)
s=re.sub(r"Routine_WorldMap2\((\w+), r1, r2, r3\)",r"Routine_WorldMap2(\1)",s)
s=re.sub(r"    // (stmib|stm) sp, \{r\d, r\d\}\n","",s)
s=re.sub(r"    (\w+\(\));\n    // ldr r1, \[r1, #0x0\]\n    // str r0, \[r1, #0x(\w+)\]\n",lambda m:"    %s->w%s = %s;\n"%(W,m.group(2),m.group(1)),s)
s=re.sub(r"    // ldr r3, \[r1, #0x0\]\n    // ldr r2, \[r3, #0xd0\]\n    // bic r2, r2, #0x1e000\n    // orr r2, r2, #(\w+)\n    // str r2, \[r3, #0xd0\]\n",lambda m:"    %s->f13 = %d;\n"%(W,int(m.group(1),0)>>13),s)
s=re.sub(r"    // add r0, sp, #0x\w+\n    // add r1, sp, #0x\w+\n    MTG_CarisumaPosArrange\(r0, r1\);","    MTG_CarisumaPosArrange(&A, &B);",s)
s=re.sub(r"(    // add r1, sp, #0x\w+\n    // add r2, sp, #0x\w+\n)?    GetHpOrResourceAndMax\(([^,]+), r1, r2\);",r"    GetHpOrResourceAndMax(\2, &hp, &max);",s)
flag=r"    // ldr r2, \[r0, #0x0\]\n    // ldr r1, \[r2, #0x(\w+)\]\n    // cmp r1, #0x0\n    // bne \.L_(\w+)\n    // str r1, \[r2, #0x\1\]   \[r1=1\]\n    %s->step = (\w+); continue;\nL_\2:\n"%W
def fl(cond,m,o):
    return "    if (%s && %s->w%s == 0) {\n        %s->w%s = 1;\n        %s->step = %s; continue;\n    }\n"%(cond,W,m.group(o),W,m.group(o),W,m.group(o+2))
# call result cmp K
s=re.sub(r"    (\w+\([^;]*\));\n    // cmp r0, #(\w+)\n    // (\w+) \.L_(\w+)\n"+flag.replace(r"(\w+)\]\n    // cmp r1, #0x0\n    // bne \.L_(\w+)",r"(\w+)\]\n    // cmp r1, #0x0\n    // bne \.L_(\4)").replace(r"L_\2:",r"L_\4:").replace(r"#0x\1\]   ",r"#0x\5\]   "),
  lambda m:fl("%s %s %s"%(m.group(1),INV[m.group(3)],m.group(2)),m,5),s)
# hp != max
s=re.sub(r"(    GetHpOrResourceAndMax\([^;]*\);\n)    // ldr r1, \[sp, #0x\w+\]\n    // ldr r0, \[sp, #0x\w+\]\n    // cmp r1, r0\n    // beq \.L_(\w+)\n"+flag.replace(r"bne \.L_(\w+)",r"bne \.L_(\2)").replace(r"L_\2:",r"L_\2:").replace(r"#0x\1\]   ",r"#0x\3\]   "),
  lambda m:m.group(1)+fl("hp != max",m,3),s)
# 25 %
s=re.sub(r"(    GetHpOrResourceAndMax\([^;]*\);\n)    // ldr r1, \[sp, #0x\w+\]\n    // mul r3, r1, r0\n    // lsr r0, r3, #0x1f\n    // smull r1, r3, r2, r3\n    // ldr r1, \[sp, #0x\w+\]\n    // add r3, r0, r3, asr #0x5\n    // cmp r1, r3\n    // bge \.L_(\w+)\n"+flag.replace(r"bne \.L_(\w+)",r"bne \.L_(\2)").replace(r"#0x\1\]   ",r"#0x\3\]   "),
  lambda m:m.group(1)+fl("hp < max * 25 / 100",m,3),s)
# w-pointer timer
s=re.sub(r"    // ldr r4, \[r0, #0x0\]\n    (\w+\(\));\n    // ldr r1, \[r4, #0x(\w+)\]\n    // cmp r0, r1\n    // (\w+) \.L_(\w+)\n    // ldr r0, \[r4, #0x(\w+)\]\n    // cmp r0, #0x0\n    // bne \.L_\4\n    // str r1, \[r4, #0x\5\]   \[r1=1\]\n    %s->step = (\w+); continue;\nL_\4:\n"%W,
  lambda m:"    w = %s;\n    if (%s %s w->w%s && w->w%s == 0) {\n        w->w%s = 1;\n        %s->step = %s; continue;\n    }\n"%(W,m.group(1),INV[m.group(3)],m.group(2),m.group(5),m.group(5),W,m.group(6)),s)
s=re.sub(r"    // ldr r2, \[r1, #0x0\]\n    // strh r3, \[r2, #0x3a\]   \[r3=(\w+)\]\n",lambda m:"    %s->h3a = %s;\n"%(W,m.group(1)),s)
s=re.sub(r"    // b \.L_\w+\n    // arm_func_end \w+\n","",s)
open(p,'w').write(s)
