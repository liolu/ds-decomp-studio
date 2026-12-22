#!/usr/bin/env python3
"""sibhint.py - find PARTIAL siblings of unmatched functions among the matched ones (no judging, seconds).

sibmatch.py / hunt.py sibs transplant a whole matched function when the whole shape is >= 85 % alike. In Sims 2 round
o4 the giant functions were matched by agents who found by hand a matched function that shares only PART of the code
(func_ov010_0214dbcc: the stepA of src/auto/func_ov010_0214d18c.c became one branch of a case) or the same callees and
struct style (020a639c <- func_020a5e40, 0209fa4c <- func_0200367c, 0205d35c <- func_02054564). This tool finds them:

  1. shared instruction blocks: mnemonic 8-grams indexed over every matched function, then difflib matching blocks
     (>= --min-block instructions) on the best candidates: which target lines a donor covers, and where in the donor;
  2. shared callees (bl targets) and shared pool symbols (globals), the "same family" signal.

    python sibhint.py NAME [NAME ...]          # print the top siblings of these functions
    python sibhint.py --unmatched [--json F]   # every unmatched function (default F = build/hunt/sibhint.json)
    python sibhint.py --lists DIR              # add `siblings=src1,src2,src3` to every line of DIR/list*.txt

Run from the game dir. Reads build/hunt/shapes.json through hunt.shapes() (rebuilt when the asm is newer).
"""
import argparse
import difflib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt as H  # noqa: E402
from project import ROOT  # noqa: E402

K = 8
COMMON = {"bl", "blx"}  # not used for weighting yet; kept for clarity


def src_index():
    """function name -> source file in src/ (definition at line start)."""
    idx = {}
    defn = re.compile(r"^[A-Za-z_][\w \*]*?\b((?:func|__sinit)_\w+)\s*\([^;{]*\)\s*\{", re.M)
    for p in list((ROOT / "src").rglob("*.c")) + list((ROOT / "src").rglob("*.cpp")):
        try:
            t = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in defn.finditer(t):
            idx.setdefault(m.group(1), p.relative_to(ROOT).as_posix())
    return idx


def shingles(mn):
    return {tuple(mn[i:i + K]) for i in range(len(mn) - K + 1)}


class Index:
    def __init__(self, sh, matched):
        self.sh = sh
        self.donors = [n for n in matched if n in sh and len(sh[n][0]) >= K]
        self.inv = defaultdict(list)
        for n in self.donors:
            for s in shingles(self.sh[n][0]):
                self.inv[s].append(n)
        self.calls = defaultdict(set)
        self.data = defaultdict(set)
        for n in self.donors:
            for c in sh[n][1]:
                self.calls[c].add(n)
            for d in sh[n][2]:
                self.data[d].add(n)

    def query(self, name, top=3, min_block=12, cand=25):
        mn, bls, words = self.sh[name][0], self.sh[name][1], self.sh[name][2]
        hits = Counter()
        for s in shingles(mn):
            ds = self.inv.get(s)
            if ds and len(ds) < 400:  # skip ubiquitous prologue/epilogue shapes
                for d in ds:
                    hits[d] += 1
        callc = Counter()
        for c in bls:
            ds = self.calls.get(c, ())
            if 0 < len(ds) < 60:  # a callee everybody calls says nothing
                for d in ds:
                    callc[d] += 1
        datac = Counter()
        for w in words:
            ds = self.data.get(w, ())
            if 0 < len(ds) < 60:
                for d in ds:
                    datac[d] += 1
        pool = [d for d, _ in hits.most_common(cand)]
        pool += [d for d, _ in callc.most_common(10) if d not in pool]
        pool += [d for d, _ in datac.most_common(10) if d not in pool]
        res = []
        sm = difflib.SequenceMatcher(None, autojunk=False)
        sm.set_seq2(mn)
        for d in pool:
            if d == name:
                continue
            sm.set_seq1(self.sh[d][0])
            blocks = [b for b in sm.get_matching_blocks() if b.size >= min_block]
            cov = sum(b.size for b in blocks)
            score = cov + 15 * callc[d] + 10 * datac[d]
            if score <= 0:
                continue
            res.append({
                "donor": d, "score": score, "covered": cov, "target_len": len(mn), "donor_len": len(self.sh[d][0]),
                "shared_calls": callc[d], "shared_data": datac[d],
                # target instruction range <- donor instruction range, biggest first
                "blocks": [[b.b, b.b + b.size, b.a, b.a + b.size] for b in sorted(blocks, key=lambda b: -b.size)[:4]],
            })
        res.sort(key=lambda r: -r["score"])
        return res[:top]


def fmt(name, rows, srcs):
    out = [f"{name} ({rows[0]['target_len'] if rows else '?'} instructions)"]
    for r in rows:
        bl = ", ".join(f"t{a}-{b}<=d{c}-{e}" for a, b, c, e in r["blocks"][:3])
        out.append(f"  {r['donor']:28s} {srcs.get(r['donor'], '?'):45s} covers {r['covered']}/{r['target_len']} "
                   f"calls {r['shared_calls']} data {r['shared_data']}  {bl}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--unmatched", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--lists")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--min-block", type=int, default=12)
    a = ap.parse_args()
    sh = H.shapes()
    matched = H.matched_names()
    srcs = src_index()
    idx = Index(sh, [n for n in matched if n in srcs])
    if a.lists:
        files = sorted(Path(a.lists).glob("list*.txt"))
        names = {l.split()[0] for f in files for l in f.read_text(encoding="utf-8").splitlines() if l.strip()}
    elif a.unmatched:
        names = sorted(n for n in sh if n not in matched)
    else:
        names = a.names
    allres = {}
    for n in names:
        if n not in sh:
            print(f"{n}: not in shapes.json")
            continue
        rows = idx.query(n, a.top, a.min_block)
        for r in rows:
            r["source"] = srcs.get(r["donor"])
        allres[n] = rows
        if not a.lists and not a.unmatched:
            print(fmt(n, rows, srcs))
    if a.unmatched:
        f = Path(a.json or ROOT / "build" / "hunt" / "sibhint.json")
        f.write_text(json.dumps(allres, indent=1), encoding="utf-8")
        good = sum(1 for r in allres.values() if r and r[0]["covered"] >= 0.3 * r[0]["target_len"])
        print(f"{len(allres)} functions -> {f} ({good} with a donor covering >= 30 %)")
    if a.lists:
        for f in sorted(Path(a.lists).glob("list*.txt")):
            lines = []
            for l in f.read_text(encoding="utf-8").splitlines():
                t = l.split()
                if t and t[0] in allres and "siblings=" not in l:
                    s = ",".join(r["source"] for r in allres[t[0]] if r.get("source"))
                    l += f" siblings={s}" if s else ""
                lines.append(l)
            f.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"siblings added to {len(allres)} functions in {a.lists}")


if __name__ == "__main__":
    main()
