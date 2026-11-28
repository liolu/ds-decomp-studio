"""common.py - shared helpers of the prototypes/sonnet/ tools (LLM-assisted matching, prototypes 2026-11-28).

Imports the game tools (workbench, auto_match, probe_compiler) with cwd = the game folder, like every gametool.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GT = HERE.parent.parent  # studio/gametools
sys.path.insert(0, str(GT))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "c2asm"))
WORKSPACE = GT.parents[1]  # decomp ds/
OBJDUMP = "arm-none-eabi-objdump"

_wb = None


def wb():
    """workbench, imported once (it reads the game's project files on import)."""
    global _wb
    if _wb is None:
        import workbench
        workbench.MISS_SOURCE = "sonnet-proto"
        _wb = workbench
    return _wb


def module_of(name: str) -> str:
    w = wb()
    ov = w.overlay_index().get(name)
    mod = "main" if ov is None else ("itcm" if ov < 0 else f"ov{ov:03d}")
    w.select_module(name)
    return mod


def game_dir() -> Path:
    from project import ROOT
    return ROOT


def out_dir(tool: str) -> Path:
    p = game_dir() / "build" / "sonnet" / tool
    p.mkdir(parents=True, exist_ok=True)
    return p


def func_span(src: str, name: str) -> tuple[int, int] | None:
    """(first line, last line), 1-based, of the definition of NAME in SRC."""
    m = re.search(rf"^[^\n;]*\b{re.escape(name)}\s*\([^;{{]*\)\s*\{{", src, re.M)
    if not m:
        return None
    depth, i = 0, src.index("{", m.start())
    start_line = src.count("\n", 0, m.start()) + 1
    while i < len(src):
        c = src[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return start_line, src.count("\n", 0, i) + 1
        i += 1
    return None


def func_body(src: str, name: str) -> str | None:
    sp = func_span(src, name)
    if not sp:
        return None
    lines = src.splitlines()
    return "\n".join(lines[sp[0] - 1:sp[1]])


def objdump_lines(obj: Path) -> str:
    r = subprocess.run([OBJDUMP, "-d", "-r", "--dwarf=decodedline", str(obj)], capture_output=True, text=True)
    return r.stdout


def norm_ins(s: str) -> str:
    s = s.split(";")[0].split("@")[0].strip()
    s = re.sub(r"\s+", " ", s).replace(", ", ",")
    s = re.sub(r"0x[0-9a-f]{6,}", "X", s)
    return s


def opcode(s: str) -> str:
    return norm_ins(s).split(" ")[0]


def jdump(p: Path, obj) -> None:
    p.write_text(json.dumps(obj, indent=1), encoding="utf-8")
