"""twinport.py OUT --from DONOR_DIR : port donor files to the unmatched functions that have the same code shape.

Pairs each unmatched function of this project (main module) with the donor's matched function of the same
template fingerprint (clone_match.shapes: registers and opcodes kept, immediates masked), when that pair is unique
both ways, whatever the names. The donor file is renamed (function name, then every symbol through the
relocations paired by offset, portsame.rename_map) and written to OUT/NAME.c|.cpp + OUT/miss.json, ready for
`prototypes/immfix.py OUT` (which also fixes the constants) and `workbench.py submit-many OUT/fixed`.
Why (Sims 2 JP, 2026-12-22): after portsame --pair-order, 56 functions still had an EU twin under another name
(code moved, so the position pairing failed). Technique id: twin-port.
"""
import argparse, json, re, sys
from collections import defaultdict
from pathlib import Path

GT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GT)); sys.path.insert(0, str(GT / 'prototypes'))
import clone_match as cm  # noqa: E402
import portsame as ps  # noqa: E402

MARK = re.compile(r'/\*\s*compiler:\s*([^*]+?)\s*\*/')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out'); ap.add_argument('--from', dest='frm', required=True)
    a = ap.parse_args()
    donor = Path(a.frm).resolve()
    here, eu = cm.Image(cm.ROOT), cm.Image(donor)
    hm, em = here.matched(), eu.matched()
    um = [n for n in here.funcs if n not in hm]
    by = defaultdict(list)
    for n in em:
        by[cm.shapes(eu.code(n))[1]].append(n)
    hs = defaultdict(list)
    for n in um:
        hs[cm.shapes(here.code(n))[1]].append(n)
    dver = sorted(p.name for p in (donor / 'config').iterdir() if (p / 'arm9').is_dir())[0]
    import project
    dl, hl = ps.Layout(donor / 'config' / dver / 'arm9'), ps.Layout(project.ARM9)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    meta, skipped = {}, defaultdict(int)
    for t, names in hs.items():
        if len(names) != 1 or len(by.get(t, [])) != 1:
            skipped['not unique' if t in by else 'no twin'] += len(names)
            continue
        n, e = names[0], by[t][0]
        f = donor / em[e]
        text = f.read_text(encoding='utf-8', errors='replace').lstrip('\ufeff')
        mp = ps.rename_map(dl, hl, e, n)
        if mp is None:
            skipped['relocations differ'] += 1
            continue
        mp = dict(mp); mp[e] = n
        text = re.sub(r'\b(' + '|'.join(map(re.escape, sorted(mp, key=len, reverse=True))) + r')\b',
                      lambda x: mp[x.group(1)], text)
        m = MARK.match(text.split('\n', 1)[0])
        prof = ' '.join(m.group(1).split()) if m else ' '.join(eu.profile(em[e]).split())
        (out / f'{n}{f.suffix}').write_text(text, encoding='utf-8', newline='\n')
        meta[n] = {'profile': prof, 'donor': e}
    (out / 'miss.json').write_text(json.dumps(meta, indent=0), encoding='utf-8')
    print(f'{len(meta)} twins written to {out}; skipped {dict(skipped)}')


if __name__ == '__main__':
    main()
