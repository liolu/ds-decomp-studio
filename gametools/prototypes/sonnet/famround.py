"""famround.py - idea 6: one Sonnet gets a whole FAMILY of look-alike unmatched functions, finds the shared trick.

    cd projets/<game>
    python <sonnet>/famround.py list [--min 3] [--with-matched]   # families of this game's unmatched functions
    python <sonnet>/famround.py brief FAM [-k 4]                   # build/sonnet/fam/<FAM>/brief.md
    python <sonnet>/famround.py briefs [-n 5]                      # the n best families at once
    python <sonnet>/famround.py ingest FAM                         # judge inbox/NAME.c + replay rules/<id>.py on all members

Families come from techtags.sqlite (techtag.py build: same skeleton = same instructions with registers/immediates
collapsed, over all games). A family of blocked functions (all members unmatched, or matched members whose C did not
transplant: clone_match failed) usually shares one source trick: when 8 functions resist the same way, the cause is
the same. The brief gives the model 3-4 members side by side (asm + best miss + its diff), the C of a matched member
if there is one, and asks for TWO things: C for the members (inbox/NAME.c), and the general trick as a rewrite rule
(distill.py format, rules/<id>.py), which `ingest` replays on every member's best near miss, then on any game.
"""
import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

TT = common.WORKSPACE / "techtags.sqlite"


def con():
    return sqlite3.connect(TT, timeout=30)


def families(game, min_members=3, with_matched=False):
    c = con()
    rows = c.execute("SELECT name, size, matched, skel, shape FROM funcs WHERE game=? AND mode='arm'", (game,)).fetchall()
    by = {}
    for name, size, matched, skel, shape in rows:
        if not skel:
            continue
        by.setdefault(skel, []).append((name, size, matched))
    out = []
    w = common.wb()

    def still_unmatched(n):  # techtags.sqlite can be older than src/: ask the game itself
        try:
            common.module_of(n)
            return not w.covered(w.function(n)["addr"])
        except (Exception, SystemExit):  # noqa: BLE001
            return False
    for skel, mem in by.items():
        un = [m for m in mem if not m[2]]
        if len(un) < min_members:
            continue
        un = [m for m in un if still_unmatched(m[0])]
        done = [m for m in mem if m[2]]
        if len(un) < min_members or (done and not with_matched):
            continue
        fid = "f" + hashlib.sha1(skel.encode()).hexdigest()[:8]
        out.append({"fam": fid, "skel": skel, "unmatched": [m[0] for m in un], "matched": [m[0] for m in done],
                    "size": max(m[1] for m in un), "score": len(un) * (2 if done else 1)})
    out.sort(key=lambda f: (-f["score"], f["size"]))
    return out


def fam_by_id(fid):
    game = common.game_dir().name
    for f in families(game, 2, True):
        if f["fam"] == fid:
            return f
    raise SystemExit(f"no family {fid}")


def best_miss(name):
    try:
        c = sqlite3.connect(common.WORKSPACE / "missdb.sqlite", timeout=30)
        r = c.execute("SELECT code, diffs, profile FROM misses WHERE game=? AND func=? AND status='near' ORDER BY diffs LIMIT 1",
                      (common.game_dir().name, name)).fetchone()
        return r
    except sqlite3.Error:
        return None


def cmd_list(a):
    fs = families(common.game_dir().name, a.min, a.with_matched)
    common.jdump(common.out_dir("fam") / "families.json", fs)
    for f in fs[:a.n]:
        print(f"{f['fam']}  {len(f['unmatched'])} unmatched  {len(f['matched'])} matched  size<={f['size']}  e.g. {', '.join(f['unmatched'][:4])}")
    print(len(fs), "families")


