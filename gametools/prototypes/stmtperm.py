"""stmtperm.py NAME FILE PROFILE START END [LIMIT] : every order of lines START..END of FILE (1-based, inclusive,
up to LIMIT orders, default 300), judged in 4 workers; the best is written to FILE.sp.c. Lines are moved as they
are: give a block of declarations (any scope, unlike declperm.py which only takes the function's leading ones) or of
independent statements (semantics NOT checked).

Origin: Heroes of Mana r55 list25 (2026-12-07), agent script: the declarations moved into an inner `if` block of
SearchXZinCutModel, permuted, took it 16 -> 4 diffs (then MATCH). Technique id: stmt-perm."""
import sys, itertools
import os
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hunt
def job(a):
    name, text, prof = a
    r = hunt._judge((name, text, prof))
    return (0 if r.get('match') else (r.get('diffs') or 9999) + 1000*abs((r.get('size') or 0)-(r.get('target_size') or 0))), text
if __name__ == '__main__':
    if len(sys.argv) < 6:
        print(__doc__); sys.exit(1)
    name, f, prof, s, e = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
    lim = int(sys.argv[6]) if len(sys.argv) > 6 else 300
    L = open(f).read().split('\n')
    blk = L[s-1:e]
    vs = []
    for p in itertools.permutations(blk):
        vs.append('\n'.join(L[:s-1] + list(p) + L[e:]))
        if len(vs) >= lim: break
    hunt._init(True)
    jobs = [(name, v, prof) for v in vs]
    res = None
    if not os.environ.get('STMTPERM_INPROC'):  # sandboxed agent shells refuse worker processes (WinError 5 / 87)
        try:
            with Pool(4, initializer=hunt._init, initargs=(True,)) as pool:
                res = pool.map_async(job, jobs).get(max(120, 30 * len(jobs) / 4))
        except Exception as ex:
            print(f'no worker processes ({type(ex).__name__}): judging in this process', flush=True)
    if res is None:
        res = [job(j) for j in jobs]
    res.sort(key=lambda x: x[0])
    print('best', res[0][0], 'base', job((name, '\n'.join(L), prof))[0])
    open(f + '.sp.c', 'w', encoding='utf-8', newline='\n').write(res[0][1])
