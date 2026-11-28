"""router.py - idea 8: which function goes to which worker (Haiku / Sonnet / Opus / no-AI tool), by EXPECTED YIELD.

    cd projets/<game>
    python <sonnet>/router.py learn [--map map.json]     # history -> build/sonnet/router/arms.json (success per arm x bucket)
    python <sonnet>/router.py plan [--budget 200] [--seed 1]   # Thompson sampling -> queue_<arm>.txt per worker
    python <sonnet>/router.py show

History = the per-function technique journals (build/hunt/techlog/*.md: date | result | technique | diffs | profile
| note | file | by) + missdb's best diffs per function. An ARM is who worked: the `by` of the journal mapped to a model
(map.json: {"r3[3-9]": "sonnet", "r1[0-9]|r2[0-9]": "haiku", "opus": "opus"}: regex on `by` -> model; the default map
is the rounds this project ran, see DEFAULT_MAP) or a no-AI tool (technique ids `proto:*`, flagsweep, nearsweep...).
A function's BUCKET = size band x best-diffs band x attempts band. Per (arm, bucket): Beta(1 + matches, 1 + misses),
backed off to the arm's global rate when the bucket has < 5 tries. `plan` samples a success probability for every
(unmatched function, arm), divides by the arm's COST (tokens, rough: tool 0.05, haiku 1, sonnet 4, opus 20) and gives
each function to the arm with the best sampled value per cost; queue files feed agentfresh.py / agentnear.py /
the tools. Sampling (not the mean) keeps exploring arms with little history. Prototype: costs are guesses until the
rounds log their tokens.
"""
import argparse
import collections
import json
import random
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

COST = {"tool": 0.05, "haiku": 1.0, "sonnet": 4.0, "opus": 20.0, "agent": 2.0}
DEFAULT_MAP = {r"(?i)opus": "opus", r"(?i)sonnet|^r3[2-9]|^r4\d|r32s|rsel|rpaste": "sonnet",
               r"(?i)haiku|^r[1-2]?\d\b|^r[12]\d|^a\d+$": "haiku"}
TOOLS = re.compile(r"^(proto:|flagsweep|nearsweep|hunt-battery|profile-sweep|missdb|clone|reuse|forgotten|errfix|retarg|ldstfix)")


def size_band(s):
    return "s<100" if s < 100 else "s<300" if s < 300 else "s<800" if s < 800 else "s800+"


def diff_band(d):
    return "dnone" if d is None else "d0-5" if d <= 5 else "d6-20" if d <= 20 else "d20+"


def att_band(n):
    return "a0" if n == 0 else "a1-2" if n <= 2 else "a3+"


def arm_of(by, tech, mp):
    if TOOLS.match(tech or ""):
        return "tool"
    for rx, model in mp.items():
        if by and re.search(rx, by):
            return model
    return "agent" if by else "tool"


def journals():
    d = common.game_dir() / "build" / "hunt" / "techlog"
    out = {}
    for p in d.glob("*.md") if d.exists() else []:
        rows = []
        for l in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if not l.startswith("- "):
                continue
            c = [x.strip() for x in l[2:].split("|")]
            if len(c) < 8:
                continue
            m = re.match(r"(\d+)", c[3])
            rows.append({"result": c[1], "tech": c[2], "diffs": int(m.group(1)) if m else None, "by": c[7]})
        out[p.stem] = rows
    return out


def best_diffs(names):
    out = {}
    try:
        con = sqlite3.connect(common.WORKSPACE / "missdb.sqlite", timeout=30)
        g = common.game_dir().name
        for n in names:
            r = con.execute("SELECT MIN(diffs) FROM misses WHERE game=? AND func=? AND status='near'", (g, n)).fetchone()
            out[n] = r[0] if r else None
    except sqlite3.Error:
        pass
    return out


def functions():
    """(name, size, matched) of every ARM function of every module."""
    out = []
    import project
    arm9 = project.ARM9 if hasattr(project, "ARM9") else project.SYMBOLS.parent
    files = [arm9 / "symbols.txt"] + sorted((arm9 / "overlays").glob("*/symbols.txt")) + [arm9 / "itcm" / "symbols.txt"]
    for f in files:
        if not f.exists():
            continue
        for m in re.finditer(r"^(\S+) kind:function\(arm,size=0x([0-9a-f]+)\) addr:0x([0-9a-f]+)",
                             f.read_text(encoding="utf-8", errors="replace"), re.M):
            out.append((m.group(1), int(m.group(2), 16), int(m.group(3), 16)))
    return out


