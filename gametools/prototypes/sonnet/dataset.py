"""dataset.py - idea 7: Sonnet as TEACHER, local Qwen as student: (asm -> matched C) pairs of every game (2026-11-28).

    cd "decomp ds"        (any folder: the games are found from the workspace)
    python studio/gametools/prototypes/sonnet/dataset.py export [--games a,b] [--max-size 1200] [--holdout g1,g2]
    python studio/gametools/prototypes/sonnet/dataset.py stats
    python studio/gametools/prototypes/sonnet/dataset.py teach [-n 40]     # brief: a Sonnet annotates hard pairs
    python studio/gametools/prototypes/sonnet/dataset.py merge-teach       # annotations -> train_teach.jsonl

export: every matched function of every game (functions defined in src/, their dsd assembly from build/asm), one
pair per function, deduplicated by normalised asm (the same SDK function in 40 games counts once), in chat format:
  {"messages": [system, user = asm (+ profile), assistant = C function]}
-> datasets/sonnet-qwen/train.jsonl + val.jsonl (val = the --holdout games, never seen in training: the honest test
for a fine-tune is a game it never saw). One subprocess per game (each game has its own project paths).
teach: picks pairs where the C has tricks the asm does not show plainly (volatile, casts, enum locals, odd
declaration order: the things Qwen gets wrong) and writes a brief; a Sonnet adds for each a short explanation
"asm symptom -> C choice". merge-teach adds those as a reasoning step before the answer (train_teach.jsonl).
The fine-tune itself (LoRA on Qwen, llama.cpp / unsloth) is run by hand, at night: the Wi-Fi card drops when the
GPU runs long (memory pc-wifi-crashes).
"""
import argparse
import hashlib
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parents[3]  # decomp ds/
OUT = WS / "datasets" / "sonnet-qwen"
SYSTEM = ("You decompile Nintendo DS ARM9 functions compiled by Metrowerks mwccarm into C that compiles to the SAME "
          "bytes. Answer with the C function only.")
TRICKS = re.compile(r"\bvolatile\b|\benum\s*\{|\(u8 \*\)|\(s8\)|\(u16\)|\(s16\)|register\b|\bgoto\b|do\s*\{")


def game_dirs():
    out = []
    for p in sorted((WS / "All-nds-decomp-games" / "games").glob("*/*")):
        if (p / "config").is_dir() and (p / "src").is_dir():
            out.append(p)
    for p in sorted((WS / "projets").glob("*")):
        if (p / "config").is_dir() and (p / "src").is_dir() and not re.search(r"native|zones|review|hunt|local|pr\d", p.name):
            out.append(p)
    return out


def norm_asm(a):
    a = re.sub(r";.*", "", a)
    a = re.sub(r"\b(func|data|lbl)_\w+", "SYM", a)
    a = re.sub(r"\.L_\w+", "L", a)
    return re.sub(r"\s+", " ", a).strip()


def export_one(max_size):
    """run with cwd = a game: print one JSON line per matched function."""
    sys.path.insert(0, str(HERE))
    import common
    import distill
    import auto_match as am
    game = common.game_dir().name
    import probe_compiler as pc
    w = common.wb()
    for name, body in distill.matched_functions().items():
        asm = am.function_asm(name)
        if not asm:  # build/asm missing or older than the names: disassemble the ROM bytes
            try:
                common.module_of(name)
                f = w.function(name)
                if f["mode"] != "arm" or f["size"] > max_size:
                    continue
                asm = f"{name}:\n" + "\n".join("    " + x for x in pc.disasm(pc.target_bytes(f["addr"], f["size"]), f["addr"]))
            except (Exception, SystemExit):  # noqa: BLE001
                continue
        if "thumb_func_end" in asm:
            continue
        n_ins = sum(1 for l in asm.splitlines() if l.startswith("    ") and not l.strip().startswith("."))
        if n_ins * 4 > max_size or re.search(r"^\s*asm\b|\basm\s*\{", body, re.M):
            continue
        prof = ""
        m = re.search(r"/\* compiler: ([^*]+)\*/", body)
        if m:
            prof = m.group(1).strip()
        print(json.dumps({"game": game, "name": name, "asm": asm, "c": body, "profile": prof, "ins": n_ins}))


