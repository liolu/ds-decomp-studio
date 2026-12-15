"""postsched.py FILE.c FUNC [--profile P] : trace BOTH list-scheduling passes of mwcc 2.0/sp1p5 (Frida), labelled.

KEY FINDING (Ghidra mwcc-re/out + this trace, 2026-12-15): there is no separate post-RA scheduler, and the post-RA
pass does NOT reschedule the code the pre-RA pass already scheduled. So an instruction order seen after colouring
is decided by the PRE-RA scheduler (on vregs), usually in its register-PRESSURE mode.
  Backend driver FUN_00471850 calls the pass driver FUN_004ff8c0 twice:
    "pre-RA"  : after peephole 1, before FUN_004fce80 and coloring FUN_00513ca0 (vregs);
    "post-RA" : after coloring, peephole 2, FUN_004fd380/FUN_004fbf70, prologue FUN_004fd9e0, epilogue FUN_004fe100,
                FUN_00503bf0/FUN_00503c10 (physical registers).
  FUN_004ff8c0 runs FUN_004ff750 on each block with > 1 pcode and (block +0x2a & 0x11b) == 0, then sets flag 8 in
  +0x2a. Flag 8 is in the mask: every block scheduled pre-RA is SKIPPED post-RA. Post-RA only schedules blocks
  that did not exist or had <= 1 pcode before (prologue/epilogue blocks). Checked on func_ov121_020eb3e0: post-RA
  schedules 2 blocks (prologue/epilogue), the loop body keeps exactly its pre-RA pick order.
  DAT_0063a364 is 1 during the pre-RA pass (reset to 0 at the end of FUN_00513ca0): the kind tie-break and the
  pressure mode only exist pre-RA.

FUN_004ff750 (one block): a DAG node per pcode (FUN_004fedb0, 0x1c bytes: +0 next, +4 prev, +8 successor edges
  {next, node, u16 latency}, +0xc pcode, +0x10 latency (machine table +8 = SchedulerARM9 FUN_004f5bd0), +0x12 kind
  (FUN_004febf0), +0x14 earliest cycle, +0x16 deadline, +0x18 height, +0x1a unscheduled preds). The block's pcode
  list is walked from its LAST pcode (+0x18, prev link +4) and each node is pushed at the head of the ready list
  (FUN_004fee20), so the ready list is in PROGRAM order (the codegen order before scheduling). Deadline
  (FUN_004ff530) = DAT_00616688 (critical path of the block) - height. Issue width (table[0]) = 1 on ARM9: one pick
  per cycle; after a pick the successors' preds drop and earliest = max(earliest, cycle + edge latency)
  (FUN_004ff710); FUN_004fe910 updates the live-register counts.
Picker FUN_004ff590(list, cycle). Candidate = preds 0 AND earliest <= cycle AND machine check (table +0x10) ok.
  PRESSURE mode (pre-RA only: DAT_0063a364 and FUN_004fea00 = live regs of class 0 DAT_00616680 >= limit
  DAT_0061667c): the candidate with the smallest FUN_004fea30 score wins, the FIRST IN PROGRAM ORDER on ties.
    score = 16, -(1+k) for every vreg this pcode reads for the last time, +k for every vreg it defines without reading
    (k = max(1, live - limit)). Typically 13 = frees two, 15 = frees one and defines one, 17 = defines only.
  Normal mode: best = first candidate in program order; a later candidate n replaces it when
    1. n urgent (deadline <= cycle) and best not (a non-urgent n never beats an urgent best);
    2. same urgency and unl(n) > unl(best), unl = successors with exactly 1 unscheduled pred (FUN_004ff560);
    3. same unl and height(n) > height(best);
    4. pre-RA only: same height and kind(n) < kind(best) (0 copy, 1 no reg def, 2 def+use, 3 pcode flag 2, 4 def);
    5. otherwise the one EARLIER IN PROGRAM ORDER stays.

What moves a node at source level: (a) in pressure mode only the score and the program order count: a value read
  for the last time frees a register (lower score, earlier); among equal scores the pcode generated first wins, so
  the codegen order of the expression leaves decides; (b) in normal mode: urgency (deadline from height), unblocked
  successors, height (a longer chain below = earlier), kind; (c) whether a cycle is in pressure mode depends on the
  live count, i.e. on what was already picked and on how many values are live across the block (loop invariants,
  params kept in registers). Expression-level rewrites that the optimizer normalizes (temps, argument order,
  commutative operand order) do not change the codegen order; check with --order (program index #) before judging.

Output: per pass and block, per cycle, the ready candidates (--all: every node) with U (urgent), unl, h, dl, kind,
  earliest, preds, list position, program index (#), machine check, pressure score, the final instruction it became
  (pcode -> object code through the final pcode list at FUN_004fe660) and the pcode; the pick is marked ->, every
  loser gets the criterion that beat it, and the picker is re-simulated (a warning if it disagrees).
  Options: --pass pre|post|all, --block N, --cycles a-b, --dag, --blocks, --order (pick order only),
  --target T.s (target listing, one instruction per line, e.g. workbench judge with WB_FULL=1 -> full.t): for each
  block, the target's pick order (instructions matched by text without registers) and the first cycle where ours
  differs, with the node the target wants and why the picker took another one.
"""
import argparse, os, shutil, struct, subprocess, sys, tempfile, time
from pathlib import Path
import frida
sys.path.insert(0, str(Path(__file__).parent))
import radump

