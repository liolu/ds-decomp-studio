# mwccarm 2.0/sp1p5 register allocator (reverse engineered 2026-11-10)

Ghidra project: `mwcc-re/proj` (PE loader forced: the dsd-ghidra extension crashes on .exe). Run from the `W:` subst
(`subst W: "D:\... logiciel\decomp\decomp ds"`: analyzeHeadless.bat breaks on the real path). Scripts: DumpAlloc.py
(functions referencing the source-file assert strings), DumpAddrs.py (MWCC_ADDRS=a,b,c). Decompiled C in out/.

Release build: the dump pragmas (dumpir, dumpphases, debug_listing...) exist but print nothing.

## Modules (assert strings)
- Coloring.c: FUN_00513ca0 driver, FUN_00513590 simplify, FUN_00513930 select, FUN_00513b00 (after success)
- InterferenceGraph.c: FUN_0050a4a0, FUN_0050acf0; build = FUN_0050b5e0
- Registers.c FUN_004fe320.. (FUN_004fe410 = available-register mask, FUN_004fe4c0 = next callee-saved register,
  FUN_004fe3d0 = number of colors K)
- xSpill.c: FUN_00592c50 = insert spill code; FUN_00592340 = spill costs
- Scheduler.c FUN_004ff1f0, SchedulerARM9.c FUN_004f5bd0, LiveRegisters.c FUN_004f7ff0

## Node (virtual register) = 0x36 bytes at DAT_0063ba40 + idx*0x36
+0x00 next (stack link) | +0x0c spill cost (int) | +0x28 s16 index | +0x2a s16 color (-1 = none) |
+0x2c u16 flags (2 = removed, 4 = ?, 0x80/0x400 = cost override, 0x200 = register PAIR (64-bit), 1 = spilled) |
+0x2e s16 degree | +0x32 adjacency tree (nodes: +4/+8 children, +0xc/+0xe the two endpoints)
Class 0 only (loop `local_9 < 1`). First non-precolored node DAT_0063a2bc[class], end DAT_0063d00c[class].

