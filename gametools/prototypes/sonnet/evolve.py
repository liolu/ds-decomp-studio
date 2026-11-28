"""evolve.py - idea 2: a POPULATION of C versions per function, LLM children + mechanical mutations + crossover.

    cd projets/<game>
    python <sonnet>/evolve.py init NAME [--from FILE.c ...]   # gen 0: draft, best missdb misses, hunt best, near
    python <sonnet>/evolve.py run NAME [--gens 6] [-j 6]      # mechanical generations (mutations + crossover)
    python <sonnet>/evolve.py brief NAME [-k 4]               # prompt for a Sonnet: the k best parents + linediff
    python <sonnet>/evolve.py ingest NAME                     # judge build/sonnet/evolve/NAME/inbox/*.c
    python <sonnet>/evolve.py show NAME
    python <sonnet>/evolve.py batch [--src build/auto/near] [-n 30] [--gens 4]   # init + run on many

An agent iterating alone on one C keeps one line of thought; here the score (judge diffs, one fixed profile) ranks a
population (build/sonnet/evolve/NAME/pop.json, every C kept on disk). One round =
  1. mechanical children of the best parents: adjacent declaration swap, adjacent statement swap, volatile on/off on
     a declaration, s32/int/u32 swap on a declaration, the auto rules of distill.py; and CROSSOVER of two parents
     (difflib blocks of their lines, each block from one parent);
  2. (orchestrator) `brief` -> a Sonnet writes 4-8 children into inbox/ -> `ingest`. The brief gives each parent
     with its linediff.py explanation, so the model sees WHERE each parent is wrong and can combine them.
Elitism: the population keeps the best 24 distinct C. A match is written to build/sonnet/evolve/match/NAME.c +
results.json (submit-many format).
"""
import argparse
import difflib
import hashlib
import json
import random
import re
import sqlite3
import sys
import time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

KEEP = 24
RANK = {"match": 0, "near": 1, "size": 2, "compile": 3, "refused": 4, "error": 5}


def h(s):
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def fdir(name):
    d = common.out_dir("evolve") / name
    (d / "c").mkdir(parents=True, exist_ok=True)
    (d / "inbox").mkdir(exist_ok=True)
    return d


def load(name):
    p = fdir(name) / "pop.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"profile": None, "pop": [], "seen": [], "gen": 0}


def save(name, st):
    st["pop"].sort(key=lambda x: (RANK[x["status"]], x.get("diffs", 9999)))
    st["pop"] = st["pop"][:KEEP]
    common.jdump(fdir(name) / "pop.json", st)


def src_of(name, ind):
    return (fdir(name) / "c" / f"{ind['h']}.c").read_text(encoding="utf-8")


# ---------------------------------------------------------------- mutations (one place each)

DECL = re.compile(r"^\s+(?:volatile\s+|const\s+|unsigned\s+|signed\s+|struct\s+)*\w+[\s\*]+\w+(\[[^\]]*\])?(\s*=[^;]*)?;\s*$")
STMT = re.compile(r"^\s+[^{}#/\s][^{}]*;\s*$")


def mut_decl_swap(src, rnd):
    L = src.splitlines()
    idx = [i for i in range(len(L) - 1) if DECL.match(L[i]) and DECL.match(L[i + 1])]
    if not idx:
        return None
    i = rnd.choice(idx)
    L[i], L[i + 1] = L[i + 1], L[i]
    return "\n".join(L) + "\n"


def mut_stmt_swap(src, rnd):
    L = src.splitlines()
    idx = [i for i in range(len(L) - 1) if STMT.match(L[i]) and STMT.match(L[i + 1]) and not DECL.match(L[i])
           and not DECL.match(L[i + 1]) and not re.search(r"\breturn\b", L[i] + L[i + 1])
           and len(L[i]) - len(L[i].lstrip()) == len(L[i + 1]) - len(L[i + 1].lstrip())]
    if not idx:
        return None
    i = rnd.choice(idx)
    L[i], L[i + 1] = L[i + 1], L[i]
    return "\n".join(L) + "\n"


