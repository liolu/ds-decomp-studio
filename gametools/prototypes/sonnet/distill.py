"""distill.py - idea 1: turn every (miss -> match) pair into a REWRITE RULE replayed on all near misses (2026-11-28).

    cd projets/<game>
    python <sonnet>/distill.py mine [--max-diffs 8] [--games g1,g2]   # pairs from missdb + matched src -> edits
    python <sonnet>/distill.py stats                                  # edit categories, most frequent first
    python <sonnet>/distill.py brief [-n 12]                          # the 'other' pairs as a brief for a Sonnet
    python <sonnet>/distill.py apply [--src build/auto/near] [-n 200] [--rules auto,llm] [-j 6]
    python ../../studio/gametools/workbench.py submit-many build/sonnet/distill/match

mine: for every function of the game whose C is in src/ (matched) and has near misses in missdb (same name), the
token diff miss -> matched C is cut into edits, each classified (drop-volatile, type a->b, add-cast, decl-order,
stmt-order, unsigned, ...) and kept as a TOKEN PATTERN: one token of context each side, identifiers/numbers
abstracted, the replacement written with back-references. Patterns seen in >= 2 different functions (any game in
pairs.jsonl) become automatic rules (build/sonnet/distill/auto_rules.json).
apply: every near miss x every rule, one place at a time (a rule that fits 5 places gives 5 variants), judged with the
function's best profile; per-rule tries/better/match go to rule_stats.json (rules that never help are dropped next
run: --min-yield). Matches -> build/sonnet/distill/match/NAME.c + results.json (submit-many).
LLM rules: `brief` writes the 'other' pairs (edits no category explains) into a brief; a Sonnet answers with Python
files rules/<id>.py defining `rewrite(src, name) -> list[str]`; `apply --rules llm` runs them like the auto rules.
"""
import argparse
import collections
import difflib
import importlib.util
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

RULES_DIR = Path(__file__).resolve().parent / "rules"
TYPES = {"s8", "u8", "s16", "u16", "s32", "u32", "s64", "u64", "int", "char", "short", "long", "unsigned", "signed",
         "void", "BOOL", "f32", "bool"}
TOK = re.compile(r"0x[0-9A-Fa-f]+[uUlL]*|\d+[uUlL]*|[A-Za-z_]\w*|->|\+\+|--|<<=|>>=|<<|>>|[<>=!+\-*/%&|^]=|&&|\|\||\S")
KEYW = {"if", "else", "while", "for", "do", "return", "switch", "case", "break", "continue", "goto", "sizeof",
        "default", "volatile", "const", "struct", "union", "static", "inline"} | TYPES


def strip_comments(s: str) -> str:
    s = re.sub(r"/\*.*?\*/", " ", s, flags=re.S)
    return re.sub(r"//[^\n]*", "", s)


def toks(s: str) -> list[str]:
    return TOK.findall(strip_comments(s))


def abstract(t: str) -> str:
    if t in KEYW:
        return t
    if re.match(r"[A-Za-z_]", t):
        return "ID"
    if re.match(r"\d|0x", t):
        return "N"
    return t


def classify(a: list[str], b: list[str]) -> str:
    sa, sb = [x for x in a], [x for x in b]
    if sa == ["volatile"] and not sb:
        return "drop-volatile"
    if sb == ["volatile"] and not sa:
        return "add-volatile"
    if len(sa) == 1 and len(sb) == 1 and sa[0] in TYPES and sb[0] in TYPES:
        return f"type {sa[0]}->{sb[0]}"
    if not sa and len(sb) >= 3 and sb[0] == "(" and sb[-1] == ")" and all(x in TYPES or x == "*" for x in sb[1:-1]):
        return "add-cast " + " ".join(sb[1:-1])
    if not sb and len(sa) >= 3 and sa[0] == "(" and sa[-1] == ")" and all(x in TYPES or x == "*" for x in sa[1:-1]):
        return "drop-cast " + " ".join(sa[1:-1])
    if (len(sa) == 1 and len(sb) == 1 and re.match(r"\d|0x", sa[0]) and re.match(r"\d|0x", sb[0])
            and re.sub(r"[uUlL]", "", sa[0]) == re.sub(r"[uUlL]", "", sb[0])):
        return "literal-suffix"
    if set(sa) | set(sb) <= {"unsigned", "signed"}:
        return "signedness"
    if len(sa) == 1 and len(sb) == 1 and sa[0] in ("<", ">", "<=", ">=", "==", "!=") and sb[0] in ("<", ">", "<=", ">=", "==", "!="):
        return f"compare {sa[0]}->{sb[0]}"
    return "other"


