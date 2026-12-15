"""oamport.py IN.c OUT.c : port the func_ov121_020eb3e0 MATCH shape onto an OAM-packing draft of the same family.

Closed func_ov117_020e5228 (45 -> 0 diffs) on 2026-12-15 (r60 c29).
Input = the r60 drafts of this family (static inline setattr(o, x, y, prio, eff, shp, cn, cp), loop
`cnt = G.cells[cell].count; s = G.cells[cell].start; t = s; for (k...) { [if (k >= 16) break;] f = ...; e = ...;
setattr(...); t++; }`). Rewrites:
  1. setattr takes (sz, shape) and builds the shape word in a MULTI-DEF local (u32 s = sz << 14; s |= shape << 30;):
     emitted at its statement, it fixes the pre-RA pressure-mode tie order (see mwcc_ra/NOTES.md, postsched.py).
  2. the frame loop becomes the 3e0 shape: k = 0; fcnt = count; f = start; base2 = f; for (; k < fcnt; k++)
     { a = &srcs[f].f; f++; x/y/tile through srcs[base2 + k] }.
  3. the locals are re-declared in the 3e0 order (f before fcnt, all s32, cell u16).
"""
import re, sys

src = open(sys.argv[1]).read()
src = src.replace('u32 eff, u32 shp, s32 cn, s32 cp) {',
                  'u32 eff, u32 sz, u32 shape, s32 cn, s32 cp) {\n    u32 s = sz << 14;\n    s |= shape << 30;')
src = src.replace('((shp | (y', '((s | (y')
m = re.search(r'(void (\w+)\(s32 x, s32 y, s32 anim, s32 prio\) \{\n)(.*?\n)(\n    anim--;.*?\n    cell = (\w+)\.frames\[start \+ j\]\.cell;\n)(.*)\Z',
              src, re.S)
if not m:
    sys.exit('shape not recognized')
G = m.group(5)
loop = m.group(6)
brk = '        if (k >= 0x10) {\n            break;\n        }\n' if re.search(r'if \(k >= (0x10|16)\)', loop) else ''
tile = re.search(r'tile \+ (0x[0-9a-fA-F]+|\d+)\) / 2', loop).group(1)
decls = ''.join(f'    {d};\n' for d in ['s32 start', 's32 n', 's32 i', 's32 sum', 's32 r', 's32 acc', 's32 j', 'u16 cell',
                                           's32 f', 's32 fcnt', 's32 base2', 's32 k', 'Flg *a'])
body = f'''    k = 0;
    fcnt = {G}.cells[cell].count;
    f = {G}.cells[cell].start;
    base2 = f;
    for (; k < fcnt; k++) {{
{brk}        a = &{G}.srcs[f].f; f++;
        setattr(&{G}.oam[k], x + {G}.srcs[base2 + k].x, y + {G}.srcs[base2 + k].y, prio, ((u32) a->hf << 28) | ((u32) a->vf << 29), (u32) a->sz, (u32) a->shape, ({G}.srcs[base2 + k].tile + {tile}) / 2, a->pal + 10);
    }}
    {G}.count = k;
}}
'''
open(sys.argv[2], 'w').write(src[:m.start()] + m.group(1) + decls + m.group(4) + body)