def cmd_export(a):
    OUT.mkdir(parents=True, exist_ok=True)
    only = set(a.games.split(",")) if a.games else None
    hold = set(a.holdout.split(",")) if a.holdout else set()
    seen = set()
    tr = open(OUT / "train.jsonl", "w", encoding="utf-8")
    va = open(OUT / "val.jsonl", "w", encoding="utf-8")
    raw = open(OUT / "pairs.jsonl", "w", encoding="utf-8")
    counts = {}
    for g in game_dirs():
        if only and g.name not in only:
            continue
        env = dict(os.environ, DSD_PROJECT=str(g))
        r = subprocess.run([sys.executable, str(Path(__file__)), "export-one", "--max-size", str(a.max_size)], cwd=g,
                           env=env, capture_output=True, text=True, timeout=1800)
        n = 0
        for line in r.stdout.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            k = hashlib.sha1(norm_asm(d["asm"]).encode()).hexdigest()
            if k in seen:
                continue
            seen.add(k)
            raw.write(line + "\n")
            user = (f"compiler profile: {d['profile']}\n" if d["profile"] else "") + d["asm"]
            msg = {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user},
                                {"role": "assistant", "content": d["c"]}]}
            (va if g.name in hold else tr).write(json.dumps(msg) + "\n")
            n += 1
        counts[g.name] = n
        print(f"{g.name}: {n} new pairs" + (f"  (error: {r.stderr.strip()[-200:]})" if r.returncode else ""), flush=True)
    for f in (tr, va, raw):
        f.close()
    (OUT / "counts.json").write_text(json.dumps(counts, indent=1), encoding="utf-8")
    print(sum(counts.values()), "pairs ->", OUT)


def load_pairs():
    p = OUT / "pairs.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def cmd_stats(a):
    ps = load_pairs()
    print(len(ps), "pairs,", len({p["game"] for p in ps}), "games")
    sizes = sorted(p["ins"] for p in ps)
    if sizes:
        print("instructions: median", sizes[len(sizes) // 2], "p90", sizes[int(len(sizes) * 0.9)])
    print("with tricks (volatile, casts, enum locals...):", sum(1 for p in ps if TRICKS.search(p["c"])))


def cmd_teach(a):
    ps = [p for p in load_pairs() if TRICKS.search(p["c"]) and p["ins"] <= 80]
    random.Random(3).shuffle(ps)
    pick = ps[:a.n]
    out = ["# teach brief - explain WHY each C is written that way", "",
           "Each item: the target asm and the C that matches it byte for byte. For each, write ONE short paragraph:",
           "which asm detail forces which C choice (e.g. `ldrsh` -> the field is s16; reloading [r4,#8] after the call",
           "-> volatile or a pointer the compiler cannot keep; `mov r5, #0` kept in a register across stores -> an",
           "enum-typed local holding the constant; callee-saved register order -> declaration order).",
           f"Answer as JSON lines in `{(OUT / 'teach_answers.jsonl').as_posix()}`: "
           '{"game": ..., "name": ..., "why": "..."}', ""]
    for p in pick:
        out += [f"## {p['game']} {p['name']}", "```asm", p["asm"][:3000], "```", "```c", p["c"][:3000], "```", ""]
    (OUT / "teach_brief.md").write_text("\n".join(out), encoding="utf-8")
    print(len(pick), "items ->", OUT / "teach_brief.md")


def cmd_merge_teach(a):
    ans = {}
    p = OUT / "teach_answers.jsonl"
    for l in p.read_text(encoding="utf-8").splitlines() if p.exists() else []:
        try:
            d = json.loads(l)
            ans[(d["game"], d["name"])] = d["why"]
        except (ValueError, KeyError):
            pass
    n = 0
    with open(OUT / "train_teach.jsonl", "w", encoding="utf-8") as f:
        for d in load_pairs():
            why = ans.get((d["game"], d["name"]))
            if not why:
                continue
            msg = {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": d["asm"]},
                                {"role": "assistant", "content": f"/* why: {why} */\n{d['c']}"}]}
            f.write(json.dumps(msg) + "\n")
            n += 1
    print(n, "annotated pairs ->", OUT / "train_teach.jsonl")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--games", default="")
    e.add_argument("--holdout", default="")
    e.add_argument("--max-size", type=int, default=1200)
    o = sub.add_parser("export-one")
    o.add_argument("--max-size", type=int, default=1200)
    sub.add_parser("stats")
    t = sub.add_parser("teach")
    t.add_argument("-n", type=int, default=40)
    sub.add_parser("merge-teach")
    a = ap.parse_args()
    if a.cmd == "export-one":
        export_one(a.max_size)
        return
    {"export": cmd_export, "stats": cmd_stats, "teach": cmd_teach, "merge-teach": cmd_merge_teach}[a.cmd](a)


if __name__ == "__main__":
    main()