def line_set_edit(a_body: str, b_body: str) -> str | None:
    """whole-function reorders: same lines, other order."""
    la = [re.sub(r"\s+", " ", x.strip()) for x in strip_comments(a_body).splitlines() if x.strip()]
    lb = [re.sub(r"\s+", " ", x.strip()) for x in strip_comments(b_body).splitlines() if x.strip()]
    if la != lb and sorted(la) == sorted(lb):
        moved = [x for x, y in zip(la, lb) if x != y]
        decl = all(re.match(r"^(\w+\s+)+\**\w+(\[\w*\])?( = .*)?;$", m) and m.split()[0] in TYPES | {"struct"} for m in moved)
        return "decl-order" if decl else "stmt-order"
    return None


def edits(a: list[str], b: list[str]) -> list[dict]:
    out = []
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        left = a[i1 - 1] if i1 else "^"
        right = a[i2] if i2 < len(a) else "$"
        ctx = [left] + a[i1:i2] + [right]
        # replacement with back-references into the matched context
        tpl = []
        for t in b[j1:j2]:
            tpl.append(f"${ctx.index(t)}" if t in ctx and abstract(t) in ("ID", "N") else t)
        out.append({"cat": classify(a[i1:i2], b[j1:j2]), "a": a[i1:i2], "b": b[j1:j2],
                    "pat": [abstract(x) for x in ctx], "tpl": tpl})
    return out


def matched_functions() -> dict[str, str]:
    """name -> body of every function defined in src/ (matched code)."""
    root = common.game_dir() / "src"
    out = {}
    head = re.compile(r"^[A-Za-z_][^;{}\n]*?\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{", re.M)
    for p in list(root.rglob("*.c")) + list(root.rglob("*.cpp")):
        s = p.read_text(encoding="utf-8", errors="replace")
        for m in head.finditer(s):
            n = m.group(1)
            if n in ("if", "while", "for", "switch"):
                continue
            body = common.func_body(s[m.start():], n)
            if body:
                out[n] = body
    return out


def cmd_mine(a):
    outd = common.out_dir("distill")
    game = common.game_dir().name
    games = [game] + ([g for g in a.games.split(",") if g] if a.games else [])
    con = sqlite3.connect(common.WORKSPACE / "missdb.sqlite", timeout=60)
    funcs = matched_functions()
    print(len(funcs), "matched functions in src/", flush=True)
    pairs = outd / "pairs.jsonl"
    seen = set()
    if pairs.exists():
        for l in pairs.read_text(encoding="utf-8").splitlines():
            seen.add(json.loads(l)["func"])
    n = 0
    t0 = time.time()
    with open(pairs, "a", encoding="utf-8") as f:
        for k, (name, body) in enumerate(funcs.items()):
            if name in seen:
                continue
            for g in games:
                rows = con.execute("SELECT code, diffs, profile FROM misses WHERE game=? AND func=? AND status='near' "
                                   "AND diffs<=? ORDER BY diffs LIMIT 3", (g, name, a.max_diffs)).fetchall()
                for code, diffs, prof in rows:
                    mb = common.func_body(code, name)
                    if not mb:
                        continue
                    ta, tb = toks(mb), toks(body)
                    if ta == tb:
                        continue  # same C, other profile: not a source edit
                    e = edits(ta, tb)
                    if not e or len(e) > 12:
                        continue
                    ls = line_set_edit(mb, body)
                    f.write(json.dumps({"game": g, "func": name, "diffs": diffs, "profile": prof, "reorder": ls,
                                        "edits": e, "miss": mb, "match": body}) + "\n")
                    n += 1
            if k % 200 == 0:
                print(f"{k}/{len(funcs)} functions, {n} pairs, {time.time() - t0:.0f}s", flush=True)
    print(n, "new pairs ->", pairs)
    learn(outd)


def load_pairs(outd):
    p = outd / "pairs.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def cmd_learn(a):
    learn(common.out_dir("distill"))


def learn(outd):
    """token patterns seen in >= 2 functions -> auto rules."""
    by = collections.defaultdict(set)
    ex = {}
    for pr in load_pairs(outd):
        if pr["reorder"] or re.search(r"asm", pr["match"]):
            continue
        for e in pr["edits"]:
            if len(e["a"]) > 4 or len(e["b"]) > 5 or "asm" in e["b"]:
                continue  # long edits are function-specific rewrites, not tricks
            key = json.dumps([e["pat"], e["tpl"]])
            by[key].add(pr["func"])
            ex.setdefault(key, (e["cat"], pr["func"]))
    rules = [{"pat": json.loads(k)[0], "tpl": json.loads(k)[1], "funcs": len(v), "cat": ex[k][0], "example": ex[k][1]}
             for k, v in by.items() if len(v) >= 2]
    rules.sort(key=lambda r: -r["funcs"])
    common.jdump(outd / "auto_rules.json", rules)
    print(len(rules), "auto rules (patterns in >= 2 functions) ->", outd / "auto_rules.json")


