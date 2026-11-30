"""profrec_free.py [--apply] : give the -profile name records back, when the data chain swallowed them.

The data chain (datagen, fieldgap...) delinks every .data gap into C files. When it runs BEFORE profrename/profpad (a
new region version: HoM USA/JP 2026-11-29), the name records of the -profile functions end up inside big data files
(src/data/ovNNN_data_ADDR.c). A -profile function's own TU defines its record, so integrating it duplicates those
bytes: every such function fails the build ("(build)", the data file blamed) and submit-many drops them one by one.
The EU project ran profrename first, so its records got their own files (profrec.py) and release() frees them.

This lists the src/data files of the overlays whose delinks ranges overlap a record (build/profnames.json) of a
function that is not matched yet, and with --apply removes them (file + delinks entry). Then run, in order:
profpad.py (end4), profrec.py (one file per record), datagen.py (the rest of each freed gap), configure, delink_fix,
verify, and the data chain tail (datagap/datasplit/bsssplit, fieldgap) when the gaps need it.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import project  # noqa: E402
import hunt  # noqa: E402

ENTRY = re.compile(r"^(src/data/\S+\.c):\n((?:[ \t]+\S.*\n?)*)", re.M)
RANGE = re.compile(r"(\.\w+)\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--mods', default='', help='only these overlays (comma separated, e.g. ov000,ov003,ov109)')
    a = ap.parse_args()
    want = {m.strip() for m in a.mods.split(',') if m.strip()}
    prof = json.loads((project.ROOT / 'build' / 'profnames.json').read_text(encoding='utf-8'))
    unmatched = set(hunt.unmatched_sizes()) - hunt.matched_names()
    recs = [(v['rec'][0], v.get('end4', v['rec'][1])) for n, v in prof.items() if n in unmatched]
    recs.sort()
    total, files = 0, []
    for d in sorted((project.ARM9 / 'overlays').glob('ov*')):
        if want and d.name not in want:
            continue
        dl = d / 'delinks.txt'
        t = dl.read_text(encoding='utf-8')
        drop = []
        for m in ENTRY.finditer(t):
            rel, body = m.group(1), m.group(2)
            if '_profrec_' in rel:
                continue
            for sec, s, e in RANGE.findall(body):
                s, e = int(s, 16), int(e, 16)
                if sec == '.data' and any(rs < e and s < re_ for rs, re_ in recs):
                    drop.append(rel)
                    break
        if not drop:
            continue
        files += drop
        if a.apply:
            for rel in drop:
                t = re.sub(r"\n" + re.escape(rel) + r":\n(?:[ \t]+\S.*\n?)*", "\n", t)
                p = project.ROOT / rel
                if p.exists():
                    p.unlink()
            dl.write_text(t.rstrip("\n") + "\n", encoding='utf-8', newline='\n')
        total += len(drop)
        print(f'{d.name}: {len(drop)} data files overlap a record')
    print(f'{total} data files {"removed" if a.apply else "would be removed (--apply)"} for {len(recs)} records')


if __name__ == '__main__':
    main()
