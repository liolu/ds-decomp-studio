#!/usr/bin/env python3
"""Decompilation helper: progress, worklist, single-function checks and a strict verifier.

    python tools/match.py status              # overall progress and per-file progress
    python tools/match.py worklist [-n 20]    # unmatched functions in delinked files, smallest first
    python tools/match.py check FUNCTION      # rebuild, print the function's match % (and diff with --diff)
    python tools/match.py verify              # strict gate: pre-commit on changed files, ROM OK, complete files 100%, ASCII
    python tools/match.py progress            # rewrite the progress table in README.md (no build needed)

`verify` exits with a non-zero code on any failure. Automated sessions must not commit unless it passes.
`verify --rules` and `progress --rules` also give the second number of the code rules (tools/coderules.py,
CODE-RULES.md of DS Decomp Studio): the functions matched under the rules, out of the same matched set the command
prints. Byte-identical functions that break a [match] rule are MATCH-PENDING: reported, never a verify failure (the
bytes win), and not counted in that number.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project  # noqa: E402  (this game's version, ROM name, paths: tools/project.py)
ROOT = project.ROOT  # the game: <game>/ above tools/, or the current folder (shared tools/ of All-nds-decomp-games)
TOOLS = Path(__file__).resolve().parent
REPORT = project.REPORT
SYMBOLS = project.SYMBOLS
README = ROOT / "README.md"
SOURCE_DIRS = ["src", "include", "tools/probes"]

# Source files named by assertion strings in the game binary
KNOWN_FILES = ["3dData.c", "Brain.c", "CollSet.c", "Culling.c", "Dynam.c", "HieMtStk.c", "Inters.c", "MSSound.c",
               "MSWay.c", "MS_Micro.c", "MSlight.c", "PlayAnim.c", "SectInfo.c", "Sndldbin.c", "StdGame.c", "U_vpt.c",
               "cineinfo.c"]


def run(cmd: list[str], quiet: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=quiet, text=True)


def build_report() -> dict:
    r = run(["ninja", "report"])
    if r.returncode != 0:
        print(r.stdout[-3000:], r.stderr[-3000:], sep="\n")
        raise SystemExit("ninja report failed (compile error?)")
    return json.loads(REPORT.read_text())


def load_report(rebuild: bool) -> dict:
    if rebuild or not REPORT.exists():
        return build_report()
    return json.loads(REPORT.read_text())


def source_units(report: dict) -> list[dict]:
    return [u for u in report["units"] if not u.get("metadata", {}).get("auto_generated")]


def pct(m: dict, key: str) -> float:
    return float(m.get(key, 0) or 0)


def cmd_status(args):
    report = load_report(args.rebuild)
    m = report["measures"]
    print(f"Code      : {pct(m, 'matched_code_percent'):6.2f}%  ({m.get('matched_code', 0)}/{m['total_code']} bytes)")
    print(f"Data      : {pct(m, 'matched_data_percent'):6.2f}%  ({m.get('matched_data', 0)}/{m['total_data']} bytes)")
    print(f"Functions : {m.get('matched_functions', 0)}/{m['total_functions']}")
    print(f"Files     : {m.get('complete_units', 0)} complete\n")
    for u in source_units(report):
        um = u["measures"]
        state = "complete" if u["metadata"].get("complete") else "in progress"
        print(f"  {u['metadata'].get('source_path', u['name']):32} {pct(um, 'matched_code_percent'):6.2f}% code  "
              f"{um.get('matched_functions', 0)}/{um.get('total_functions', 0)} functions  [{state}]")


def cmd_worklist(args):
    report = load_report(args.rebuild)
    todo = []
    for u in source_units(report):
        for f in u.get("functions", []):
            if float(f.get("fuzzy_match_percent", 0)) < 100.0:
                todo.append((int(f["size"]), f["name"], u["metadata"].get("source_path", u["name"]),
                             float(f.get("fuzzy_match_percent", 0))))
    todo.sort()
    if todo:
        print("Unmatched functions in delinked files (smallest first):")
        for size, name, path, p in todo[:args.n]:
            print(f"  {name:40} {size:6} bytes  {p:6.2f}%  {path}")
    else:
        print("Every function in delinked files matches.")
    delinked = {Path(u["metadata"].get("source_path", "")).name for u in source_units(report)}
    remaining = [f for f in KNOWN_FILES if f not in delinked]
    if remaining:
        print("\nKnown source files not delinked yet (see docs/decompiling.md):")
        print("  " + ", ".join(remaining))


def find_function(report: dict, name: str):
    for u in source_units(report):
        for f in u.get("functions", []):
            if f["name"] == name:
                return u, f
    return None, None


def symbol_address(name: str) -> int | None:
    for line in SYMBOLS.read_text().splitlines():
        if line.split(" ", 1)[0] == name:
            mm = re.search(r"addr:0x([0-9a-fA-F]+)", line)
            return int(mm.group(1), 16) if mm else None
    return None


def cmd_check(args):
    report = build_report()
    unit, func = find_function(report, args.function)
    if func is None:
        raise SystemExit(f"{args.function} is not in a delinked source file (check delinks.txt and symbols.txt)")
    p = float(func.get("fuzzy_match_percent", 0))
    src = unit["metadata"].get("source_path")
    print(f"{args.function}: {'MATCH' if p == 100.0 else f'{p:.2f}%'}  ({func['size']} bytes, {src})")
    if args.diff and p < 100.0:
        addr = symbol_address(args.function)
        if addr is None:
            raise SystemExit("address not found in symbols.txt")
        run([sys.executable, str(TOOLS / "probe_compiler.py"), src, args.function, hex(addr), "--only", "2.0/sp1p5",
             "--flags=-O4,p", "--show"], quiet=False)
    sys.exit(0 if p == 100.0 else 1)


def non_ascii_files() -> list[str]:
    bad = []
    for d in SOURCE_DIRS:
        for f in (ROOT / d).rglob("*"):
            if f.suffix in (".c", ".h") and any(b > 0x7F for b in f.read_bytes()):
                bad.append(str(f.relative_to(ROOT)))
    return bad


PROFNAMES = ROOT / "build" / "profnames.json"


def load_profnames() -> dict:
    """{function: {"rec": [start, end], "end4": padded end}} for the -profile functions (tools/profpad.py)."""
    try:
        return json.loads(PROFNAMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def profile_padding(unit: dict, section: dict, profnames: dict) -> bool:
    """PROFILE PADDING: a -profile function owns a `.data` record (its name, len+1 bytes) that the original linker
    padded to 4 bytes. workbench delinks the record as [start, end4) because that links byte-identically, while the
    compiled object only holds the len+1 name bytes: objdiff then reports the `.data` section at 2n/(n+m). Every
    record byte still matches and the padding is zero (profpad only adds end4 when it is), so this exact difference
    is accepted -- and nothing else."""
    if section.get("name") != ".data":
        return False
    rec = profnames.get(Path(unit["metadata"].get("source_path", "")).stem)
    if not rec or "end4" not in rec:
        return False
    start, end = rec["rec"]
    length = end - start
    target = int(section.get("size", 0))
    if target != rec["end4"] - start:
        return False
    expected = 200.0 * length / (length + target)
    return abs(float(section.get("fuzzy_match_percent", 0)) - expected) < 0.01


def exception_padding(unit: dict, section: dict, rom_ok: bool) -> bool:
    """EXCEPTION PADDING: a C++ function built with -Cpp_exceptions on owns its `.exception` table (prototypes/
    ehsplit.py), which the original linker padded to 4 bytes (a 17-byte table fills 20). Delinked as the padded
    range, it links byte-identically (a shorter range leaves a gap that shifts every overlay), while the object only
    holds the table: objdiff reports 2n/(n+m). With the ROM byte-identical, exactly that ratio for a 1-3 byte pad is
    accepted -- and nothing else. Same for the .data of such a unit (a throw spec's "!std::bad_alloc!" string the
    table points to, 17 bytes in 20)."""
    if not rom_ok:
        return False
    name = section.get("name")
    if name == ".data":
        if not any(x.get("name") == ".exception" for x in unit.get("sections", [])):
            return False
    elif name != ".exception":
        return False
    target = int(section.get("size", 0))
    if target <= 0 or target % 4:
        return False
    pct = float(section.get("fuzzy_match_percent", 0))
    return any(abs(pct - 200.0 * (target - p) / (2 * target - p)) < 0.01 for p in (1, 2, 3))


def changed_files() -> list[str]:
    """Files of the game that differ from the last commit (modified, added, untracked), relative to the game.

    `git status --porcelain` prints paths from the top of the repository: the game's own path (games/H/<game>/ in
    All-nds-decomp-games) is removed, and only the game's files are listed (`-- .`)."""
    prefix = (run(["git", "rev-parse", "--show-prefix"]).stdout or "").strip()
    r = run(["git", "-c", "core.quotepath=off", "status", "--porcelain", "--untracked-files=all", "--", "."])
    files = []
    for line in (r.stdout or "").splitlines():
        path = line[3:].split(" -> ")[-1].strip().strip('"')
        if prefix and path.startswith(prefix):
            path = path[len(prefix):]
        if line[:2].strip() != "D" and (ROOT / path).is_file() and not path.startswith((".studio/", "build/")):
            files.append(path)
    return files


