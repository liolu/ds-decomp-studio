"""magicdiv.py MAGIC [SHIFT] [--signed] : the divisor behind a division by a constant that mwcc compiled to
`umull/smull lo, hi, x, MAGIC` then `lsr/asr hi, #SHIFT`.

The quotient is (x * MAGIC) >> (32 + SHIFT), so the divisor is about 2^(32+SHIFT) / MAGIC. With SHIFT given, prints
that divisor and checks it on a range of x; without it, prints the candidate divisor for each shift 0..31 (the one
the code uses must come from the asm: the sample check passes for most shifts). HoM r59 b21 Move_FlyArms: 0x248926db with `>> 14` is
`/ 114800`; an agent had guessed `/ 0x1C000` from the shape.
Technique id: magic-divisor. Origin: Heroes of Mana r59 b21 (2026-12-09).
"""
import sys


def divisor(magic: int, shift: int) -> int:
    return round((1 << (32 + shift)) / magic)


def exact(magic: int, shift: int, d: int, signed: bool) -> bool:
    """does (x * magic) >> (32 + shift) give x / d for x in a sample of the range?"""
    xs = list(range(0, 1 << 16, 7)) + [(1 << 31) - 1 - k * 9973 for k in range(2000)]
    for x in xs:
        q = (x * magic) >> (32 + shift)
        if signed and magic >= 1 << 31:  # smull with a "negative" magic adds x back
            q = (x * (magic - (1 << 32)) + (x << 32)) >> (32 + shift)
        if q != x // d:
            return False
    return True


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if not args:
        raise SystemExit(__doc__)
    signed = '--signed' in sys.argv
    magic = int(args[0], 0)
    shifts = [int(args[1], 0)] if len(args) > 1 else range(32)
    for s in shifts:
        d = divisor(magic, s)
        if d < 2:
            continue
        ok = exact(magic, s, d, signed)
        print(f'shift {s:2d}: / {d} (0x{d:x}){"  exact" if ok else ""}')


if __name__ == '__main__':
    main()