def mut_volatile(src, rnd):
    L = src.splitlines()
    idx = [i for i in range(len(L)) if DECL.match(L[i])]
    if not idx:
        return None
    i = rnd.choice(idx)
    L[i] = L[i].replace("volatile ", "", 1) if "volatile " in L[i] else re.sub(r"^(\s+)", r"\1volatile ", L[i], count=1)
    return "\n".join(L) + "\n"


def mut_type(src, rnd):
    L = src.splitlines()
    idx = [i for i in range(len(L)) if DECL.match(L[i]) and re.search(r"\b(s32|int|u32|s16|u16|s8|u8)\b", L[i])]
    if not idx:
        return None
    i = rnd.choice(idx)
    fam = {"s32": ["int", "u32"], "int": ["s32", "u32"], "u32": ["s32", "int"], "s16": ["u16", "s32"],
           "u16": ["s16", "u32"], "s8": ["u8", "s32"], "u8": ["s8", "u32"]}
    m = re.search(r"\b(s32|int|u32|s16|u16|s8|u8)\b", L[i])
    L[i] = L[i][:m.start()] + rnd.choice(fam[m.group(1)]) + L[i][m.end():]
    return "\n".join(L) + "\n"


def mut_rule(src, rnd, name):
    import distill
    rp = common.out_dir("distill") / "auto_rules.json"
    if not rp.exists():
        return None
    rules = json.loads(rp.read_text(encoding="utf-8"))[:60]
    for _ in range(6):
        vs = distill.auto_variants(src, rnd.choice(rules)) if rules else []
        if vs:
            return rnd.choice(vs)
    return None


def crossover(a, b, rnd):
    la, lb = a.splitlines(), b.splitlines()
    out = []
    sm = difflib.SequenceMatcher(None, la, lb, autojunk=False)
    changed = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            out += la[i1:i2]
        elif rnd.random() < 0.5:
            out += la[i1:i2]
        else:
            out += lb[j1:j2]
            changed += 1
    return "\n".join(out) + "\n" if changed else None


MUTS = [mut_decl_swap, mut_stmt_swap, mut_volatile, mut_type]


# ---------------------------------------------------------------- judging (process pool)

_w = None


def _init():
    global _w
    import blockmap
    blockmap.idle()
    _w = common.wb()


def _judge(job):
    name, src, prof = job
    try:
        common.module_of(name)
        r = _w.judge(name, src, prof)
        return src, (r or {"status": "error"})
    except (Exception, SystemExit) as e:  # noqa: BLE001
        return src, {"status": "error", "err": str(e)[:200]}


def add_results(name, st, results, origin):
    d = fdir(name)
    seen = set(st["seen"])
    best_before = st["pop"][0].get("diffs", 9999) if st["pop"] else 9999
    for src, r in results:
        k = h(src)
        if k in seen:
            continue
        seen.add(k)
        (d / "c" / f"{k}.c").write_text(src, encoding="utf-8", newline="\n")
        ind = {"h": k, "status": r.get("status", "error"), "diffs": r.get("diffs", 9999) if r.get("status") != "match" else 0,
               "origin": origin, "gen": st["gen"]}
        if r.get("profile"):
            st["profile"] = st["profile"] or r["profile"]
        st["pop"].append(ind)
        if r.get("match"):
            m = common.out_dir("evolve") / "match"
            m.mkdir(exist_ok=True)
            (m / f"{name}.c").write_text(src, encoding="utf-8", newline="\n")
            resf = common.out_dir("evolve") / "results.json"
            res = json.loads(resf.read_text(encoding="utf-8")) if resf.exists() else {}
            res[name] = {"status": "match", "match": True, "profile": r["profile"], "origin": origin, "k": [0, 0]}
            common.jdump(resf, res)
            print("MATCH", name, origin, flush=True)
    st["seen"] = sorted(seen)
    save(name, st)
    best = st["pop"][0] if st["pop"] else {}
    if best.get("diffs", 9999) < best_before:
        print(f"{name}: best {best_before} -> {best.get('diffs')} ({best.get('origin')})", flush=True)
    return best