def _rel_tool() -> str:
    """This tool as written from the game's folder: tools/match.py, or ../../../tools/match.py (All-nds-decomp-games)."""
    import os
    try:
        return Path(os.path.relpath(Path(__file__).resolve(), ROOT)).as_posix()
    except ValueError:  # another drive (Windows): the game runs the studio's copy
        return "tools/match.py"


def repo_top() -> Path:
    """Top of the git repository: the game itself, or All-nds-decomp-games/ (its .pre-commit-config.yaml)."""
    top = (run(["git", "rev-parse", "--show-toplevel"]).stdout or "").strip()
    return Path(top) if top else ROOT


def format_changed() -> None:
    """The game repos' CI runs pre-commit (clang-format, trailing whitespace, line endings) and fails on any file it
    would change. Every tool and every contributor runs `verify` before committing, so the changed files are fixed
    here, with the same pinned hooks, BEFORE the build: what verify checks is what gets committed."""
    files = changed_files()
    if not files or not (repo_top() / ".pre-commit-config.yaml").exists():
        return
    import importlib.util
    import shutil
    if importlib.util.find_spec("pre_commit"):
        exe = [sys.executable, "-m", "pre_commit"]
    elif shutil.which("pre-commit"):
        exe = [shutil.which("pre-commit")]
    else:
        print("WARN: pre-commit is not installed (pip install pre-commit): sources not formatted, the CI may fail")
        return
    before = {f: (ROOT / f).read_bytes() for f in files}
    # chunks: Windows limits a command line to 32767 characters; as many files as fit, since each run costs ~10 s
    chunk, length = [], 0
    for f in files:
        if chunk and length + len(f) + 3 > 28000:
            run(exe + ["run", "--files", *chunk])
            chunk, length = [], 0
        chunk.append(f)
        length += len(f) + 3
    run(exe + ["run", "--files", *chunk])
    fixed = [f for f in files if (ROOT / f).is_file() and (ROOT / f).read_bytes() != before[f]]
    if fixed:
        print(f"INFO: pre-commit formatted {len(fixed)} file(s): " + ", ".join(fixed[:5]) + (" ..." if len(fixed) > 5 else ""))


