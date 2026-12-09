import re,sys,glob,collections
names=set(open(sys.argv[1]).read().split())
pat=re.compile(r'^(?:extern\s+)?((?:unsigned |signed |const )?\w+\s*\**)\s*(\w+)\s*\(([^;{)]*)\)\s*;',re.M)
cnt=collections.defaultdict(collections.Counter)
for f in glob.glob('src/auto/*.c')+glob.glob('src/auto/*.cpp')+glob.glob('include/**/*.h',recursive=True):
    try:t=open(f,errors='ignore').read()
    except:continue
    for m in pat.finditer(t):
        if m.group(2) in names:
            cnt[m.group(2)][(m.group(1).strip(),m.group(3).strip())]+=1
out=[]
for n in sorted(names):
    if n in cnt:
        (r,a),_=cnt[n].most_common(1)[0]
        if a=='' : a='void'
        out.append(f"{'s32' if r == 'M2C_UNK' else r} {n}({a});")
    else: out.append(f'void {n}(void);  // no prototype found: set arity/return from the asm')
open(sys.argv[2],'w').write('\n'.join(out)+'\n')
print(sum(1 for o in out if 'MISSING' in o),'missing')