def write_brief(f, k):
    import linediff
    w = common.wb()
    d = common.out_dir("fam") / f["fam"]
    (d / "inbox").mkdir(parents=True, exist_ok=True)
    out = [f"# family brief {f['fam']}: {len(f['unmatched'])} unmatched functions with the SAME instruction skeleton", "",
           "They were all compiled from very similar C. Find what they share and why the current drafts miss.",
           "Deliver BOTH:",
           f"1. for as many members as you can, a complete C file `{(d / 'inbox').as_posix()}/<NAME>.c` (judge it",
           "   with `python ../../studio/gametools/workbench.py judge NAME FILE.c` from the game folder, iterate);",
           f"2. the shared trick as a rewrite rule `{(Path(__file__).resolve().parent / 'rules').as_posix()}/<id>.py`:",
           "   `ID`, `DESC`, `def rewrite(src: str, name: str) -> list[str]` (one variant per place it applies, pure",
           "   text/regex, standard library, never raises). It is replayed on every member and on all other games.",
           "Plain C only (no asm, no new #define/#pragma).", "",
           "all unmatched members: " + ", ".join(f["unmatched"][:60]), ""]
    if f["matched"]:
        out.append("matched members (their C is in src/, read it): " + ", ".join(f["matched"][:10]))
        for m in f["matched"][:1]:
            try:
                common.module_of(m)
                p = w.covered(w.function(m)["addr"])
                if p:
                    body = common.func_body((common.game_dir() / p).read_text(encoding="utf-8", errors="replace"), m)
                    out += ["", f"## matched member {m} ({p})", "```c", (body or "")[:4000], "```"]
            except (Exception, SystemExit):  # noqa: BLE001
                pass
    for name in f["unmatched"][:k]:
        try:
            common.module_of(name)
            asm = (w.am.function_asm(name) or "")[:5000]
        except (Exception, SystemExit):  # noqa: BLE001
            continue
        out += ["", f"## {name}", "```asm", asm, "```"]
        bm = best_miss(name)
        src = bm[0] if bm else (w.starting_draft(name)[0] or "")
        out += [f"best miss so far ({bm[1]} diffs, profile {bm[2]}):" if bm else "draft:", "```c", src[:4000], "```"]
        if bm:
            try:
                txt, _ = linediff.explain(name, src, bm[2])
                out += ["where it is wrong:", "```", txt[:3000], "```"]
            except (Exception, SystemExit):  # noqa: BLE001
                pass
    (d / "brief.md").write_text("\n".join(out), encoding="utf-8")
    common.jdump(d / "family.json", f)
    return d / "brief.md"


def cmd_brief(a):
    print(write_brief(fam_by_id(a.fam), a.k))


def cmd_briefs(a):
    fs = families(common.game_dir().name, a.min, a.with_matched)
    for f in fs[:a.n]:
        print(write_brief(f, a.k))


def cmd_ingest(a):
    import distill
    w = common.wb()
    d = common.out_dir("fam") / a.fam
    f = json.loads((d / "family.json").read_text(encoding="utf-8"))
    resf = common.out_dir("fam") / "results.json"
    res = json.loads(resf.read_text(encoding="utf-8")) if resf.exists() else {}
    m = common.out_dir("fam") / "match"
    m.mkdir(exist_ok=True)

    def take(name, src, how):
        common.module_of(name)
        r = w.judge(name, src)
        if r and r["match"]:
            (m / f"{name}.c").write_text(src, encoding="utf-8", newline="\n")
            res[name] = {"status": "match", "match": True, "profile": r["profile"], "how": how, "k": [0, 0]}
            print("MATCH", name, how, flush=True)
            return True
        return False

    for p in sorted((d / "inbox").glob("*.c")):
        take(p.stem, p.read_text(encoding="utf-8", errors="replace"), "inbox")
    rules = distill.load_llm_rules()
    for name in f["unmatched"]:
        if name in res:
            continue
        bm = best_miss(name)
        src = bm[0] if bm else None
        if not src:
            continue
        for rid, fn in rules:
            try:
                vs = fn(src, name)[:10]
            except Exception:  # noqa: BLE001
                vs = []
            if any(take(name, v, f"rule:{rid}") for v in vs):
                break
    common.jdump(resf, res)
    print(sum(1 for n in f["unmatched"] if n in res), "of", len(f["unmatched"]), "members matched")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("list", "brief", "briefs", "ingest"):
        p = sub.add_parser(c)
        if c in ("brief", "ingest"):
            p.add_argument("fam")
        p.add_argument("--min", type=int, default=3)
        p.add_argument("--with-matched", action="store_true")
        p.add_argument("-n", type=int, default=20)
        p.add_argument("-k", type=int, default=4)
    a = ap.parse_args()
    {"list": cmd_list, "brief": cmd_brief, "briefs": cmd_briefs, "ingest": cmd_ingest}[a.cmd](a)


if __name__ == "__main__":
    main()