def cmd_stats(a):
    outd = common.out_dir("distill")
    prs = load_pairs(outd)
    c = collections.Counter()
    for pr in prs:
        if pr["reorder"]:
            c[pr["reorder"]] += 1
            continue
        for cat in {e["cat"] for e in pr["edits"]}:
            c[cat] += 1
    print(len(prs), "pairs")
    for k, v in c.most_common(40):
        print(f"{v:6}  {k}")


def cmd_brief(a):
    outd = common.out_dir("distill")
    prs = [p for p in load_pairs(outd) if not p["reorder"] and any(e["cat"] == "other" for e in p["edits"])]
    prs.sort(key=lambda p: (len(p["edits"]), p["diffs"]))
    picked = 0
    lines = ["# distill brief - write rewrite RULES, not matches",
             "",
             "Each pair below is a C that MISSED (N differing instructions) and the C that MATCHED the same function.",
             "Find the general source transformation behind each difference (not the function-specific detail) and",
             f"write it as a Python file in `{RULES_DIR.as_posix()}/<short_id>.py`:",
             "",
             "```python",
             "ID = 'short_id'",
             "DESC = 'what it changes and when it helps (which asm symptom)'",
             "def rewrite(src: str, name: str) -> list[str]:",
             "    '''every variant of src with the transformation applied at ONE place (one variant per place)'''",
             "```",
             "",
             "Rules: pure regex/text code, standard library only, never raise (return [] when it does not apply),",
             "at most 40 variants. Several pairs may share one rule. Skip a pair that is a one-off. A rule must be",
             "plausible on functions you have not seen: it is replayed on thousands of near misses of 60 games.",
             ""]
    for p in prs:
        if picked >= a.n:
            break
        tl = lambda s: [" ".join(toks(x)) for x in strip_comments(s).splitlines() if toks(x)]  # noqa: E731  (layout ignored)
        diff = "\n".join(difflib.unified_diff(tl(p["miss"]), tl(p["match"]), "miss", "match", lineterm="", n=2))
        if len(diff) > 6000 or not diff:
            continue
        picked += 1
        lines += [f"## {p['game']} {p['func']}  ({p['diffs']} diffs, profile {p['profile']})", "", "```diff", diff, "```", ""]
    out = outd / "brief.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(picked, "pairs ->", out)


# ---------------------------------------------------------------- apply

def auto_variants(src: str, rule: dict) -> list[str]:
    """apply one token pattern at every place it fits, one variant per place."""
    # tokenise keeping the spans, so the rest of the file stays byte for byte
    spans = [(m.start(), m.end(), m.group(0)) for m in TOK.finditer(src)]
    t = [x[2] for x in spans]
    abs_t = [abstract(x) for x in t]
    pat, tpl = rule["pat"], rule["tpl"]
    L = len(pat)
    out = []
    for i in range(-1, len(t) - L + 2):
        ctx_abs = (["^"] if i < 0 else []) + abs_t[max(i, 0):i + L]
        if i + L > len(t):
            ctx_abs = ctx_abs + ["$"]
        if ctx_abs[:L] != pat:
            continue
        lo = max(i, 0)
        ctx = (["^"] if i < 0 else []) + t[lo:i + L]
        new = []
        for x in tpl:
            if x.startswith("$") and x[1:].isdigit():
                k = int(x[1:])
                if k >= len(ctx):
                    break
                new.append(ctx[k])
            else:
                new.append(x)
        else:
            # replace the inner tokens (context excluded)
            a0 = i + 1
            a1 = i + L - 1
            if a0 < 0 or a1 > len(spans):
                continue
            start = spans[a0][0] if a0 < len(spans) else len(src)
            end = spans[a1 - 1][1] if a1 - 1 >= a0 else start
            if a1 - 1 < a0:  # pure insertion: after the left context token
                start = end = spans[a0 - 1][1] if a0 else 0
            out.append(src[:start] + (" " if new else "") + " ".join(new) + (" " if new else "") + src[end:])
        if len(out) >= 30:
            break
    return out


