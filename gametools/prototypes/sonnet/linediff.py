"""linediff.py - idea 4: the diff of a near miss told per C LINE, with the register story (prototype 2026-11-28).

    cd projets/<game>
    python ../../studio/gametools/prototypes/sonnet/linediff.py NAME FILE.c [--profile P] [--json]
    python ../../studio/gametools/prototypes/sonnet/linediff.py --batch DIR [-n 20]    # every DIR/NAME.c

Why: agents get "14 differing lines" and guess which statement is wrong. Here the candidate is compiled with
`-sym on` (same code, + .debug_line), every candidate instruction is tied to the C line that produced it, then
target and candidate are aligned on opcodes (difflib) and every difference is reported where it comes from:

    line 23  `x = p->a + 4;`   2 wrong: ldrh r1,[r0,#4] -> want ldrsh (width/sign: pointer type)
    line 30  `foo(a, b);`      order: these instructions sit 3 places later in the target (scheduling / statement order)
    target has 2 instructions no line produces near line 41: `mov r4, r0; cmp r4, #0`  (missing statement / temp)
    registers: one consistent renaming r4<->r5 over lines 12-19 -> declaration order / lifetime of the locals there

`explain(name, src, profile)` returns the same text for the other sonnet tools (evolve.py puts it in its prompts).
"""
import argparse
import difflib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

REG = r"\b(r1[0-5]|r\d|ip|lr|sp|fp|sl|sb)\b"


def candidate_lines(src: str, name: str, profile: str):
    """(candidate instructions as pc.disasm prints them, [C line per instruction] or None, compile message)."""
    w = common.wb()
    import probe_compiler as pc
    objbytes, msg, obj, tmp = w.compile_one(src, profile + " -sym on")
    try:
        if objbytes is None:
            return None, None, msg
        f = w.function(name)
        cand = pc.compiled_function(obj, name)
        if cand is None:
            return None, None, f"{name} not in the object"
        ins = pc.disasm(cand, f["addr"])
        dump = common.objdump_lines(obj)
    finally:
        tmp.cleanup()
    # function start inside its section + the .debug_line rows (line, address)
    start = None
    m = re.search(rf"^([0-9a-f]+) <{re.escape(name)}>:", dump, re.M)
    if m:
        start = int(m.group(1), 16)
    rows = [(int(a), int(b, 0)) for a, b in re.findall(r"^\S+\.(?:c|cpp)\s+(\d+)\s+(0x[0-9a-f]+|\d+)", dump, re.M)]
    span = common.func_span(src, name)
    if span:  # several functions in one file: their sections all start at 0, keep this function's lines
        rows = [r for r in rows if span[0] <= r[0] <= span[1]]
    if start is None or not rows:
        return ins, None, msg
    rows = sorted(set(rows), key=lambda r: (r[1], r[0]))
    per = []
    for k in range(len(ins)):
        a = start + 4 * k
        line = None
        for ln, ad in rows:
            if ad <= a:
                line = ln
            else:
                break
        per.append(line)
    return ins, per, msg


def reg_map(t: str, c: str) -> list[tuple[str, str]] | None:
    """the register renaming that turns c into t, if the two only differ by registers."""
    tr, cr = re.findall(REG, t), re.findall(REG, c)
    if re.sub(REG, "R", t) != re.sub(REG, "R", c) or len(tr) != len(cr):
        return None
    return [(b, a) for a, b in zip(tr, cr) if a != b]


def classify(t: str, c: str) -> str:
    tn, cn = common.norm_ins(t), common.norm_ins(c)
    to, co = tn.split(" ")[0], cn.split(" ")[0]
    if re.match(r"(sub|add) sp,sp,#", tn) and re.match(r"(sub|add) sp,sp,#", cn):
        return "frame size"
    if reg_map(tn, cn) is not None:
        return "reg"
    if to != co:
        base = lambda o: re.sub(r"(eq|ne|cs|cc|mi|pl|vs|vc|hi|ls|ge|lt|gt|le|al)$", "", o)  # noqa: E731
        if re.match(r"(ldr|str)", to) and re.match(r"(ldr|str)", co):
            return "width/sign (pointer or variable type)"
        if base(to) == base(co):
            return "condition (signed/unsigned compare, inverted if)"
        return "opcode"
    if re.sub(r"#-?\w+", "#N", tn) == re.sub(r"#-?\w+", "#N", cn):
        return "immediate (offset/constant)"
    return "operands"