def cmd_verify(args):
    ok = True
    if not args.no_format:
        format_changed()
    r = run(["ninja"])
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 or f"{project.ROM_NAME}: OK" not in out:
        print(out[-4000:])
        print("FAIL: ninja did not produce a matching ROM")
        ok = False
    else:
        print(f"OK  : ROM is byte-identical ({project.ROM_NAME}: OK)")
    rom_ok = ok  # the .ctor exemption below depends on the ROM only, not on another unit failing first
    report = build_report()
    profnames = load_profnames()
    for u in source_units(report):
        if u["metadata"].get("complete"):
            for s in u.get("sections", []):
                # objdiff does not diff .ctor (no fuzzy_match_percent at all): the byte-identical ROM is the proof
                # (rom_ok, not ok: one bad file used to fail every __sinit_ .ctor after it, Spyro 2026-11-16)
                if s["name"] == ".ctor" and "fuzzy_match_percent" not in s and rom_ok:
                    continue
                if float(s.get("fuzzy_match_percent", 0)) < 100.0 and not profile_padding(u, s, profnames) \
                        and not exception_padding(u, s, rom_ok):
                    print(f"FAIL: {u['metadata'].get('source_path')} is marked complete but {s['name']} is "
                          f"{float(s.get('fuzzy_match_percent', 0)):.2f}%")
                    ok = False
    bad = non_ascii_files()
    if bad:
        print("FAIL: non-ASCII characters in " + ", ".join(bad))
        ok = False
    m = report["measures"]
    print(f"INFO: {m.get('matched_functions', 0)}/{m['total_functions']} functions, "
          f"{pct(m, 'matched_code_percent'):.2f}% code")
    rules = rules_report(report) if args.rules else None
    if rules:
        print("INFO: " + rules["summary"] + " (python tools/coderules.py --pending)")
    print("VERIFY PASSED" if ok else "VERIFY FAILED")
    sys.exit(0 if ok else 1)