JS = r"""
const DRV = ptr('0x004ff8c0'), SCHED = ptr('0x004ff750'), PICK = ptr('0x004ff590'), CURFN = ptr('0x0063a79c');
const PRESS = ptr('0x004fea30'), MODE = ptr('0x0063a364'), TABLE = ptr('0x00616684'), CRIT = ptr('0x00616688');
const LIM = ptr('0x0061667c'), LIVE = ptr('0x00616680');
function fname() { try { return CURFN.readPointer().add(8).readPointer().add(10).readCString(); } catch (e) { return '?'; } }
function pc(p) {
  const n = p.add(0x2c).readS16(); const ops = [];
  for (let k = 0; k < n && k < 10; k++) { const o = p.add(0x2e + k * 0xe);
    const kind = o.readU8(), fl = o.add(2).readU16(), r = o.add(4).readS16();
    if (kind === 0) ops.push(((fl & 2) ? 'D' : '') + ((fl & 1) ? 'U' : '') + ':' + r);
    else if (kind === 1) ops.push('r' + r);
    else ops.push('k' + kind + ':' + o.add(6).readS32()); }
  return {op: p.add(0x28).readU16(), ops: ops.join(' '), fl: p.add(0xc).readU32()};
}
function unl(node) { let c = 0; let s = node.add(8).readPointer();
  while (!s.isNull()) { if (s.add(4).readPointer().add(0x1a).readS16() === 1) c++; s = s.readPointer(); } return c; }
let pas = {}, blk = 0, idx = {}, inPick = false, res = {}, press = {}, resHooked = false, curPass = 0;
Interceptor.attach(DRV, { onEnter() { const f = fname(); pas[f] = (pas[f] || 0) + 1; curPass = pas[f]; blk = 0; } });
Interceptor.attach(SCHED, { onEnter(args) {
  blk++; idx = {}; let p = args[0].add(0x18).readPointer(); let i = 0;
  const tmp = [];  // +0x18 = LAST pcode, +4 = previous: walk backwards, number in program order
  while (!p.isNull() && i++ < 5000) { tmp.push(p.toString()); p = p.add(4).readPointer(); }
  for (let k = 0; k < tmp.length; k++) idx[tmp[k]] = tmp.length - 1 - k;
  if (!resHooked) { resHooked = true; const t = TABLE.readPointer();
    const w = []; for (let k = 0; k < 8; k++) w.push(t.add(4 * k).readU32().toString(16));
    send({table: w, width: t.readS32()});
    Interceptor.attach(t.add(0x10).readPointer(), { onEnter(a) { this.p = a[0]; },
      onLeave(r) { if (inPick) res[this.p.toString()] = r.toInt32(); } }); }
}});
Interceptor.attach(ptr('0x004fe660'), { onEnter() {  // final code: blocks forward (+0), pcodes +0x14 first, +0 next
  const f = fname(); const out = []; let b = ptr('0x0063a828').readPointer(); let g = 0;
  while (!b.isNull() && g++ < 5000) { let p = b.add(0x14).readPointer(); let h = 0;
    while (!p.isNull() && h++ < 5000) { out.push([p.toString(), p.add(0x28).readU16()]); p = p.readPointer(); }
    b = b.readPointer(); }
  send({final: out, fn: f});
}});
Interceptor.attach(PRESS, { onEnter(a) { this.p = a[0]; }, onLeave(r) { if (inPick) press[this.p.toString()] = r.toInt32(); } });
Interceptor.attach(PICK, {
  onEnter(args) {
    inPick = true; res = {}; press = {};
    this.cyc = args[1].toInt32() & 0xffff; const c = []; let n = args[0]; let pos = 0;
    while (!n.isNull()) {
      const su = []; let e = n.add(8).readPointer();
      while (!e.isNull()) { su.push([e.add(4).readPointer().toString(), e.add(8).readU16()]); e = e.readPointer(); }
      const p = n.add(0xc).readPointer();
      c.push({id: n.toString(), p: p.toString(), su: su, pc: pc(p), num: idx[p.toString()], pos: pos++,
              pred: n.add(0x1a).readS16(), early: n.add(0x14).readU16(), dl: n.add(0x16).readU16(),
              h: n.add(0x18).readU16(), lat: n.add(0x10).readU16(), kind: n.add(0x12).readU16(), unl: unl(n)});
      n = n.readPointer();
    }
    this.c = c; this.mode = MODE.readU32(); this.crit = CRIT.readS16();
    this.lim = LIM.readS32(); this.live = LIVE.readS32();
  },
  onLeave(ret) {
    inPick = false;
    for (const x of this.c) { x.res = res[x.p]; x.press = press[x.p]; }
    send({fn: fname(), pass: curPass, blk: blk, cyc: this.cyc, cand: this.c, mode: this.mode, crit: this.crit,
          lim: this.lim, live: this.live, pick: ret.isNull() ? null : ret.toString()});
  }
});
"""