## Algorithm (Chaitin/Briggs, optimistic)
driver: repeat { build graph; stack = simplify(); if select(stack) ok -> done else insert spill code, retry (<= 10) }
simplify: pass over nodes in INDEX order; node with degree < K -> removed (neighbors' degree -1, or -2 for pairs),
  pushed (stack head = last pushed); repeat passes while something was removed. Blocked: among the rest pick the
  minimal cost/degree (flag 0x80/0x400 -> constants), push it optimistically, continue.
select: walk the stack from the head (= reverse removal order). available = allowed-mask minus neighbors' colors.
  Lowest register NUMBER first (bit 0 = r0...). Pairs: even register with r+1. If no color: FUN_004fe4c0 opens the next
  callee-saved register from the allocation list (r4, r5, ...) into the mask and the SAME node is retried; only when the
  list is exhausted is the node marked spilled (flag 1) -> spill code, rebuild.

## Consequences for matching
- A temp's register = lowest free number after its higher-on-stack neighbours took theirs. Index order = creation
  order of virtual registers in code generation (source order of expressions, temps, CSE results).
- Swapping two scratch registers between draft and target = different vreg creation order or one extra/missing
  interference edge (a value live a bit longer/shorter), not the local expression form.
- Callee-saved registers are opened lazily in list order -> r4 is the first value that could not fit in r0-r3/ip/lr.

## Tools (this folder)
- `radump.py FILE.c [--func F] [--map]` (needs `pip install frida`): runs the REAL mwccarm 2.0/sp1p5 under Frida,
  dumps every coloring attempt (vregs, colour, flags, cost, neighbours, select order). `--map` annotates the listing
  of F with the vregs behind each instruction (forces each vreg to a marker register in turn). Addresses are for
  2.0/sp1p5 only. Run from `decomp ds/mwcc-re` style folder: the C file's folder is the compiler's cwd.
- IR pass trace: a copy of mwccarm.exe with the byte at file offset 0xf40d8 set to 1 (`DAT_0064641c` dump flag,
  init in FUN_004f4cc0) writes `<file>.log` next to the source (pass names; full IR dumps also need DAT_0063d6fa).
- Ghidra scripts: DumpAlloc.py, DumpAddrs.py (MWCC_ADDRS), Xrefs.py, FindStr.py (MWCC_STR).

## First results (TnJ 2026-11-10)
- func_0203075c: allocation already identical to the target (v16 r3 = 0, v17 r2 = -1, bases r1/r0): the 2 diffs are
  the SCHEDULER's order of two strh -> next target = Scheduler.c FUN_004ff1f0 / SchedulerARM9.c FUN_004f5bd0.
- func_0200c138: in the last print block the pool address vreg interferes with precoloured r0 (r0 live during the
  address computation in the pre-schedule order), so it cannot get r0 -> r2/r1 instead of the target's r1/r0.
  Putting ded8()/the address in locals does not change it: needs the pre-schedule pcode order (next tool).

## Pcode (session 2, 2026-11-10)
- Blocks: list at DAT_0063a828 (next at +0, index +0x1c, pcode list head +0x18 = LAST instruction, chained backwards
  through +4). Pcode: flags +0x0c (0x20002 / 0x40004 memory classes, 0x80/0x200/0x400/0x800 special deps), opcode
  u16 at +0x28 (0x76 bl, 0xb2 mov imm, 0xf3 sub imm, 0xf1 strh, 0xee str, 0x80 ldr literal), +0x2b addressing kind,
  operand count +0x2c, operands of 0xe bytes from +0x2e: [0] kind (0 = register, 1 = ?, 2.. = immediates/symbols),
  [1] class, [2] u16 flags (1 = use, 2 = def), [4] s16 vreg/register number, [6]/[10] s32 values.
- `pcdump.py FILE.c FUNC` (Frida) prints the pcode at the allocator's entry (hook FUN_00513ca0): this is ALREADY the
  pre-RA scheduled order (mwcc schedules before allocation, and again after).
- Scheduler: FUN_004ff1f0 (Scheduler.c) builds the dependency DAG per instruction (register defs/uses via
  FUN_004fefe0, memory classes by the pcode flags, special resources DAT_0061668e..9e); FUN_004f5bd0 (SchedulerARM9.c)
  = latency per opcode (ldr/str with register offset kinds 4/6/8/10 +1, mul 3-4, ldm/stm by count, reg 15 operand = 3).

## func_0203075c explained
Target: allocation of the `sel`-first draft (0 in r3, -1 in r2) + `strh [#2]` before `strh [#0]` + `mov #1` after both.
Writing `prevSel` first gives the right strh order but the PRE-RA scheduler then puts `mov v19 = 1` between the two
strh, so v19 interferes with v17 (-1) and every register shifts (0 -> r2, -1 -> r3, 1 -> r2). What source puts the
`1` after both strh with prevSel first is a scheduler-priority question: next step = dump the DAG and the ready-list
choices (hook FUN_004ff1f0 callers / the list scheduler loop) and compare both orders.

## List scheduler (session 3, 2026-11-10)
FUN_004ff750 = per block: one DAG node per pcode (FUN_004fedb0, 0x1c bytes: +0 ready-list next, +8 successor edges
{next, node, u16 latency}, +0xc pcode, +0x10 latency, +0x12 kind, +0x14 earliest cycle, +0x16 deadline,
+0x18 height, +0x1a unscheduled preds), deps by FUN_004ff1f0, deadlines FUN_004ff530, then each cycle
FUN_004ff590 picks among ready nodes (preds 0, earliest <= cycle, resource ok):
  1. urgent (deadline <= cycle) beats non-urgent; 2. more successors it unblocks (FUN_004ff560: succs with 1 pred);
  3. greater height; 4. smaller kind (FUN_004febf0: 0 move, 1 no reg def, 2 def+use, 3 flag 2, 4 def only);
  5. list order = program order.
Memory deps: loads FUN_004ff0e0 vs stores, stores FUN_004ff140 vs loads+stores, edge only if FUN_00559ba0 ->
FUN_00559a20 (Alias.c: alias objects at pcode+0x1c, kind +0x30: 0 exact (same object), 1/4 FUN_00444c10 +
FUN_00559790, 2 = set membership). Call = barrier for everything (flag 0x100108 -> FUN_004fef80).
`schedtrace.py FILE.c FUNC [--pass 1] [--dag]` prints candidates + pick per cycle and the DAG with latencies.

func_0203075c: with prevSel written first, the target order needs: the `result = 0` store NOT dependent on the
prevSel store (else it ties with `sub` and wins on kind), while the final `flag = 1` store DOES depend on the sel
store (else `mov 1` jumps between the two strh). Accessor form never changes alias objects (1024 combos = 3
classes); declared TYPES do partly (340 combos, best 2). Next: FUN_00444c10 / alias object creation rules.

## Alias objects (session 4, 2026-11-10)
pcode +0x1c -> alias object: +0x14 base object, +0x18 offset, +0x1c size, +0x2c id, +0x30 kind.
FUN_00559a20: kind0/kind0 = same alias object; 0/1 = same base (FUN_00444c10 is ==); 1/1 = same base AND ranges
overlap (FUN_00559790); kind 2 = set (bitmap +0x28, membership by id); first rule: different bases both in the escaped
set and one of them the special unknown object (FUN_00558e50) -> alias. schedtrace.py prints `[alias kK obj off sz id]`.
Observed on func_0203075c: a constant-index array element = precise k0 (whole object); a struct field at offset 0 =
precise k0/k1; a struct field at a NON-zero offset (prevSel +2, G.result +16) = vague k2 set (id 1, aliases the
globals); local pointers are propagated (still precise); volatile casts / unions change nothing.
Target needs (prevSel first): `sel` store linked to the `flag` store AND `result` store NOT linked to `prevSel` ->
sel vague + prevSel precise, the opposite of what the struct gives; no form found yet (≈1700 variants, best 2).

## Alias construction (session 5, 2026-11-10)
Alias.c FUN_00559450(object, offset, size): cached per (object, range); whole object -> kind 0; sub-range -> kind 1
(parent = whole object); ends with: if (type kind != 12 (array) || type size > 0) && type size < offset + size ->
returns DAT_0063bb40 (the "everything" set, kind 2). Incomplete arrays (`extern T x[];`, size 0) are never "out of
range". Object +0xc = type (byte kind: 4 struct, 12 array; s32 size at +2). `aliaslog.py FILE.c` logs every call.
Seen: each access is asked twice, once at its offset and once at a DOUBLED offset (G 16/20 -> 32/40, Cfg prevSel
2 -> 4): with a 4-byte struct, prevSel's doubled range overflows -> vague; sel (offset 0) never can.
func_0203075c: smaller declared sizes (char/s16/s16[1]/[2], struct of 2, G[5]/[6]) -> best still 2 (128 variants).
Total ~1850 source variants on this function; mechanism understood, original form still unknown.

## func_0200c138 explained (session 6, 2026-11-10)
The last print block lives in its own scheduling block that STARTS at `bl func_0203ded8` (pcode block 10). There the
root has height 11, so at cycle 3 the pool load of data_020b8b44 (h 11, chain ldr -> mla (latency 6) -> str [sp,#8])
is urgent while the copy `v3 = v0` (h 5) is not -> pool load first -> it overlaps r0 (ded8 result) -> interferes
with r0 -> r2/r1 instead of the target's r1/r0. In block 1 (same source shape) the block is long, everything is
urgent and the copy wins on "unblocked successors" -> matches.
PROOF: removing func_0203d098 moves the block cut after func_0203d740 and the last block then comes out exactly like
the target (copy, ldr r1, mov r0 #40, mla). So the original has the cut elsewhere: block 9 has a different pcode
count at that stage (copies invisible in the final asm). Cut rule NOT "16 calls" (an extra call did not move it);
looks like a size limit (~60 pcodes, cut at the last call boundary): draft 53/67, no-d098 60/62, extra call 54/68.
Semantic variants (locals/pointers/natural division/double locals, 192) are normalized: cut unchanged, still 3.
Next: find the block-splitting code (writers of the pcode block lists: FUN_004f8240, FUN_004f85e0, FUN_004f8750;
not FUN_00514xxx = per-function setup) and the exact limit, then pick a source form with the right pcode count.

## Block cut rule (session 7, 2026-11-10)
CodeGenStmts.c FUN_005002d0 walks the optimized IR statements; for each it calls FUN_004ffc90, which starts a NEW
pcode block (FUN_004f8740 -> FUN_004f8700 -> FUN_004f85e0) when the current block already holds > 100 pcodes
(raw codegen count, before pcode-level cleanup) - or at every statement when DAT_0063d733 is set and opt level < 2.
Scheduling never crosses blocks, so where this cut falls changes urgency, then allocation.
Tools: `stmtcount.py FILE.c` (block number + pcode count at each statement), `blocktrace.py FILE.c FUNC` (backtrace
of every block creation).
func_0200c138: block 9 statement starts ... 96 97 100 101 -> the statement starting at 101 (ded8) is cut. ONE raw
pcode less before it (or the right extra ones) moves the cut; removing func_0203d098 proves the last block then
matches. Source forms are normalized before codegen (index/division/buf/locals: same counts); float division
changes counts but also the code; callee return/param types and local types (2600 variants): no exact count found.
Session 8 (0200c138 count levers): statement starts in block 9 (draft): t6 call 89, copy 92, t5 call 93, copy 96,
t4 call 97, copy 100, ded8 call 101 -> cut. Variadic `int sprintf(char *, const char *, ...)` adds +1 per call
(double passed through varargs): with both, the cut moves to the `t4 = v0` copy (102) - still 3 diffs (the copy
starts the block, ded8 returns too early). To cut on a call (deb8) needs +4, on dec8 +8; or -1 to cut after ded8.
No effect on the count: K&R/variadic d740/d098/getters/_dflt, explicit vs natural division, u8* + (s32 *) deref,
index forms, local/return/param types (they either keep the count or change the visible code).
Session 9: +1 levers found: a call result stored in a LOCAL adds a 1-pcode copy statement (nested results do not);
variadic sprintf +1 each. `{ int t = dea8(); d098(&tab[t]); }` + variadic sprintf x2 + block-1 `t3 = ded8()` local
moves the cut onto an earlier CALL -> the last block's registers become EXACTLY the target's (pool r1, 40 r0, mla
ip, copy first). File: projets/tom-and-jerry-tales/build/hunt/s38f/c138/REGS_OK_loc_var_l4_var_n3.c.
Remaining: `str r4,[sp]` + `stmib sp,{r5,ip}` instead of `stm sp,{r4,r5,ip}` (+4 B): the 3 stack-arg stores are
merged into one stm by a pass BEFORE the post-RA schedule (pass 12 already sees 0xdd stmib), and t4's store is no
longer adjacent in the pre-RA order. Next: decode the str->stm merge pass (peephole) and its adjacency rule.

## stm merge (session 10, 2026-11-10)
Backend order after coloring (FUN_00471850): FUN_00505100(1) local CSE, FUN_0050ba40 PEEPHOLE (pattern engine
FUN_0050b6d0/FUN_0050b980) -> creates the stm (opcode 0xd9) from str, FUN_004fd380, FUN_004fbf70, prologue
FUN_004fd9e0, epilogue FUN_004fe100, FUN_00503bf0, FUN_00503c10, post-RA scheduler FUN_004ff8c0, FUN_004fe660.
The phase dump hooks (FUN_005051b0) are empty stubs in this build. `phasesnap.py FILE.c FUNC` = opcode histogram
after each pass (Frida).
Merge rule observed: str to [sp,#k] are merged into one stm when only NON-memory instructions separate them in the
pre-RA-scheduled order (movs ok, a literal-pool ldr between them breaks it).
0200c138 REGS_OK variant: pre-RA picks at the ded8 return: copy (kind 0) then `str t4` (urgent, unl 1 because the 3
stack stores are chained by vague aliases) beats the pool ldr (urgent, unl 0) -> ldr lands between str t4 and
str t5 -> stm splits. The pool ldr would win only with `mov #40` placed before it (its mla successor then has 1
pred left) or with another stack-store order (fixed by codegen). Not reached from C so far.

## Tool test on other leftovers (session 11, 2026-11-10)
- radump.py --map is now STRICT: a vreg is shown on a line only if forcing it changes nothing but that register.
- func_0201666c (3): format block (pre-RA pass 5): at cycle 2 the 0xDEADC0DE ldr (h 5) beats the first reset strh
  (h 4). strh would win (kind 1 < 4) at h 5, i.e. with an ALIAS edge (latency 1) from `strh bad` to `str hdr.a`;
  today only a volatile-order edge (latency 0) to `str hdr.b` exists. Needs the bad store or hdr.a store to be a
  vague alias: smaller Save declaration makes everything vague (118); pointer locals/inline pointer helpers are
  propagated (3). Open.
- func_02035f64 (15): strict map: product (mul) = v45 -> r1, reload of bl->a = v36 -> r3 (target reverse): the
  bl->a temp is created before the product in the optimized IR; products-first source orders do not survive the IR
  optimizer (30+). Open.
- func_0203bd24 (11): entry-block DAG: load res->h (vague alias, res is a param) depends on the w store -> the
  original read w/h into locals before the stores (locals variants give the right load order, 12 diffs). Then the
  remaining gap: target loads stack param `pal` ([sp,#64]) early into r9 (pal load node has h 3 in our DAG -> late),
  and cur*0x32c stays in r0; ours puts the product in r9. Hypothesis: in the original, pal is used inside the entry
  block (longer chain). Copies `pal = pal0` are propagated (no effect). Open.
- func_01ff8188 (11): stmtcount shows the face-loop body is CUT by the >100 rule inside the 3rd vertex: block 7
  statements ... k=i2 84, p[11] 86, p[12] 88 (17 pcodes) -> p[13] starts at 105 -> new block 8 = p[13], p[14],
  f++, p+=15, loop test. That is why "the odd allocation follows whichever vertex is last" (agents' r4 finding) and
  why the loop counter ops (sub/cmp/add r8) are mixed into p[13] instead of p[14] as in the target. Target likely
  has the cut after p[13] (needs p[13] to start <= 100: 5 pcodes less before it). Index forms only add pcodes
  (512 combos, best 11); per-vertex pointer locals change the code (smaller). Open.

## s39 results (5 Opus agents with these tools, 2026-11-11): +4 matches, TnJ 97.30 % (1923/1932)
- 0203bd24: locals for res->h/res->w read before the stores + last stack param declared `u16 pal` (word ldr of a
  2-byte object = out-of-range = vague alias -> the pal load gets edges to the stack stores, height 3 -> 10, loaded
  early into r9). Trick: narrow type on a late-loaded stack param.
- 01ff8188: normals written `((u16 *) &B[k])[3..5]` instead of B[k].nx..nz: the optimizer shares &B[k] instead of B
  (about 4 raw pcodes less per vertex, same asm) -> the > 100 cut moves to p[14]. Trick: u16-index view to lower
  raw pcode counts.
- 0201666c: declare the global as its real 8-byte head object (as the bss data file does), slots via their own
  symbols, magic reads through a (Save *) view -> the `bad` store becomes vague -> alias edges to the hdr stores.
- 0200c138: matches only with compiler 2.0/sp1p2 (compilers.txt), natural C (variadic sprintf, locals); sp1p5
  needs the ded8 call to start at 98-100 raw pcodes, natural forms give >= 101. Trick: judge stuck drafts on sp1p2/sp1.
- 0203075c still 2: cast pointer + data_02088450[9] gives the exact target ORDER but pointer vregs are created
  too early (registers wrong); direct global literals are created late.

## s41 (5 Opus, 2026-11-12): 0 match, mechanisms decoded
- AliasPropagationARM.c FUN_00591bf0 (from FUN_00598660, per def->use, to fixpoint): a store whose base vreg comes
  from a literal load with alias (obj, L, 1) gets alias(obj, L + imm, size) merged with its codegen alias: same object
  different range -> whole object k0; out of range -> ALL; same range -> k1 kept. => a direct field access keeps k1
  only at offset 0 created by an offset-0 access (the "doubled offset").
- Direct global accesses are codegen'd as symbol-operand stores (0x39/0x3e); a later lowering creates the literal
  loads (0x80) with vregs after all codegen vregs; an explicit address (0x17: (s32) cast, non-propagated pointer)
  gets its vreg at its statement and is reused by the lowering for every direct access to that symbol. Inside a
  statement the value is created before the address. (0203075c: no natural C satisfies alias + vreg constraints.)
- Spill cost (FUN_00592340): cost = 2*X + defs - copies, X = use regions walking pre-RA pcode backwards; a region
  ends at any last-use pcode. A named `d = kN - t;` statement moves a last use and lowers a temp's cost -> it
  spills (02011d5c: exact target spill set, frame 96; registers still permuted, 112 diffs, s41/func_02011d5c/v314.c).
- Peephole deletes a dead first spill store only if no non-sp memory store sits between it and the reload in the
  pre-RA order (01ff9518: the `count = 0` strh blocks it; removing it gives the target prologue).
- Plain assignment: mwcc always builds the RHS before the destination address; only compound assignment and
  bitfield stores put the address first (020368fc 8 diffs left).
- 020343a4: the original keeps working x/y/z distinct from sx/sy/sz (no copy-propagation): a helper taking &x/&y/&z
  like sibling func_02033f58's func_01ff9e70 probably existed.

## Post-RA scheduling and the pressure mode (session 12, 2026-12-15): postsched.py
`postsched.py FILE.c FUNC [--profile P] [--pass pre|post] [--block N] [--order] [--dag] [--target T.s]` traces both
scheduling passes, labelled pre-RA / post-RA, with every field the picker compares (urgency, unl, height, deadline,
kind, earliest, preds, program index #, machine check, pressure score), the final instruction of every node (final
pcode list at FUN_004fe660 matched to the object), the criterion that beat each loser, a re-simulation of the
picker, and with `--target` (one instruction per line, e.g. `WB_FULL=1 workbench.py judge` -> full.t) the target's
pick order per block and the first divergent cycle with the reason.
- There is NO separate post-RA scheduler: FUN_00471850 calls FUN_004ff8c0 twice (before coloring, and after
  peephole 2/prologue/epilogue/FUN_00503c10); both run FUN_004ff750 + picker FUN_004ff590. FUN_004ff8c0 skips blocks
  with (+0x2a & 0x11b) and SETS flag 8 after scheduling, so post-RA only schedules blocks that were not scheduled
  pre-RA (prologue/epilogue). Every order inside the body is the PRE-RA pick order (verified: post-RA schedules 2
  blocks of func_ov121_020eb3e0, the loop body keeps its pre-RA order instruction for instruction).
- The ready list is in program (codegen) order (pcode list walked from the last pcode, nodes pushed at the head).
  Ties go to the pcode generated FIRST. Issue width 1 on ARM9.
- PRESSURE MODE (pre-RA only, DAT_0063a364 != 0): when live vregs of class 0 (DAT_00616680) >= limit
  (DAT_0061667c), FUN_004fea00 is true and the pick is the smallest FUN_004fea30 score, ties = first in program
  order. score = 16, -(1+k) per vreg read for the last time, +k per vreg defined without being read
  (k = max(1, live - limit)): 13 frees two, 15 frees one and defines one, 17 only defines. Urgency/height/unl are
  ignored in that mode. The mode toggles with the live count (func_ov121_020eb3e0 loop body: 16 of 43 cycles,
  cycles 8 and 11-27 except 20 and 26).
- Normal mode (also pre-RA, and post-RA): urgent > unl > height > (pre-RA only) smaller kind > program order.
Source levers: in pressure mode only the codegen order of equal-score nodes matters. Codegen order facts seen:
call-site temps and single-def locals are forwarded into the use (no effect); inline-function argument temps that
feed a LATER store (cn, cp for o->a2) are emitted first; an expression's leaves follow mwcc's operand order (eff |
((shp|y)|X) emits eff, X, shp, y: not textual, commutative rewrites are normalized); a MULTI-DEF local
(`s = a; s |= b;`) is emitted at its statement.
func_ov121_020eb3e0 (31 -> MATCH): the x add was picked at a pressure-mode tie (score 15 vs the shape lsr) because
x's leaves came before shp's. Target needs codegen order cp, cn, eff, shp, x, y: setattr takes shape and size
separately and builds `u32 s = shape << 14; s |= size << 30;` inside the body (multi-def -> emitted after the arg
temps, before the a01 expression) -> same order as the target (10 diffs, registers only); then `s32 fcnt` and
`f` declared before `fcnt` fix the j/fcnt/f allocation -> match.
File: All-nds-decomp-games/games/H/heroes-of-mana/build/hunt/r60/c29/t/ps/func_ov121_020eb3e0.c.