PARTS = [  # (path prefix, label) of the progress table, first match wins
    ("src/nitro/", "NitroSDK (Nintendo's system library)"),
    ("src/nnsys/", "NitroSystem (Nintendo's middleware)"),
    ("src/wifi/", "NitroWiFi"),
    ("src/dwc/", "NitroDWC (Wi-Fi Connection)"),
    ("src/vct/", "libvct"),
    ("src/msl/", "MSL (C standard library)"),
    ("src/lib/", "Other libraries"),
    ("src/donor/", "Reused from other decompilations, not merged into files yet"),
    ("src/auto/", "Auto-matched (raw m2c output, to clean up)"),
]
STUDIO_URL = "https://github.com/liolu/ds-decomp-studio"


def rules_report(report: dict) -> dict | None:
    """coderules.project_report of this game, written to build/coderules/report.json; None when tools/coderules.py
    is not in the game yet (`studio.py sync-tools`) or cannot read the sources. The matched set is `report`'s, the
    one this command prints (objdiff's report.json; config_report gives the same set from delinks.txt)."""
    try:
        import coderules
        rep = coderules.project_report(project.ROOT, project.CONFIG, report)
        coderules.write_report(project.ROOT, rep)
        rep["summary"] = coderules.summary(rep)
        return rep
    except Exception as e:  # the second number never breaks verify or progress
        print(f"INFO: code rules not checked ({type(e).__name__}: {e})")
        return None


def bar(percent: float, width: int = 20) -> str:
    full = round(percent / 100 * width)
    return "`" + "█" * full + "░" * (width - full) + "`"


def part_of(path: str) -> str:
    for prefix, label in PARTS:
        if path.startswith(prefix):
            return label
    parts = path.split("/")
    return f"Game code: `{'/'.join(parts[:2])}/`" if len(parts) > 2 else "Game code"


def config_report() -> dict:
    """The same measures as objdiff's report.json, read from the configuration only (delinks.txt + symbols.txt of
    every module): a function is matched when it lies in a `complete` file. Seconds instead of a full build, and
    exact as long as `match.py verify` passed on these files."""
    func_re = re.compile(r"^\S+ kind:function\((?:arm|thumb),size=0x([0-9a-f]+)\) addr:0x([0-9a-f]+)", re.M)
    block_re = re.compile(r"^(\S+):\n((?:[ \t]+.*\n?)*)", re.M)
    sec_re = re.compile(r"\.(\w+)\s+start:0x([0-9a-f]+) end:0x([0-9a-f]+)")
    units, total_code, matched_code, total_fn, matched_fn = [], 0, 0, 0, 0
    total_data = matched_data = 0
    for delinks in sorted(project.CONFIG.rglob("delinks.txt")):
        symbols = delinks.with_name("symbols.txt")
        if not symbols.exists():
            continue
        text = delinks.read_text(encoding="utf-8")
        head = text.split("\n\n", 1)[0]
        total_data += sum(int(e, 16) - int(st, 16) for name, st, e in sec_re.findall(head)
                          if name in ("data", "rodata"))
        funcs = [(int(a, 16), int(sz, 16)) for sz, a in func_re.findall(symbols.read_text(encoding="utf-8"))]
        total_code += sum(sz for _, sz in funcs)
        total_fn += len(funcs)
        for m in block_re.finditer(text):
            path, body = m.group(1), m.group(2)
            if not path.startswith("src/") or "complete" not in body.split():
                continue
            secs = sec_re.findall(body)
            inside = [sz for a, sz in funcs if any(n == "text" and int(st, 16) <= a < int(e, 16) for n, st, e in secs)]
            matched_data += sum(int(e, 16) - int(st, 16) for n, st, e in secs if n in ("data", "rodata"))
            matched_code += sum(inside)
            matched_fn += len(inside)
            units.append({"name": path, "metadata": {"source_path": path, "complete": True},
                          "measures": {"matched_functions": len(inside), "total_functions": len(inside),
                                       "matched_code": sum(inside)}})
    measures = {"total_code": total_code, "matched_code": matched_code,
                "matched_code_percent": 100 * matched_code / total_code if total_code else 0,
                "total_data": total_data, "matched_data": matched_data,
                "matched_data_percent": 100 * matched_data / total_data if total_data else 0,
                "total_functions": total_fn, "matched_functions": matched_fn}
    return {"measures": measures, "units": units}


def fresh_report() -> bool:
    """report.json is newer than every delinks.txt / symbols.txt."""
    if not REPORT.exists():
        return False
    newest = max((q.stat().st_mtime for q in project.CONFIG.rglob("*.txt")), default=0)
    return REPORT.stat().st_mtime >= newest