def func_bytes(obj, name):
    d = Path(obj).read_bytes()
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, _ = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    for s in secs:
        if s[1] != 2:
            continue
        st = secs[s[6]]
        for i in range(s[5] // 16):
            nm, val, size, _i, _o, shndx = struct.unpack_from("<IIIBBH", d, s[4] + i * 16)
            end = d.index(b"\0", st[4] + nm)
            if d[st[4] + nm:end].decode() == name and shndx < len(secs):
                sec = secs[shndx]
                return d[sec[4] + val: sec[4] + val + size]
    return None


def disasm(code):
    od = shutil.which("arm-none-eabi-objdump")
    if not od or not code:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "c.bin"; f.write_bytes(code)
        r = subprocess.run([od, "-D", "-b", "binary", "-marm", str(f)], capture_output=True, text=True)
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0].strip().endswith(":"):
            out.append(" ".join(parts[2:]).split(";")[0].strip())
    return out


def ready(c, cyc):
    return c["pred"] == 0 and c["early"] <= cyc and c.get("res", 1) != 0


def why_lost(n, best, cyc, mode):
    """Criterion by which `best` (the pick) beats candidate n, mirroring FUN_004ff590."""
    ub, un = best["dl"] <= cyc, n["dl"] <= cyc
    if ub != un:
        return "urgency"
    if best["unl"] != n["unl"]:
        return f"unl {n['unl']}<{best['unl']}"
    if best["h"] != n["h"]:
        return f"h {n['h']}<{best['h']}"
    if mode and best["kind"] != n["kind"]:
        return f"kind {n['kind']}>{best['kind']}"
    return "program order (earlier wins)" if n["pos"] > best["pos"] else "program order?"


def why_score(n, best):
    if n.get("press") is None or best.get("press") is None:
        return "score"
    if n["press"] != best["press"]:
        return f"score {n['press']}>{best['press']}"
    return "score tie, earlier in program order wins"


def norm(ins):
    """Instruction text without registers (to match ours against the target)."""
    import re
    ins = ins.split("@")[0].strip()
    if re.match(r"b[a-z]*\s+(0x)?[0-9a-f]+$", ins):  # branch: the absolute target differs between listings
        return ins.split()[0] + " T"
    return re.sub(r"\b(r\d+|sl|fp|ip|lr|sp|sb)\b", "R", ins)