def cmd_learn(a):
    mp = json.loads(Path(a.map).read_text(encoding="utf-8")) if a.map else DEFAULT_MAP
    js = journals()
    bd = best_diffs(list(js))
    w = common.wb()
    sizes = {}
    for n in js:
        try:
            common.module_of(n)
            sizes[n] = w.function(n)["size"]
        except (Exception, SystemExit):  # noqa: BLE001
            pass
    stats = collections.defaultdict(lambda: [0, 0])  # (arm, bucket) -> [success, fail]
    for n, rows in js.items():
        if n not in sizes:
            continue
        seen_arms = {}
        for k, r in enumerate(rows):
            arm = arm_of(r["by"], r["tech"], mp)
            ok = r["result"] == "ok" and (r["diffs"] in (None, 0))
            # bucket = state of the function BEFORE this attempt
            prev = [x["diffs"] for x in rows[:k] if x["diffs"] is not None]
            b = (size_band(sizes[n]), diff_band(min(prev) if prev else bd.get(n)), att_band(k))
            key = (arm, b)
            if key in seen_arms:
                continue  # one outcome per function per arm per bucket
            seen_arms[key] = ok
            stats[(arm, "|".join(b))][0 if ok else 1] += 1
    out = {f"{arm}::{b}": v for (arm, b), v in stats.items()}
    glob = collections.defaultdict(lambda: [0, 0])
    for (arm, _b), v in stats.items():
        glob[arm][0] += v[0]
        glob[arm][1] += v[1]
    d = common.out_dir("router")
    common.jdump(d / "arms.json", {"buckets": out, "global": dict(glob), "map": mp})
    for arm, (s, f) in sorted(glob.items()):
        print(f"{arm:7} {s:5} matches / {s + f:6} tries  = {s / max(1, s + f):.1%}")


def cmd_plan(a):
    d = common.out_dir("router")
    st = json.loads((d / "arms.json").read_text(encoding="utf-8"))
    rnd = random.Random(a.seed)
    js = journals()
    w = common.wb()
    funcs = []
    for name, size, addr in functions():
        try:
            common.module_of(name)
            if w.covered(addr):
                continue
        except (Exception, SystemExit):  # noqa: BLE001
            continue
        funcs.append((name, size))
    bd = best_diffs([n for n, _ in funcs if n in js])
    # no-AI tools cost nothing next to a model: every function goes to them first (queue_tool.txt), and the
    # sampling shares the functions between the MODEL arms only
    arms = [x for x in COST if x not in ("tool", "agent") and (x in st["global"] or x in ("sonnet", "opus", "haiku"))]
    plan = collections.defaultdict(list)
    for name, size in funcs:
        rows = js.get(name, [])
        prev = [x["diffs"] for x in rows if x["diffs"] is not None]
        b = "|".join((size_band(size), diff_band(min(prev) if prev else bd.get(name)), att_band(len(rows))))
        best = None
        for arm in arms:
            s, f = st["buckets"].get(f"{arm}::{b}", [0, 0])
            if s + f < 5:  # back off to the arm's global rate, weighted as 5 tries
                gs, gf = st["global"].get(arm, [0, 0])
                rate = (gs + 1) / (gs + gf + 2)
                s, f = s + 5 * rate, f + 5 * (1 - rate)
            p = rnd.betavariate(1 + s, 1 + f)
            # bigger functions cost more tokens for the model arms
            cost = COST[arm] * (1 if arm == "tool" else max(1, size / 300))
            v = p / cost
            if best is None or v > best[0]:
                best = (v, arm, p)
        plan[best[1]].append((best[0], name, size, round(best[2], 3)))
        gs, gf = st["global"].get("tool", [0, 0])
        plan["tool"].append((0, name, size, (gs + 1) / (gs + gf + 2)))
    for arm, items in plan.items():
        items.sort(reverse=True)
        items = items[:a.budget] if arm != "tool" else items
        (d / f"queue_{arm}.txt").write_text("\n".join(n for _v, n, _s, _p in items) + "\n", encoding="utf-8")
        exp = sum(p for _v, _n, _s, p in items)
        print(f"{arm:7} {len(items):5} functions, expected matches ~{exp:.0f}  -> queue_{arm}.txt")


def cmd_show(a):
    st = json.loads((common.out_dir("router") / "arms.json").read_text(encoding="utf-8"))
    rows = sorted(st["buckets"].items(), key=lambda kv: -sum(kv[1]))
    for k, (s, f) in rows[:40]:
        print(f"{k:45} {s:4}/{s + f:5} = {s / max(1, s + f):.0%}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    l = sub.add_parser("learn")
    l.add_argument("--map")
    p = sub.add_parser("plan")
    p.add_argument("--budget", type=int, default=200)
    p.add_argument("--seed", type=int, default=1)
    sub.add_parser("show")
    a = ap.parse_args()
    {"learn": cmd_learn, "plan": cmd_plan, "show": cmd_show}[a.cmd](a)


if __name__ == "__main__":
    main()