def cmd_progress(args):
    """Writes the progress section of README.md (created after the introduction when missing). Without --rebuild,
    objdiff's report.json is used when it is up to date, else the measures are read from the configuration
    (config_report: no build)."""
    import datetime
    report = load_report(True) if args.rebuild else (load_report(False) if fresh_report() else config_report())
    m = report["measures"]
    code, data = pct(m, "matched_code_percent"), pct(m, "matched_data_percent")
    parts = {}
    for u in source_units(report):
        path = u["metadata"].get("source_path", u["name"])
        um = u["measures"]
        row = parts.setdefault(part_of(path), [0, 0, 0, 0])
        row[0] += 1
        row[1] += int(um.get("matched_functions", 0))
        row[2] += int(um.get("total_functions", 0))
        row[3] += int(um.get("matched_code", 0) or 0)
    total_code = int(m.get("total_code", 0) or 0)
    lines = ["<!-- progress:start -->",
             f"{bar(code)} **{code:.2f}%** of the code matched · data {data:.2f}% · "
             f"{m.get('matched_functions', 0)}/{m['total_functions']} functions",
             ""]
    rules = rules_report(report) if args.rules else None
    if rules:
        t = rules["totals"]
        counted = t["functions"] - t["original_asm"]
        by_rule = ", ".join(f"{r}: {n}" for r, n in rules["by_rule"].items())
        lines += [f"**{t['rules_matched']}/{counted}** functions matched under the "
                  f"[code rules]({STUDIO_URL}/blob/main/CODE-RULES.md) · {t['pending']} MATCH-PENDING "
                  f"(byte-identical, source not finished{': ' + by_rule if by_rule else ''}) · "
                  f"{t['original_asm']} ORIGINAL-ASM (listed apart, counted neither way) · "
                  f"{t['placeholders']} matched functions still use placeholder names",
                  ""]
    lines += ["| Part of the code | Files | Functions | Share of all code |",
              "|---|---|---|---|"]
    for label, (files, done, total, matched) in sorted(parts.items(), key=lambda kv: -kv[1][3]):
        share = 100 * matched / total_code if total_code else 0
        lines.append(f"| {label} | {files} | {done}/{total} | {share:.2f}% |")
    lines += ["",
              f"*Updated {datetime.date.today().isoformat()} by `python {_rel_tool()} progress` "
              f"([DS Decomp Studio]({STUDIO_URL})). A function counts only when it compiles to the exact same bytes "
              f"and the ROM still rebuilds byte for byte"
              + ("; it counts under the code rules only when its source also passes every [match] rule "
                 "(`python tools/coderules.py --pending`).*" if rules else ".*"),
              "<!-- progress:end -->"]
    block = "\n".join(lines)
    text = README.read_text(encoding="utf-8")
    if "<!-- progress:start -->" in text:
        new = re.sub(r"<!-- progress:start -->.*?<!-- progress:end -->", lambda _m: block, text, flags=re.S)
    else:
        # after the introduction: before the first code block or second-level title
        mm = re.search(r"^(```|## )", text, re.M)
        at = mm.start() if mm else len(text)
        new = text[:at].rstrip("\n") + "\n\n## Progress\n\n" + block + "\n\n" + text[at:]
    README.write_text(new, encoding="utf-8", newline="\n")
    print(f"README.md progress updated: {code:.2f}% code, {m.get('matched_functions', 0)}/{m['total_functions']} functions")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in [("status", cmd_status), ("worklist", cmd_worklist), ("progress", cmd_progress)]:
        p = sub.add_parser(name)
        p.add_argument("--rebuild", action="store_true", help="Run ninja report first")
        p.set_defaults(fn=fn)
    sub.choices["worklist"].add_argument("-n", type=int, default=20)
    p = sub.add_parser("check")
    p.add_argument("function")
    p.add_argument("--diff", action="store_true", help="Show target/candidate disassembly when not matching")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("verify")
    p.add_argument("--no-format", action="store_true", help="Do not run pre-commit on the changed files first")
    p.set_defaults(fn=cmd_verify)
    for name in ("verify", "progress"):
        sub.choices[name].add_argument("--rules", action="store_true",
                                       help="Also count the functions matched under the code rules (tools/coderules.py)")
    args = ap.parse_args()
    if args.cmd == "verify":
        # A run of auto_match / donor_match killed while integrating left unverified files: undo that first
        # (nothing happens while a pipeline is running: it is the one calling verify)
        from pipeline_lock import recover
        recover()
    args.fn(args)


if __name__ == "__main__":
    main()