def target_report(ev, label, fin_idx, asm, tgt, show):
    """Per block: our pick order vs the target's (same addresses, instructions matched by text), first divergence."""
    groups = {}
    for e in ev:
        if e["pick"]:
            groups.setdefault((e["pass"], e["blk"]), []).append(e)
    for (ps, b), es in sorted(groups.items()):
        nodes = {c["id"]: c for c in es[0]["cand"]}
        ks = sorted(fin_idx[c["p"]] for c in nodes.values() if c["p"] in fin_idx)
        if not ks:
            continue
        lo, hi = ks[0], ks[-1]
        ours = {}  # normalized text -> our nodes in final order
        for c in sorted(nodes.values(), key=lambda c: fin_idx.get(c["p"], 1 << 30)):
            if c["p"] in fin_idx:
                ours.setdefault(norm(asm[fin_idx[c["p"]]]), []).append(c)
        want, miss = [], []
        for k in range(lo, min(hi, len(tgt) - 1) + 1):
            lst = ours.get(norm(tgt[k]))
            if lst:
                want.append(lst.pop(0))
            else:
                miss.append(f"{k * 4:x}: {tgt[k]}")
        es = [e for e in es if nodes[e["pick"]]["p"] in fin_idx]  # pcodes deleted later (peephole) do not count
        got = [nodes[e["pick"]] for e in es]
        same = [x["id"] for x in got] == [w["id"] for w in want]
        print(f"\n=== {label[ps]} block {b}: final {lo * 4:x}-{hi * 4:x}, "
              + ("SAME ORDER as the target" if same else "order differs from the target"))
        if miss:
            print("  target instructions with no counterpart here (other registers/immediates?): " + "; ".join(miss[:6]))
        if same:
            continue
        print("  ours  : " + " ".join(f"#{x['num']}" for x in got))
        print("  target: " + " ".join(f"#{x['num']}" for x in want))
        for i, (e, w) in enumerate(zip(es, want)):
            if e["pick"] == w["id"]:
                continue
            cyc = e["cyc"]; c = {x["id"]: x for x in e["cand"]}
            pk, wn = c[e["pick"]], c.get(w["id"], w)
            pressure = bool(e["mode"]) and e["lim"] <= e["live"]
            print(f"  first difference at cycle {cyc} (pick {i}){' in PRESSURE mode' if pressure else ''}:")
            print(f"    picked #{pk['num']}: {show(pk)}  score {pk.get('press')} unl {pk['unl']} h {pk['h']} dl {pk['dl']}")
            print(f"    target #{wn['num']}: {show(wn)}  score {wn.get('press')} unl {wn['unl']} h {wn['h']} dl {wn['dl']}"
                  f" pred {wn['pred']} early {wn['early']}")
            if not ready(wn, cyc):
                print("    -> the target's node is NOT READY here in our DAG (an extra dependency or latency in ours)")
            elif pressure:
                print("    -> " + why_score(wn, pk) + " (target needs a lower score, or an equal score and an earlier pcode)")
            else:
                print("    -> " + why_lost(wn, pk, cyc, e["mode"]))
            break