def analyse(target: list[str], cand: list[str], per: list[int] | None, src_lines: list[str]) -> dict:
    to = [common.opcode(x) for x in target]
    co = [common.opcode(x) for x in cand]
    sm = difflib.SequenceMatcher(None, to, co, autojunk=False)
    by_line = defaultdict(list)
    missing = []
    renames = []
    line_of = (lambda j: per[j] if per and j < len(per) else None)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                t, c = target[i1 + k], cand[j1 + k]
                if common.norm_ins(t) == common.norm_ins(c):
                    continue
                kind = classify(t, c)
                rm = reg_map(common.norm_ins(t), common.norm_ins(c))
                if rm:
                    renames.append((line_of(j1 + k), rm))
                by_line[line_of(j1 + k)].append({"kind": kind, "target": t, "cand": c, "ti": i1 + k, "ci": j1 + k})
        elif tag == "delete":  # target has instructions the candidate lacks
            near = line_of(j1 - 1) if j1 else line_of(0)
            missing.append({"near_line": near, "target": target[i1:i2], "ti": i1})
        elif tag == "insert":
            for k in range(j1, j2):
                by_line[line_of(k)].append({"kind": "extra (candidate only)", "cand": cand[k], "ci": k})
        else:  # replace
            for k in range(max(i2 - i1, j2 - j1)):
                t = target[i1 + k] if i1 + k < i2 else None
                c = cand[j1 + k] if j1 + k < j2 else None
                if t is None:
                    by_line[line_of(j1 + k)].append({"kind": "extra (candidate only)", "cand": c, "ci": j1 + k})
                elif c is None:
                    missing.append({"near_line": line_of(j2 - 1), "target": [t], "ti": i1 + k})
                else:
                    by_line[line_of(j1 + k)].append({"kind": classify(t, c), "target": t, "cand": c,
                                                     "ti": i1 + k, "ci": j1 + k})
    # moved instructions: an extra in the candidate that is a missing one of the target (same text) = order
    miss_txt = Counter(common.norm_ins(x) for m in missing for x in m["target"])
    for ln, items in by_line.items():
        for it in items:
            if it["kind"].startswith("extra") and miss_txt[common.norm_ins(it["cand"])]:
                it["kind"] = "order (instruction exists in the target, elsewhere)"
    # register story: one consistent permutation over many lines = allocator, not one wrong statement
    pairs = Counter((a, b) for _, rm in renames for a, b in rm)
    lines_r = sorted({ln for ln, _ in renames if ln})
    story = []
    for (a, b), n in pairs.most_common(4):
        story.append(f"{a} where target wants {b}: {n} times" + (f", lines {lines_r[0]}-{lines_r[-1]}" if lines_r else ""))
    return {"by_line": {str(k): v for k, v in by_line.items()}, "missing": missing, "registers": story,
            "ratio": round(sm.ratio(), 3)}


HINTS = {
    "reg": "register only: declaration order, a temp that lives longer/shorter, reuse of a variable",
    "width/sign (pointer or variable type)": "type of the pointer / variable (u8/s8/u16/s16/u32/s32)",
    "condition (signed/unsigned compare, inverted if)": "signed vs unsigned compare, or the if/else inverted",
    "immediate (offset/constant)": "struct offset or constant (field, array index, sizeof)",
    "order (instruction exists in the target, elsewhere)": "statement order or scheduling (move the statement, "
                                                           "split/merge expressions)",
    "extra (candidate only)": "the candidate does work the target does not: extra cast, temp, reload (volatile?)",
    "opcode": "another operation: different expression form (shift vs mul, add vs orr, ...)",
    "operands": "operands differ: expression shape",
    "frame size": "stack frame size: size/number of local arrays and structs (sp0[N]), spilled temps",
}


def render(res: dict, src_lines: list[str], diffs: int | None = None) -> str:
    out = []
    if diffs is not None:
        out.append(f"{diffs} differing instructions, alignment ratio {res['ratio']}")
    if res["registers"]:
        out.append("registers: " + " | ".join(res["registers"]))
        out.append("      one consistent swap over many lines = allocator: change declaration order or lifetimes")

    def key(k):
        return (k == "None", int(k) if k != "None" else 0)
    for ln in sorted(res["by_line"], key=key):
        items = res["by_line"][ln]
        text = src_lines[int(ln) - 1].strip() if ln != "None" and 0 < int(ln) <= len(src_lines) else "(no line info)"
        kinds = Counter(i["kind"] for i in items)
        out.append(f"line {ln}  `{text[:90]}`  {len(items)} wrong: " + ", ".join(f"{k} x{n}" for k, n in kinds.items()))
        for i in items[:4]:
            out.append(f"      target `{i.get('target', '-')}`  candidate `{i.get('cand', '-')}`")
        out.append("      hint: " + HINTS.get(kinds.most_common(1)[0][0], ""))
    for m in res["missing"]:
        ln = m["near_line"]
        text = src_lines[ln - 1].strip() if ln and 0 < ln <= len(src_lines) else ""
        out.append(f"target-only near line {ln} `{text[:60]}`: " + "; ".join(m["target"][:6])
                   + "  (missing statement, temp, or a value the target recomputes/reloads)")
    return "\n".join(out)


def explain(name: str, src: str, profile: str | None = None) -> tuple[str, dict]:
    w = common.wb()
    common.module_of(name)
    import probe_compiler as pc
    j = w.judge(name, src, profile)
    if j is None or j["status"] in ("compile", "refused"):
        return f"does not compile: {(j or {}).get('errors', (j or {}).get('why', ''))[-800:]}", j or {}
    if j["match"]:
        return "MATCH", j
    f = w.function(name)
    target = pc.disasm(pc.target_bytes(f["addr"], f["size"]), f["addr"])
    cand, per, _ = candidate_lines(src, name, j["profile"])
    if cand is None:
        return "no candidate", j
    res = analyse(target, cand, per, src.splitlines())
    j["linediff"] = res
    return render(res, src.splitlines(), j.get("diffs")), j


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?")
    ap.add_argument("file", nargs="?")
    ap.add_argument("--profile")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--batch")
    ap.add_argument("-n", type=int, default=20)
    a = ap.parse_args()
    if a.batch:
        files = sorted(Path(a.batch).glob("*.c"))[:a.n]
        outd = common.out_dir("linediff")
        for p in files:
            try:
                txt, j = explain(p.stem, p.read_text(encoding="utf-8", errors="replace"), a.profile)
            except (Exception, SystemExit) as e:  # noqa: BLE001
                txt = f"error: {e}"
            (outd / f"{p.stem}.txt").write_text(txt + "\n", encoding="utf-8")
            print(f"== {p.stem}\n{txt}\n", flush=True)
        return
    src = Path(a.file).read_text(encoding="utf-8", errors="replace")
    txt, j = explain(a.name, src, a.profile)
    if a.json:
        print(json.dumps({"text": txt, "judge": {k: v for k, v in j.items() if k != "diff"}}, indent=1))
    else:
        print(txt)


if __name__ == "__main__":
    main()
