"""dupsyms.py [--dry-run] - give a unique name to the symbols that share one name inside a module's symbols.txt.

dsd names the exception tables of a function after its address (@ET@<addr>, @EX@<addr>). Functions of different
overlays share addresses, so the tables kept in main can get the same name twice: the linker keeps one definition,
the references of the other land on it and the ROM shifts ("Symbol @ET@... multiply defined", check_symbols fails,
every verify of the game fails). The second and later ones get _<their address> appended. Run from the game dir."""
import re
import sys
from pathlib import Path

LINE = re.compile(r"^(\S+)( kind:\S+.* addr:0x)([0-9a-f]+)(.*)$")


def fix(path: Path, dry: bool) -> int:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    names = [m.group(1) for m in (LINE.match(l.rstrip("\r\n")) for l in lines) if m]
    taken, seen, n = set(names), set(), 0
    for i, l in enumerate(lines):
        body = l.rstrip("\r\n")
        m = LINE.match(body)
        if not m:
            continue
        name = m.group(1)
        if name in seen:
            new = f"{name}_{m.group(3)}"
            while new in taken:
                new += "_"
            taken.add(new)
            lines[i] = new + body[len(name):] + l[len(body):]
            print(f"{path}: {name} at 0x{m.group(3)} -> {new}")
            n += 1
        seen.add(name)
    if n and not dry:
        path.write_text("".join(lines), encoding="utf-8", newline="")
    return n


def main() -> int:
    dry = "--dry-run" in sys.argv
    total = sum(fix(p, dry) for p in sorted(Path("config").rglob("symbols.txt")))
    print(f"{total} duplicate symbol name(s) {'found' if dry else 'renamed'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