def judge_many(name, srcs, prof, j):
    jobs = [(name, s, prof) for s in dict.fromkeys(srcs)]
    if j <= 1 or len(jobs) < 3:
        _init()
        return [_judge(x) for x in jobs]
    with Pool(j, initializer=_init) as p:
        return p.map(_judge, jobs)


# ---------------------------------------------------------------- commands

def seeds(name, extra):
    w = common.wb()
    common.module_of(name)
    out = []
    s, _ = w.starting_draft(name)
    if s:
        out.append(s)
    g = common.game_dir()
    for p in [g / "build" / "auto" / "near" / f"{name}.c", g / "build" / "hunt" / "best" / f"{name}.c"] + [Path(x) for x in extra]:
        if p.exists():
            out.append(p.read_text(encoding="utf-8", errors="replace"))
    try:
        con = sqlite3.connect(common.WORKSPACE / "missdb.sqlite", timeout=30)
        out += [r[0] for r in con.execute("SELECT code FROM misses WHERE game=? AND func=? AND status='near' "
                                          "ORDER BY diffs LIMIT 6", (g.name, name))]
    except sqlite3.Error:
        pass
    return out


def cmd_init(a, name=None):
    name = name or a.name
    w = common.wb()
    common.module_of(name)
    if w.covered(w.function(name)["addr"]):
        raise SystemExit(f"{name} is already matched ({w.covered(w.function(name)['addr'])})")
    st = load(name)
    srcs = seeds(name, a.from_ or [])
    if not srcs:
        print(name, "no seed")
        return st
    _init()
    # profile: the one the best seed judges best with (all profiles once, on the first seed)
    first = _w.judge(name, srcs[0])
    prof = (first or {}).get("profile")
    st["profile"] = prof
    res = judge_many(name, srcs[1:], prof, a.j) + [(srcs[0], first or {"status": "error"})]
    best = add_results(name, st, res, "seed")
    print(name, "gen 0:", len(st["pop"]), "C, best", best.get("status"), best.get("diffs"), "profile", prof)
    return st


def cmd_run(a, name=None):
    name = name or a.name
    st = load(name)
    if not st["pop"]:
        st = cmd_init(a, name)
    rnd = random.Random(a.seed + st["gen"])
    for g in range(a.gens):
        st["gen"] += 1
        live = [x for x in st["pop"] if x["status"] in ("near", "size")]
        if not live or st["pop"][0]["status"] == "match":
            break
        parents = live[:6]
        kids = []
        for _ in range(a.kids):
            p = src_of(name, rnd.choice(parents[:3] if rnd.random() < 0.7 else parents))
            r = rnd.random()
            if r < 0.25 and len(parents) > 1:
                c = crossover(p, src_of(name, rnd.choice(parents)), rnd)
            elif r < 0.4:
                c = mut_rule(p, rnd, name)
            else:
                c = rnd.choice(MUTS)(p, rnd)
                if c and rnd.random() < 0.3:  # two mutations
                    c = rnd.choice(MUTS)(c, rnd) or c
            if c and h(c) not in st["seen"]:
                kids.append(c)
        res = judge_many(name, kids, st["profile"], a.j)
        best = add_results(name, st, res, f"mech{st['gen']}")
        print(f"{name} gen {st['gen']}: {len(kids)} kids, best {best.get('status')} {best.get('diffs')}", flush=True)
        if best.get("status") == "match":
            break
    return st