def load_llm_rules():
    rules = []
    for p in sorted(RULES_DIR.glob("*.py")):
        try:
            spec = importlib.util.spec_from_file_location(f"rule_{p.stem}", p)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            rules.append((getattr(m, "ID", p.stem), m.rewrite))
        except Exception as e:  # noqa: BLE001
            print("rule", p.name, "broken:", e)
    return rules


def cmd_apply(a):
    outd = common.out_dir("distill")
    statf = outd / "rule_stats.json"
    stats = json.loads(statf.read_text(encoding="utf-8")) if statf.exists() else {}
    kinds = a.rules.split(",")
    rules = []
    if "auto" in kinds and (outd / "auto_rules.json").exists():
        for k, r in enumerate(json.loads((outd / "auto_rules.json").read_text(encoding="utf-8"))[:a.max_rules]):
            rid = f"auto:{r['cat']}:{k}"
            st = stats.get(rid, {})
            if st.get("tries", 0) >= a.min_tries and not st.get("better") and not st.get("match"):
                continue  # never helped: dropped
            rules.append((rid, (lambda s, n, r=r: auto_variants(s, r))))
    if "llm" in kinds:
        rules += load_llm_rules()
    print(len(rules), "rules", flush=True)
    srcd = common.game_dir() / a.src
    files = sorted(srcd.glob("*.c"))[:a.n]
    w = common.wb()
    resf = outd / "results.json"
    res = json.loads(resf.read_text(encoding="utf-8")) if resf.exists() else {}
    (outd / "match").mkdir(exist_ok=True)
    for p in files:
        name = p.stem
        if name in res and res[name].get("match"):
            continue
        try:
            common.module_of(name)
            if w.covered(w.function(name)["addr"]):
                continue
            src = p.read_text(encoding="utf-8", errors="replace")
            base = w.judge(name, src)
        except (Exception, SystemExit) as e:  # noqa: BLE001
            print("skip", name, str(e)[:120], flush=True)
            continue
        if not base or base["status"] not in ("near", "size"):
            print("skip", name, (base or {}).get("status"), flush=True)
            continue
        print(name, base["status"], base.get("diffs"), flush=True)
        prof, bd = base["profile"], base.get("diffs", 999)
        best = (bd, None)
        for rid, fn in rules:
            try:
                vs = list(dict.fromkeys(fn(src, name)))[:a.per_rule]
            except Exception:  # noqa: BLE001
                vs = []
            st = stats.setdefault(rid, {"tries": 0, "better": 0, "match": 0, "funcs": []})
            if vs:
                st["tries"] += 1
            got = None
            for v in vs:
                r = w.judge(name, v, prof)
                if r and r["match"]:
                    got = "match"
                    (outd / "match" / f"{name}.c").write_text(v, encoding="utf-8", newline="\n")
                    res[name] = {"status": "match", "match": True, "profile": prof, "rule": rid, "k": [0, 0],
                                 "size": w.function(name)["size"]}
                    print("MATCH", name, rid, flush=True)
                    break
                if r and r["status"] == "near" and r["diffs"] < best[0]:
                    best = (r["diffs"], v)
                    got = got or "better"
            if got:
                st[got] += 1
                st["funcs"] = (st["funcs"] + [name])[-20:]
            if got == "match":
                break
        if name not in res and best[1]:
            (outd / "better").mkdir(exist_ok=True)
            (outd / "better" / f"{name}.c").write_text(best[1], encoding="utf-8", newline="\n")
            res[name] = {"status": "near", "match": False, "diffs": best[0], "from": bd, "k": [1, best[0]]}
            print(f"better {name} {bd} -> {best[0]}", flush=True)
        common.jdump(statf, stats)
        common.jdump(resf, res)
    print({k: v for k, v in stats.items() if v.get("match") or v.get("better")})


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mine")
    m.add_argument("--max-diffs", type=int, default=8)
    m.add_argument("--games", default="")
    sub.add_parser("stats")
    sub.add_parser("learn")
    b = sub.add_parser("brief")
    b.add_argument("-n", type=int, default=12)
    p = sub.add_parser("apply")
    p.add_argument("--src", default="build/auto/near")
    p.add_argument("-n", type=int, default=200)
    p.add_argument("--rules", default="auto,llm")
    p.add_argument("--max-rules", type=int, default=60)
    p.add_argument("--per-rule", type=int, default=6)
    p.add_argument("--min-tries", type=int, default=25)
    a = ap.parse_args()
    {"mine": cmd_mine, "learn": cmd_learn, "stats": cmd_stats, "brief": cmd_brief, "apply": cmd_apply}[a.cmd](a)


if __name__ == "__main__":
    main()
