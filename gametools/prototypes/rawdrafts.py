"""rawdrafts.py OUT.json [-j N] : fresh m2c drafts of every open function (raw, and with abisweep's signatures), for normsweep.py --start."""
import json
import re
import subprocess
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import armsweep  # noqa: E402,F401
import abisweep  # noqa: E402

am, vs = abisweep.am, abisweep.vs


def one(job):
    f, asm = job
    d = vs.draft(job)
    out = [d[3]] if d else []
    try:
        r = abisweep.variants((f, asm, d[3] if d else None))
        out += [x if isinstance(x, str) else x[3] for x in (r[0] if r and isinstance(r[0], list) else r)][:14]
    except Exception as e:  # noqa: BLE001
        print(f[0], repr(e)[:80])
    return f, list(dict.fromkeys(out))


if __name__ == '__main__':
    j = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    cand = [f for f in vs.candidates() if 8 <= f[1]]
    asm = vs.asm_index(f[0] for f in cand)
    every = {}
    for p in sorted(Path('build/hunt/allasm').rglob('*.s')):
        for m in re.finditer(r'^(\S+): .*?^\s+(?:arm|thumb)_func_end \1$', p.read_text(encoding='utf-8'), re.S | re.M):
            every.setdefault(m[1], m[0])
    arity, returns, maybe, stack = abisweep.abi(every, j, False)
    pre = subprocess.run(['gcc', '-E', '-P', '-I', str(am.ROOT / 'include'), '-x', 'c', str(am.ROOT / 'include' / 'm2c.h')], capture_output=True, text=True, check=True).stdout
    with Pool(j, initializer=abisweep.init, initargs=((arity, returns, pre, maybe, stack),)) as p:
        r = p.map(one, [(f, asm[f[0]]) for f in cand if f[0] in asm], chunksize=4)
    out = [(f[0], 9000, f[1], f[2], s, False) for f, v in r for s in v]
    Path(sys.argv[1]).write_text(json.dumps(out), encoding='utf-8')
    print(len(cand), 'functions', len(out), 'drafts')