def cmd_brief(a):
    import linediff
    st = load(a.name)
    live = [x for x in st["pop"] if x["status"] in ("near", "size")][:a.k]
    out = [f"# evolve brief: {a.name} (profile {st['profile']}), generation {st['gen']}", "",
           "Below are the best C versions so far, each with WHERE it is still wrong (per C line). Different parents",
           "are often right in different places: combine them, and fix what none of them gets right.",
           f"Write 4 to 8 NEW complete C files (the whole file, same includes) into `{(fdir(a.name) / 'inbox').as_posix()}/`",
           "named child1.c, child2.c, ... Each child should try a DIFFERENT idea; say the idea in a first-line comment.",
           "Plain C only (no asm, no new #define/#pragma). Do not judge yourself: `evolve.py ingest` does it.", ""]
    for i, ind in enumerate(live):
        s = src_of(a.name, ind)
        try:
            txt, _ = linediff.explain(a.name, s, st["profile"])
        except (Exception, SystemExit) as e:  # noqa: BLE001
            txt = f"(linediff failed: {e})"
        out += [f"## parent {i + 1}: {ind['diffs']} diffs ({ind['origin']})", "", "```c", s.strip(), "```", "",
                "```", txt, "```", ""]
    p = fdir(a.name) / "brief.md"
    p.write_text("\n".join(out), encoding="utf-8")
    print(p)


def cmd_ingest(a):
    st = load(a.name)
    st["gen"] += 1
    inbox = fdir(a.name) / "inbox"
    files = sorted(inbox.glob("*.c"))
    # a child may need another profile than the population's (the model can find -pid, -O2...): all profiles
    res = judge_many(a.name, [f.read_text(encoding="utf-8", errors="replace") for f in files], None, a.j)
    for _src, r in res:
        if r.get("status") in ("near", "match") and r.get("profile") and r["profile"] != st["profile"]:
            print("  profile", r["profile"], "for a child (population had", st["profile"], ")")
    for src, r in res:
        print(f"  {r.get('status')} {r.get('diffs', '')}  {src.splitlines()[0][:100] if src else ''}")
    best = add_results(a.name, st, res, f"llm{st['gen']}")
    done = inbox.parent / f"inbox_done_{st['gen']}"
    done.mkdir(exist_ok=True)
    for f in files:
        f.replace(done / f.name)
    print(a.name, "best", best.get("status"), best.get("diffs"), best.get("origin"))


def cmd_show(a):
    st = load(a.name)
    print(a.name, "profile", st["profile"], "gen", st["gen"], "seen", len(st["seen"]))
    for x in st["pop"][:12]:
        print(f"  {x['status']:7} {x.get('diffs'):>5}  {x['origin']:8} {x['h']}")


def cmd_batch(a):
    srcd = common.game_dir() / a.src
    names = [p.stem for p in sorted(srcd.glob("*.c"))][:a.n]
    t0 = time.time()
    summary = {}
    for n in names:
        try:
            common.module_of(n)
            w = common.wb()
            if w.covered(w.function(n)["addr"]):
                continue
            st = cmd_run(a, n)
            pop = st["pop"]
            seed = min((x.get("diffs", 9999) for x in pop if x["origin"] == "seed"), default=None)
            summary[n] = {"seed": seed, "best": pop[0].get("diffs") if pop else None,
                          "status": pop[0]["status"] if pop else None}
        except (Exception, SystemExit) as e:  # noqa: BLE001
            summary[n] = {"error": str(e)[:200]}
        common.jdump(common.out_dir("evolve") / "batch_summary.json", summary)
    better = sum(1 for v in summary.values() if v.get("best") is not None and v.get("seed") is not None and v["best"] < v["seed"])
    matches = sum(1 for v in summary.values() if v.get("status") == "match")
    print(f"{len(summary)} functions, {better} improved, {matches} matched, {time.time() - t0:.0f}s")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("init", "run", "brief", "ingest", "show", "batch"):
        p = sub.add_parser(c)
        if c != "batch":
            p.add_argument("name")
        p.add_argument("-j", type=int, default=6)
        p.add_argument("--from", dest="from_", nargs="*")
        p.add_argument("--gens", type=int, default=6)
        p.add_argument("--kids", type=int, default=24)
        p.add_argument("--seed", type=int, default=1)
        p.add_argument("-k", type=int, default=4)
        p.add_argument("--src", default="build/auto/near")
        p.add_argument("-n", type=int, default=30)
    a = ap.parse_args()
    {"init": cmd_init, "run": cmd_run, "brief": cmd_brief, "ingest": cmd_ingest, "show": cmd_show,
     "batch": cmd_batch}[a.cmd](a)


if __name__ == "__main__":
    main()
