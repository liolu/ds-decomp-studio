"""hdrlift.py SRC.c OUT.c [--ov ovNNN] : moves a matched draft's local types and global externs into include/<ov>.h.

Rule R2 refuses `extern` of a global in a .c file. This tool takes the typedef blocks and the `extern` lines of
data symbols from the top of SRC.c, prefixes the type names with the overlay (G -> Ov113G) so the types of several
files can live in one header, adds what is not already there to include/<ov>.h (block by block, deduplicated by
name), and writes OUT.c: `#include "<ov>.h"` instead of the lifted lines, with the type names renamed.

It writes the header candidate to OUT.h next to OUT.c and does NOT touch include/: judge OUT.c with the candidate
copied in, then install it with `workbench.py header include/<ov>.h OUT.h` (which checks the whole ROM).
Run from the game folder. Prints JSON: header, types, externs, skipped (already in the header).
"""
import json
import re
import sys
from pathlib import Path

TYPEDEF = re.compile(r"^typedef\s+(struct|union|enum)\s*(\w*)\s*\{.*?^\}\s*(\w+)\s*;[ \t]*\n", re.S | re.M)
TYPEDEF1 = re.compile(r"^typedef\s+[^;{}\n]+?\b(\w+)\s*;[ \t]*\n", re.M)
EXTERN = re.compile(r"^extern\s+[^;(]*?\b((?:data|SDK|bss)_\w+|\w+_ov\d+_\w+)\s*((?:\[[^\]]*\])*)\s*;[ \t]*\n", re.M)


def main() -> None:
    a = sys.argv[1:]
    src, out = Path(a[0]), Path(a[1])
    ov = a[a.index("--ov") + 1] if "--ov" in a else None
    text = src.read_text(encoding="utf-8")
    if not ov:
        m = re.search(r"\b(?:func|data)_(ov\d+)_", text)
        ov = m.group(1) if m else None
    if not ov:
        print(json.dumps({"ok": False, "error": "no overlay found: pass --ov ovNNN"}))
        return
    pre = ov[0].upper() + ov[1:]  # Ov113
    hdr = Path("include") / f"{ov}.h"
    old = hdr.read_text(encoding="utf-8") if hdr.exists() else (
        f"/* {ov}: types and globals shared by its source files. */\n#ifndef {ov.upper()}_H\n#define {ov.upper()}_H\n\n"
        f"#include \"m2c.h\"\n\n#endif\n")

    blocks = [(m.start(), m.end(), m.group(3), m.group(2)) for m in TYPEDEF.finditer(text)]
    spans = [(s, e) for s, e, _, _ in blocks]
    for m in TYPEDEF1.finditer(text):
        if not any(s <= m.start() < e for s, e in spans) and "(" not in m.group(0):
            blocks.append((m.start(), m.end(), m.group(1), ""))
    names = {}
    for _, _, n, tag in blocks:
        names[n] = n if n.startswith(pre) else pre + n
        if tag and tag != n:
            names[tag] = tag if tag.startswith(pre) else pre + tag
    externs = [(m.start(), m.end(), m.group(1)) for m in EXTERN.finditer(text)]

    def rename(s: str) -> str:
        for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
            s = re.sub(rf"\b{re.escape(k)}\b", v, s)
        return s

    add, skipped, grown, conflicts = [], [], [], []
    for s, e, n, _ in sorted(blocks):
        body = rename(text[s:e])
        m = next((x for x in TYPEDEF.finditer(old) if x.group(3) == names[n]), None)
        if m and m.group(0) != body:
            ol, nl = m.group(0).splitlines()[:-1], body.splitlines()[:-1]
            if nl[:len(ol)] == ol:      # the new view only adds fields at the end: it replaces the old one
                old = old[:m.start()] + body + old[m.end():]
                grown.append(names[n])
            elif ol[:len(nl)] == nl:    # the header already has a longer view
                skipped.append(names[n])
            else:
                conflicts.append(names[n])
        elif m or re.search(rf"\b{re.escape(names[n])}\s*;", old):
            skipped.append(names[n])
        else:
            add.append(body)
    for s, e, sym in externs:
        if re.search(rf"\b{re.escape(sym)}\b", old):
            skipped.append(sym)
        else:
            add.append(rename(text[s:e]))
    cut = sorted([(s, e) for s, e, _, _ in blocks] + [(s, e) for s, e, _ in externs])
    body, last = [], 0
    for s, e in cut:
        body.append(text[last:s])
        last = e
    body.append(text[last:])
    c = rename("".join(body))
    inc = f'#include "{ov}.h"\n'
    c = re.sub(r'(#include "m2c.h"\n)', r"\1" + inc, c, count=1) if '#include "m2c.h"' in c else inc + c
    c = re.sub(r"\n{3,}", "\n\n", c)
    new = old
    if add:
        i = new.rstrip().rfind("#endif")
        new = new[:i].rstrip() + "\n\n" + f"/* from {src.parent.name} */\n" + "\n".join(x.rstrip() + "\n" for x in add) + "\n" + new[i:]
    out.write_text(c, encoding="utf-8", newline="\n")
    out.with_suffix(".h").write_text(new, encoding="utf-8", newline="\n")
    print(json.dumps({"ok": True, "header": str(hdr).replace("\\", "/"), "types": sorted(set(names.values())),
                      "externs": [x[2] for x in externs], "skipped": skipped, "grown": grown, "conflicts": conflicts}))


if __name__ == "__main__":
    main()