def simulate(cands, cyc, mode, pressure):
    rd = [c for c in sorted(cands, key=lambda c: c["pos"]) if ready(c, cyc)]
    if not rd:
        return None
    if pressure:
        best = rd[0]
        for n in rd[1:]:
            if n.get("press") is not None and best.get("press") is not None and n["press"] < best["press"]:
                best = n
        return best["id"]
    best = rd[0]
    for n in rd[1:]:
        ub, un = best["dl"] <= cyc, n["dl"] <= cyc
        if ub and not un:
            continue
        if un and not ub:
            best = n; continue
        if n["unl"] != best["unl"]:
            if n["unl"] > best["unl"]:
                best = n
            continue
        if n["h"] != best["h"]:
            if n["h"] > best["h"]:
                best = n
            continue
        if mode and n["kind"] < best["kind"]:
            best = n
    return best["id"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file"); ap.add_argument("func")
    ap.add_argument("--profile", help="compiler profile, e.g. '2.0/sp1p5 -flag no-opt_strength_reduction' "
                    "(default: the file's /* compiler: */ line); only 2.0/sp1p5 is instrumented")
    ap.add_argument("--pass", dest="pas", default="all", help="pre | post | all | a pass number")
    ap.add_argument("--block", type=int, default=0, help="only this block (1-based within the pass)")
    ap.add_argument("--cycles", default="", help="a-b: only these cycles")
    ap.add_argument("--all", action="store_true", help="also list candidates that are not ready")
    ap.add_argument("--dag", action="store_true", help="dump the DAG at the first pick of each block")
    ap.add_argument("--blocks", action="store_true", help="list passes/blocks and stop")
    ap.add_argument("--order", action="store_true", help="only the pick order (program index, final instruction)")
    ap.add_argument("--target", help="target listing (one instruction per line): first divergence per block")
    ap.add_argument("--wait", type=float, default=110)
    a = ap.parse_args()
    flags = radump.flags_for(a.file)
    if a.profile:
        prof = a.profile.split()
        if prof[0] != "2.0/sp1p5":
            sys.exit("only 2.0/sp1p5 has the addresses this tool hooks")
        base = list(radump.FLAGS)
        if str(a.file).lower().endswith(('.cpp', '.cp', '.cc')):
            base = [x if x != '-lang=c' else '-lang=c++' for x in base]
        flags = base + prof[1:]
    else:
        try:
            first = open(a.file, encoding="utf-8", errors="replace").readline()
            if first.startswith("/* compiler:") and first.split()[2] != "2.0/sp1p5":
                print(f"warning: file profile {first.split()[2]} is not 2.0/sp1p5, tracing sp1p5 anyway")
        except (OSError, IndexError):
            pass
    obj = "postsched_tmp.o"
    cwd = Path(a.file).resolve().parent
    dev = frida.get_local_device()
    args = [str(radump.MWCC)] + flags + ["-i", str(radump.INCLUDE), "-c", Path(a.file).name, "-o", obj]
    pid = dev.spawn(args, cwd=str(cwd)); s = dev.attach(pid); ev = []; info = {}
    def on(m, d):
        if m["type"] != "send":
            print(m); return
        p = m["payload"]
        if "table" in p:
            info.update(p)
        elif "final" in p:
            if p["fn"] == a.func:
                info["final"] = p["final"]
        elif p["fn"] == a.func:
            ev.append(p)
    sc = s.create_script(JS); sc.on("message", on); sc.load()
    done = []; s.on("detached", lambda *x: done.append(1)); dev.resume(pid)
    t0 = time.time()
    while not done and time.time() - t0 < a.wait:
        time.sleep(0.05)
    if not done:
        print(f"warning: compile still running after {a.wait:.0f} s, trace cut", flush=True)
        try:
            dev.kill(pid)
        except Exception:
            pass
    if not ev:
        sys.exit(f"no scheduler call seen for {a.func}")
    passes = sorted({e["pass"] for e in ev})
    label = {p: ("pre-RA" if p == passes[0] else "post-RA") for p in passes} if len(passes) == 2 else \
            {p: f"pass{p}" for p in passes}
    # final code (FUN_004fe660 entry) in order = the object's instructions: pcode pointer -> final asm line.
    # Pcodes keep their address from pre-RA scheduling to the end, so pre-RA nodes get their final instruction too.
    asm = disasm(func_bytes(cwd / obj, a.func)) if done else []
    fin, opname, fin_idx = {}, {}, {}
    final = info.get("final", [])
    if asm and final:
        if len(asm) < len(final):
            print(f"warning: {len(final)} final pcodes but {len(asm)} instructions: labels may be shifted")
        for k, (p, op) in enumerate(final):
            if k < len(asm):
                fin[p] = f"{k * 4:3x}: {asm[k]}"; fin_idx[p] = k
                opname.setdefault(op, asm[k].split()[0])

    def show(c):
        o = c["pc"]["op"]
        f = fin.get(c["p"])
        return (f"[{f}]" if f else f"[gone] {opname.get(o, '?')}") + f"  (op 0x{o:x} {c['pc']['ops']})"
    if a.blocks:
        seen = {}
        for e in ev:
            seen.setdefault((e["pass"], e["blk"]), e)
        for (p, b), e in sorted(seen.items()):
            print(f"{label[p]} block {b}: {len(e['cand'])} nodes, crit {e['crit']}, mode {e['mode']}; "
                  + " | ".join(show(c) for c in sorted(e["cand"], key=lambda c: c["num"] or 0)[:3]))
        return
    if a.target:
        tgt = [l.strip() for l in Path(a.target).read_text().splitlines() if l.strip()]
        target_report([e for e in ev if a.pas in ("all", label[e["pass"]].split("-")[0], str(e["pass"]))
                       and (not a.block or e["blk"] == a.block)], label, fin_idx, asm, tgt, show)
        return
    if a.order:  # pick order per block: #program-index and final instruction, PRESSURE picks starred
        cur = None
        for e in ev:
            if e["pick"] is None or (a.block and e["blk"] != a.block):
                continue
            if a.pas not in ("all", label[e["pass"]].split("-")[0], str(e["pass"])):
                continue
            if (e["pass"], e["blk"]) != cur:
                cur = (e["pass"], e["blk"]); print(f"{label[e['pass']]} block {e['blk']}:")
            c = next(c for c in e["cand"] if c["id"] == e["pick"])
            pr = "*" if e["mode"] and e["lim"] <= e["live"] else " "
            print(f"  c{e['cyc']:<3}{pr} #{c['num']:<3} {show(c)}")
        return
    lo, hi = (int(x) for x in a.cycles.split("-")) if a.cycles else (0, 1 << 30)
    shown = set(); mism = 0
    print(f"machine table {info.get('table')} issue width {info.get('width')}")
    for e in ev:
        lb = label[e["pass"]]
        if a.pas not in ("all", lb.split("-")[0], str(e["pass"])):
            continue
        if a.block and e["blk"] != a.block:
            continue
        key = (e["pass"], e["blk"])
        if key not in shown:
            shown.add(key)
            print(f"\n=== {lb} (driver call {e['pass']}) block {e['blk']}: {len(e['cand'])} nodes, critical path "
                  f"{e['crit']}, DAT_0063a364={e['mode']} ({'kind tie-break on' if e['mode'] else 'no kind tie-break'})")
            if a.dag:
                nm = {c["id"]: f"#{c['num']}" for c in e["cand"]}
                for c in sorted(e["cand"], key=lambda c: c["num"] or 0):
                    print(f"   #{c['num']:<3} h {c['h']:2d} lat {c['lat']} kind {c['kind']} {show(c)[:60]:60s} -> "
                          + " ".join(f"{nm.get(x, '?')}:{l}" for x, l in c["su"]))
        if e["pick"] is None or not (lo <= e["cyc"] <= hi):
            continue
        pressure = bool(e["mode"]) and e["lim"] <= e["live"]
        best = next((c for c in e["cand"] if c["id"] == e["pick"]), None)
        sim = simulate(e["cand"], e["cyc"], e["mode"], pressure)
        flag = "" if sim == e["pick"] else "  [simulation disagrees]"
        mism += sim != e["pick"]
        pk = fin.get(best["p"]) if best else None
        print(f" cycle {e['cyc']}{' PRESSURE mode (min score wins)' if pressure else ''}"
              f"{'  -> ' + pk if pk else ''}{flag}")
        for c in sorted(e["cand"], key=lambda c: c["pos"]):
            rd = ready(c, e["cyc"])
            if not rd and not a.all:
                continue
            mark = "->" if c["id"] == e["pick"] else "  "
            urg = "U" if c["dl"] <= e["cyc"] else " "
            why = "" if c is best or not rd else ("  lost: " + (why_score(c, best) if pressure else why_lost(c, best, e["cyc"], e["mode"])))
            extra = (f" res {c['res']}" if c.get("res") is not None else "") + \
                    (f" score {c['press']}" if c.get("press") is not None else "")
            print(f"  {mark}{urg} unl {c['unl']} h {c['h']:2d} dl {c['dl']:2d} kind {c['kind']} early {c['early']:2d} "
                  f"pred {c['pred']} pos {c['pos']:2d} #{c['num']}{extra}  {show(c)}{why}")
    if mism:
        print(f"\nwarning: the simulated picker disagreed {mism} times (missing criterion?)")


if __name__ == "__main__":
    main()
