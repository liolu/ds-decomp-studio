# TECHNIQUES - every matching technique we use, and where it lives

Each technique has an **id** (bold). Use exactly that id in the per-function journal:
`python ../../studio/gametools/techlog.py add NAME ID ok|better|fail|skip --diffs N --note "..."`.
`techlog.py stats` counts ok/fail per id over all functions of a game; `techlog.py history NAME` lists, for a function,
what was already tried and which ids worked elsewhere but were never tried on it.

Three levels:
1. **Functional tools** - proven (at least one real match); scripts in `studio/gametools/`.
2. **Prototypes** - scripts in `studio/gametools/prototypes/`, not proven yet. `protorun.py NAME` runs every one that
   defines `proto_run` and logs its result. A prototype with an `ok` is promoted: `protorun.py promote TOOL`.
3. **Manual** - C-level tricks with no script yet. Rule: when you apply one more than once, write it as a prototype
   (a mutation in `prototypes/cmutate.py` or a new file) so it becomes automatic.

## Workflow per function (agents and hand sessions)
1. `techlog.py history NAME` - read everything done before (journal, ledger, best C, missdb, untried winners).
2. `protorun.py NAME`, on a stuck function only: max one run per hour on the PC (refused otherwise, exit code 2) -
   every prototype + auto tool on the best C; results go to the journal by themselves.
3. Work by hand from `build/hunt/proto/NAME/*.c` (if one is better) or the best C.
4. After EVERY technique tried, success or failure: `techlog.py add NAME ID RESULT --diffs N --note "what exactly"`.
5. A new idea that is a script -> `prototypes/` (with `proto_run` when it can run alone), never only in scratch.

## Functional tools (studio/gametools)
- **profile-sweep** `hunt.py try` (all profiles), `vsweep.py` (250 compiler versions/flags), `optsweep.py`; header profile is often wrong: try 1.2/sp3, 1.2/sp2p3, 2.0/sp1p5 -O1/-O2/-O4,s, `-profile`
- **hunt-battery** `hunt.py try/sweep`: decl-swap, stmt-swap, if-invert, param-volatile, byteptr, call-temp, unfold, ptr-u8, extern-u8, shift-div, cmp-hoist, pad-param, loop forms, vcall-this2, **ucmp** (`bcc` where we get `blt` = `(u32)i < K`; Sims 2 0207bb64/0205df2c), **sub-s64** (`subs rX; cmp rX,..` where we get `sub` = `(s32)((s64)a - b)`, the dead sbc is dropped; Sims 2 020778ac/020659cc), **byte-struct-copy** by hand (paired ldrb/ldrb/strb/strb = `*(struct{u8 a,b,c,d}*)dst = *(..*)src`, Sims 2 0205ddfc) (orchestrator only: writes the ledger)
- **typed-struct** `structxfer.py list|sweep [--min 0.6]`: techtag `try:typed-struct` targets get the C file of a matched member of their shape/skeleton family (any game, written with typed structs), calls/pool symbols renamed by position, 2nd variant with differing immediates remapped (offsets, pad sizes); proto_run too
- **siblings** `hunt.py sibs NAME`, `sibmatch.py`, `clone_match.py`: transplant a match to same-shape functions
- **clone-modules** `clone_match.py --modules all|ovNNN,... --emit-dir DIR`: clone_match only ever searched the main
  module; overlays and the ITCM had never been cloned (HoM 2026-12-08: func_ov004_020bb518 had a 1.00 matched twin in
  ov004 and went through 5 AI rounds). Each module is searched with every other module of the game as sources; the
  matches are written to DIR (compiler header first) for `workbench.py submit-many`
- **donor** `donor_match.py`: reuse C from external decomps (donors.py index)
- **missdb-replay** `missdb.py replay`: every recorded miss replayed by fingerprint on all games
- **tech-tags** `techtag.py build|show|find|todo|stats` (Studio tab "Tags", job techtag): every function of every game tagged with its families (same shape / same skeleton across games), asm needs (feat:), techniques seen in matched C (tech:) and techniques to try (try:) from its matched relatives; `techtag.py todo GAME` = best hint first
- **variant-batch** `judgemany.py NAME files...` (was TnJ jm.py): judge many hand variants in one process, ~1 s each
- **pool-check** `relcheck.py NAME FILE.c [P]`: literal-pool order/addends vs target (judge masks them) - run on every match
- **side-by-side** `sbs.py NAME FILE.c [A B]`: full target | candidate listing
- **struct-diff** `mdiff.py NAME FILE.c P`: structural diff
- **asm-differ** `asmdiff.py`: live asm-differ view
- **romarc** `romarc.py list|extract|users` (index archives `rom.bin`, Amaze engine: Lego SW II, Sims 2): entries, unpacking (raw / SDK Huffman / delta; kind 6 = the game's ITCM coder, needs `unicorn`), and file number -> functions that load it (loaders found by themselves from the full dsd disassembly in build/xref_asm)
- **xref** `xref.py SYM [--table|--siblings]` / `xref.py --files [filter]` (ROM file paths written in the code -> functions that load them): who uses a data symbol (offsets), callers of a function, pointer slots of a table/vtable, functions sharing the most data (same module); [x] = matched. Find sibling matches to copy tricks from, and group/name functions
- **stmt-perm** `stmtperm.py` (tag statements `/*P*/`), **rand-perm** `permrand.py`, **near-perm** `nearperm.py ROUND` (decl orders, no LLM), **permuter** `permute.py` (decomp-permuter; scores unreliable on TnJ)
- **asm-only** `auto_match.ASM_ONLY` + whole `asm` function (allowed only for swp/swi/mrs/mcr/clz..., or, in TnJ, for SDK/MSL functions a public decomp proves were `asm`: cite it in `// ASM:`); write `bl` even to Thumb callees
- **profile-pad** `profpad.py` (HoM `-profile` padding), **ld-align** `ld_align.py` (Thumb BIOS stubs at addr%4==2), **lcf-const** `config/<v>/arm9/lcf_symbols.txt` (SDK_IRQ_STACKSIZE...)
- **scene-fix** `scenefix.py` (HoM per-overlay scene state machines), **vcall** `vcall.py`, **ptr-scale** `ptrscale.py`, **hw-volatile** `hwvol.py`, **bitflag** `bitflag.py`/`bittail.py`, **fnptr** `fnptr.py`, **struct-copy** `structcopy.py`, **sw-default** `swdefault.py`, **call-arg** `callarg.py`, **near-fix** `nearfix.py`

## Prototypes (studio/gametools/prototypes) - see prototypes/README.md

- **region-transplant** (a finished region gives the others; HoM EU -> USA and JP, 41-44 % -> 100 % code, ROM identical): `prototypes/regionalign.py`/`regionpair.py` (address map from the bytes), `regionport.py` (sources, headers and config rewritten with the region's addresses), `constport.py` (functions that differ only by constants or addresses), then only the real differences by hand or agents. SDK of another version: `donor_match.py` finds nearly all of it in the other games (HoM JP: 141 + 81 of 82).
- After a transplant "judged identical" is not enough, the judge masks references: `refname.py` (names against relocs.txt), `relocfill.py`, `renamedata.py`, `excgen.py`, then `regioncheck.py VER strict|order|bss|shift` (HoM JP: 85 wrong functions the judge had accepted, 10 files in reverse order, 9 wrong array sizes).
- Older mwcc (1.2) emits a file's functions in source order, 2.0 can be the reverse: a shared source file may need its definitions reordered per region.

- **array-global** `prototypes/arrayglobal.py NAME FILE.c` (proto_run): `extern T data_X;` -> `extern s32 data_X[];`,
  word fields `M2C_FIELD(&data_X, s32 *, K)` -> `data_X[K/4]`, other uses read the array through T. mwccarm
  materialises an array symbol differently (register allocation, literal-pool order). HoM 2026-12-04: 51 near misses
  (<= 40 diffs) -> 3 MATCH (func_ov111_020e9a64 10, func_ov121_020f3c60 13, func_ov117_020e754c 28 diffs; relcheck
  SAME) + 1 closer, from an Opus find on func_ov120_020ee458 (26 -> 8)
- **early-assign** `prototypes/earlyassign.py NAME FILE.c` (proto_run): moves each side-effect-free `local = field
  or global;` to every earlier statement of its block (registers are coloured in the order values go live; the
  declaration order alone never found these). HoM r55 2026-12-06: Opus matched ChgShisetuKido and
  func_ov123_020caaac this way; the tool re-finds func_ov123_020caaac (7 -> 0) alone. Sweep over the 74 near
  misses (<= 20 diffs) with a movable assignment: that 1 match + 3 closer (1-2 diffs), so it is a cheap protorun
  step, not a big lever
- **mwcc_ra paths** (2026-12-06): radump/schedtrace/blocktrace/optrace/pcdump/phasesnap/stmtcount/aliaslog looked for
  mwccarm under prototypes/tools since the studio moved and included TnJ's headers: now `decomp ds/tools/mwccarm`
  (env MWCCARM) and the include dir of the current game (DSD_PROJECT or cwd). Needs `pip install frida`
- **unsigned-iv-signed-cmp** `prototypes/ivtype.py NAME FILE.c` (proto_run): a for-loop counter declared `u32` with the
  test kept signed `(s32)row < 40`: counter and its strength-reduced partner swap registers, `blt` stays. HoM r55
  list15 SetObjBitMap 9 -> 0 after declperm stalled; the tool finds it again from the s32 version (10 -> 0)
- **profile-check** `besttry.py profcheck DIR` (and `seed`): `-profile` exactly when the target's prologue calls
  __PROFILE_ENTRY. HoM r55: 33 r55 dir headers were wrong; func_ov112_020e2370 matched once its -profile was dropped
- **deprofile** `prototypes/deprofile.py NAME FILE | --dir DIR...` (proto_run): m2c turns the -profile prologue into
  `temp_r0 = __PROFILE_ENTRY(&X);` + `__PROFILE_EXIT();`; removed (temp_r0 = first param), -profile set, kept when
  better (HoM r55: 8/31 closer)
- **m2c-stride** `prototypes/m2cstride.py NAME FILE | --dir DIR...` (proto_run): m2c writes byte offsets as `&data_X + E` on
  `extern M2C_UNK data_X` (s32): C scales E by 4 (`[rY, r4, lsl #2]` vs the target's `[rY, r4]`). Rewritten
  `(s8 *)&data_X + E`, kept when better (HoM r55: 7/31 raw drafts closer; found by hand in lists 17 and 28)
- **orphan-case** `prototypes/errfix.py` rule `other`: m2c's "irregular" switches leave `case K:` labels outside the
  switch block (or emit an empty `switch (x);`): "illegal use of keyword". Each orphan becomes a goto label `swN_K:;`
  and the switch gets `case K: goto swN_K;` (HoM r56 2026-12-07: 7/7 such drafts compile, before 0). Same day:
  `not an lvalue` `(s16) x = E;` -> `x = (s16) (E);`, read-modify-write lines get every `*(` cast at once, and the
  call-argument cast no longer casts the type name of `(u16) x` (5 + 2 more drafts compile)
- **countdown-cast-ne** `prototypes/countcast.py NAME FILE | --dir DIR...` (proto_run): the type of a countdown test
  picks the loop's branch: `while (--k != 0)` gave `bhi` (u32 k) / `bgt` (s32 k), the target's `bne` came from
  `while ((s32)--k != 0);` (HoM r56 list1 func_ov123_020ab624 MATCH). Tries every cast/form, m2c's
  `k -= 1; } while (k != 0);` too, kept when better
- **volatile-arg-order** `prototypes/volarg.py NAME FILE | --dir DIR...` (proto_run): under 1.2 the scheduler hoists
  one argument load (often from the pointer a call just returned in r0) above the others; reading the call's
  field arguments as `((volatile T *)p)->f` / `M2C_FIELD(b, volatile T *, o)` keeps source order (HoM r56 list3
  func_ov123_020a2118 MATCH). Tries all of a call's arguments, then each alone; kept when better
- **param-local-noprop** `prototypes/paramlocal.py NAME FILE [--limit N]` (proto_run): a parameter tested right
  after a store lands in the wrong register: `hp = (T *)(E); fl = flag; *hp |= v; if (fl != 0)` AND
  `-flag no-opt_propagation` (without the flag the copy is propagated away). Tries each read-only parameter at the
  6 statements before its first use, with the store split when there is one, on both profiles (HoM r56 list4
  SetUpUnitSymbol / SetUpUnitSymbolInShip MATCH; the tool finds the first again)
- **merge-offset-late** (by hand, HoM r56 GetCarisumaMap): a pointer chosen by if/else then indexed: set only the
  bases and the offset in the branches, build `(q + off)[x]` in the expression after the merge (2.0 then gives the
  sum its base's register)
- **sibmatch** (by hand, HoM r56 mtx_RotateY): a matched sibling in src/auto (mtx_RotateX) gives shape AND profile
- **store-both-branches** (by hand, HoM r56 SetBright3DScreen): `if (c) p->f = A; else p->f = B;` instead of one store
  after the if: still one strb, other register allocation of the tail
- **cpp-ctor-temp-args / cpp-inline-member-this / hidden-args** (by hand, HoM r56 list5, ov004 C++): stack words stored
  before a call are `Fx(...)` constructor temporaries of a by-value class argument; `ldm rB, {r0, r1}` with rB in its
  own list = two field loads through an inline member's `this`; a value tested in r1 instead of r0 = the next callee
  takes a hidden argument in r0 (check its matched source)
- **inline-to-outer-decls** (by hand, HoM r56 list7 func_ov004_020bb764/020bc064): a value in ip/lr where the target
  has a callee-saved register that a later variable also uses: drop the inline helper, declare its locals in the
  outer function (first), then declperm. declperm also works on the C++ virtual-call .cpp files (d165c: a local
  declared LAST, MATCH where r55 logged decl orders as failed)
- **index-reexpr / late pointer local** (by hand, HoM r56 list8 func_ov112_020e966c): base / index product / pointer
  registers rotated: repeat the full `g->arr[i].f` path in the early tests, take `e = &g->arr[i]` only after them
- **hidden-args** again (HoM r56 list8 func_ov123_020d1e18): a `bl` with no `mov r0` before it while r0 still holds an
  incoming argument = that callee takes it (`u32 f(O *)`, call `f(o)`): the selector moved to r1, MATCH
- **block-scope declperm** (by hand, HoM r56 list9 func_ov004_020beb74): an r0/r3 swap in a loop that outer-scope
  orders cannot reach: move the loop counter into the inner block with the other block locals, mark that region
  `/* DECL-BEGIN */ ... /* DECL-END */`, declperm it (50 orders: MATCH)
- **offset-locals** (by hand, HoM r56 list9 SetDamageAfterEffectWithAttackID): two shared offsets swapping ip/lr: name
  each right after the early returns (`uo = unit * 0x110; ao = idx * 0x14;`) and index through byte pointers
- **cpp-eh-trycatch** (HoM r56 list9 func_0202f538): an fp frame with `str sp, [fp, #N]` followed by an unreferenced
  fragment calling `__end__catch` = `try { } catch (...) { }` on `2.0/sp1p5 -Cpp_exceptions on`; needs
  `workbench.py merge NAME 1` (the fragment) and the .exceptix entry: submit is refused until the exception table
  data is handled (same blocker as func_0202f3f8)
- **sibmatch** `prototypes/sibling.py NAME... [--top N]` (`sibling.py build` first, ~10 min): matched functions that
  look like NAME (mnemonic similarity, size 0.6x-1.6x, name bonus) with their source and profile. The known r56
  siblings rank first (02088aa8 <- 02088a1c, 020e685c <- 020e6590, mtx_RotateZ <- mtx_RotateY); about 10 r56
  matches came from a sibling's shape AND profile (a 2.0-labelled near miss matched on its sibling's 1.2/sp3)
- **narrow-param** `prototypes/paramtype.py NAME FILE [-p P]` (proto_run): every other integer type on each integer
  parameter (HoM r56 list16 PutStringByObj: `cmp r2,#0` vs the target's `movs r2,r2`, a2 `u16` = MATCH; the tool
  finds it again). **typed-struct before declperm** (same list, SearchXYforObjSub): typed struct fields instead of
  `*(T *)(o + N)` changed a spill decision, then declperm found the order: 14 -> MATCH
- **caller-signature** (HoM r56 list15 func_ov111_020e9c50 21 -> 3): parameter types read from the callers (doubles),
  and `volatile` stored arrays when each stack argument is loaded right before its store
- **memcpy-small** (by hand, HoM r56 lists 11 and 14, 3 MATCH): a 2-8 byte struct or byte-by-byte copy into a stack
  local = `__memcpy(&local, src, N)` (mwcc built-in, `unsigned long` length: do not redeclare it). Fixes the strb
  order and frees a register (func_ov123_02090008 11 -> 0, func_ov123_020a1a28 11 -> 0, func_ov123_02088aa8)
- **name-hidden-temp** (by hand, HoM r56 list14, 2 MATCH): the misplaced register is a compiler temporary (strength-
  reduced offset, hoisted loop-invariant base): declperm cannot reach it until it is a named local: `off += 2` in the
  for header + `(T *)((u8 *)s + off)`, or `c = (s8 *)&g + (x << 6)` before the loop; then declperm
- **loop-var-reuse / var-split** `prototypes/loopvars.py NAME FILE [--limit 300] [-j 6]` (proto_run) (HoM r56 lists 12-19, ~6 MATCH by hand; the tool finds func_ov117_020e30d8 again, 43 -> 0): which existing local each loop uses as
  counter / offset / pointer, fresh or shared, and the order of their zero-inits, changes the colouring where
  declaration order does not; enumerate the combinations (~100) and judge each
- **div-helper-operator** `prototypes/divcall.py NAME FILE | --dir DIR...` (proto_run) (HoM r56 list22 MoveChangeLookPos
  33 -> MATCH): `func_0202d478(a, b)` / `_s32_div_f` is the compiler's signed `/` helper (`func_0202d684` / `_u32_div_f`
  unsigned). As `/` the compiler knows the call writes no memory, so loads are reused across it; then DROP the pointer
  locals that only existed to hold those loads. The tool does the rewrite alone: 0/15 HoM files closer (2026-12-08), the
  match also needed the locals removed by hand
- **hidden-arg check** `prototypes/arity.py NAME FILE | --dir DIR...` (report only) (HoM r56 list21 func_ov112_020e4b44:
  MIi_CpuCopy16 declared with 2 arguments, the real call passes 3; 25 register-rename diffs -> MATCH): flags each call
  with fewer arguments than the matched sources declare for that callee (build/hunt/arity.json) or than the target
  leaves set in r0-r3 before the `bl` (a register whose last write is not read again = argument). 2026-12-08 sweep of
  the r56/r57 near misses: ~150 flags, noisy (`f()` K&R declarations, constructors), the 'both clues' ones are best
- **for-to-dowhile** `prototypes/fordo.py NAME FILE | --dir DIR...` (proto_run) (HoM r57 list1: OnStartcul2ninja,
  OnStartcul4onlyWater MATCH; the tool alone takes the 4onlyWater seed from a size miss to MATCH): under
  `-flag no-opt_propagation` a counted `for` keeps its entry test (+2 instructions per loop); loops with a literal
  init that passes its literal bound become `{ i = 0; do { ... i++; } while (i < K); }`, each alone and all together;
  sweep of 29 other HoM near misses (2026-12-08): 0 better, so use it on no-opt_propagation size misses only.
  Loops whose first test may fail get the guarded form `{ i = 0; if (i < n) { do ... while (i < n); } }` (r57 list8
  func_ov123_02093c84 33 -> 22 by hand); sweep of 68 files: 0 better
- **profile-sweep-one** `prototypes/profsweep.py NAME FILE [-j 6]` (~3-60 s): one .c/.cpp on ~20 profiles (attemptsweep
  list + the file's own flags, -profile fitted to the target), rewrites the header when one wins; also tries the profiles in SIBLINGS.txt next to FILE. Sweep of ~170 HoM near
  misses: 0 match, 6 closer. Found OnStartcul2
  (r57 list1, 14 diffs -> MATCH on `-flag no-opt_propagation`, no code change); fj does not judge .cpp files
- **store-both-branches tool** `prototypes/sinkarms.py NAME FILE | --dir DIR...` (proto_run) (HoM r58 list2
  func_ov121_020ec130: `cmp` scheduled before the loop's `add dst`; `dst += 0x20;` copied to the end of both arms of the
  last if/else = MATCH; the tool alone does it from the 3-diff file): 1-2 simple statements after an if/else moved
  into both arms, each candidate judged
- **cpp-eh-submit** submit-many tries `-Cpp_exceptions on` files alone after the rest (they break every group they are
  in: their .exceptix/.exception entries are already in the data files)
- **block-cut-split** `prototypes/callsplit.py NAME FILE | --dir DIR...` (proto_run) (HoM r58 list3
  func_ov112_020ea638 3 -> MATCH; the tool alone does it): `f(a, g(), n)` -> `q = g(); f(a, q, n);` moves where mwcc
  cuts a long straight block into scheduling blocks; the local is typed from g's prototype
- **const-local-noprop** `prototypes/constlocal.py NAME FILE [--n 60]` (HoM r58 list1 func_ov004_020cbc84 MATCH; the
  tool alone does it from the literal form): a constant the target materialises early gets one local for all its uses,
  assigned at each top-level boundary before the first use, judged with `-flag no-opt_propagation`; a "best" file
  that reads an uninitialised local points at that spot
- **pressure counter** `prototypes/mwcc_ra/pr.py FILE.c FUNC` (Frida): per scheduler pass, live/limit at each pick;
  more than 14 = register-pressure scheduling
- **besttry-unsent** `prototypes/besttry.py unsent OUT` (HoM 2026-12-08: func_ov123_02094ad0 judged MATCH in r49 with
  `1.2/sp3 -flag no-opt_propagation`, never submitted): seed every non-asm attempt that judged MATCH for a function that
  is still unmatched; run it before each submit batch
- **hidden-return** (HoM r56 list12 func_ov123_0207c64c): `void` -> `s32` with `return 0;` when the trailing zero
  constant sits in the wrong register
- **m2c-multhi** `prototypes/multhi.py NAME FILE | --dir DIR...` (proto_run): m2c's MULTU_HI / MULT_HI are defined
  nowhere (mwcc compiles an unknown call). Rewritten as `x / K` (unsigned and signed magic division, K checked
  numerically), `(s32) (((s64) a * b) >> N)` (fixed-point product) or the 64-bit product. Judged: 18 of 109 HoM
  drafts closer (32083 -> 81), 8 worse, so never unconditional
- **split-symbol** `prototypes/splitsym.py [VERSION]`: a symbol made only of epilogue instructions, unreferenced, right
  after another function, is that function's tail cut off by dsd: the C emits it too, so the function can never
  match. Prints `size += tail, delete tail`; fix symbols.txt, configure, verify. HoM 2026-12-06: 4 cases (0202e4b4,
  ov112_020e2b3c, ov123_02070c78 MATCH at once, ov123_02076a00); OS_WaitIrq + func_0200c560 already matched as two
- **besttry-index** `prototypes/besttry.py build | NAME... | seed DIR NAMES`: index name -> 5 best earlier attempts over
  every build/hunt/**/results.json (HoM: 469 files, 3823 functions, 3 min to build, 0.3 s per lookup); `seed` puts
  the best one in an agent dir in place of a raw m2c draft. Agents could not scan build/hunt in 2 min and rewrote
  from m2c (func_ov120_020ee458 had a 26-diff file in r3535). Since 2026-12-06 it also merges missdb.sqlite (one
  indexed query per name, `missdb#ID` entries; `seed --better` replaces a dir file when a missdb entry ranks first,
  old file -> .prev): HoM r55 getPolForKage had a 6-diff missdb attempt while the agent ended at 26
- **thumb-arm7tdmi** (auto_match.THUMB_EXTRA, used by workbench judge/info and fj): Thumb functions are also tried on
  `1.2/sp3 -proc arm7tdmi` (+ no-opt_strength_reduction) and `1.2/sp2p3 -proc arm7tdmi -flag
  no-opt_strength_reduction`: the `pop {r4-r7}; pop {r3}; bx r3` return of 1.2. HoM func_ov123_020ab624 (AES key
  unwrap) 1012 -> 1 diff found by fj alone

- **sonnet-suite** `prototypes/sonnet/` (2026-11-28, see its README): **line-diff** `linediff.py` (diff per C line + register story), **distill-rules** `distill.py` (miss->match pairs -> token rules + Sonnet-written rules/, replayed with yield stats), **evolve** `evolve.py` (population + crossover + Sonnet children from linediff briefs), **equiv** `equiv.py` (unicorn: same program or not), **struct-scan** `structs.py` (field layouts per module), **fam-round** `famround.py` (one Sonnet per family + shared rule), `dataset.py` (asm->C pairs for a Qwen LoRA), `router.py` (worker per function by yield/cost)
- **profdecl** `prototypes/profdecl.py DIR`: every near miss of DIR x 3 base profiles x all local-declaration orders (<= 120), batched compiles, any module; matches -> DIR/match (submit-many). HoM 2026-11-29: 313 near misses -> 5 matches (the same 5 Opus found by hand: wrong header profile + decl order), 37 closer
- **flagsweep-overlays** `prototypes/flagsweep.py --src DIR --all-modules --pairs`: every mwcc option and `-flag no-opt_*` pragma on the near misses of ALL modules (overlays, ITCM), base = the file header's profile; then `workbench.py submit-many build/hunt/flagsweep/match` (HoM 2026-11-28: 313 overlay near misses -> 9 matches, no-opt_dead_assignments, no-opt_propagation, no-opt_lifetimes, no-opt_arithtransformation, -O2,p, -proc v5t). Never run on the overlays of the other games yet
- **inline-depth** (manual, profile) self-recursive functions whose body repeats the call N times = `1.2/sp2p3 -inline auto,depth=N` (Sims 2 func_01ff96c8 depth 5, func_01ffac40 depth 4, 2026-11-27): to add to flagsweep/auto_match profile lists
- **forgotten-match** `forgotten.py`: rejudges every techlog `0 diffs` file of unmatched functions under default/-thumb/-nointerworking/sp3/2.0 + relcheck, writes OUT/results.json for submit-many (Sims 2 2026-11-27: 18 matches incl. 2 Thumb from r38 never submitted)
- **proto:profprior** / **profile-prior** `profprior.py` - the game's own profiles (census of compilers.txt) and, per address, the profiles of the nearest matched files (one original TU = one set of flags): top-3 holds the right profile for ~93 % of the matched files over 60 games (`eval --all`). auto_match.profiles_for uses it since 2026-11-16 (AUTO_NO_PRIOR=1 turns it off), and its cache now records the profiles tried (`"p"`), so a new profile is tried on old failures only
- **proto:nearsweep** / **near-profile-sweep** `nearsweep.py` - build/auto/near (and build/auto/size) drafts judged with every profile that matched in ANY game, one compiler call per profile; `--commit` integrates. Harvest Moon: 4 matches + 86 closer in 2.5 min
- **proto:profextra** `profextra.py` - the extra-profile list as one auto pass (agents cannot run `hunt.py try`)
- **proto:declperm** / **decl-order** `declperm.py` - random local-declaration orders (callee-saved register order)
- **proto:declclimb** / **decl-climb** `declclimb.py` - hill climb on declaration order (move one line per step), continues where random declperm stalls (TnJ func_01ff99e8 39 -> 21)
- **proto:declsubset** / **decl-subset** `declsubset.py` - every order of a few named locals (<= 7), others fixed: wrong spill slots / swapped regs (TnJ func_01ff99e8 21 -> 6)
- **proto:donorpp** / **donor-preprocess** `donorpp.py` - preprocess a real SDK/MSL donor with its headers, keep one function, rename to the game's symbols; also try every 2.0 compiler build (TnJ MSL/OS printf = 2.0/sp1p2). 7 big TnJ functions matched (s31)
- **proto:cmutate** `cmutate.py` - **int-vs-long**, **neg-mul**, **chain-order**, **nested-assign**
- **proto:asmconv** / **asm-function** `asmconv.py` - whole-function asm for asm-only instructions
- **shape-score** `mscore.py` - variant ranking with registers masked (big functions)
- **region-diff** `regions.py` - mismatches per region of the target
- **sched-scan** `schedscan.py` - exact instruction window across thousands of variants (scheduling puzzles)
- **proto:regcause** / **reg-cause** `regcause.py` - diagnosis: delete/duplicate each statement, count wrong target instructions fixed/broken (registers kept) = which statement drives the allocator there (TnJ 0200c138: the earlier calls, not the block)
- **proto:regfocus** / **reg-focus** `regfocus.py` - targeted mutations of the lines regcause names, greedy rounds (TnJ 0203bd24/01ff8188/0200c138: no gain, 2026-11-10)
- **block-map** `blockmap.py scan|reclass|show|list|export|run` - one game, every function: how it was matched (git
  commit kind + compilers.txt profile) or WHICH PARAMETER blocks it (diff classified: reg, sched, imm, cond, ldst, swap,
  frame, calls, loop, short/long, err:<compiler error family>). `export CLASSES DIR` feeds any tool (nearsweep --src),
  `run CLASS` runs the class tool. Spyro 2026-11-16: 750 of 1900 unmatched never compiled, 26 already matched
- **err-fix** `errfix.py` - greedy compile repair driven by the first mwcc error (line + family): undeclared stack slots,
  pointer casts (`*(T *)`, `**(T **)`), implicit conversions, old-style prototypes, calls through integers, void
  arithmetic, redefinitions, `.L_` labels -> `lbl_`. Spyro: 752 -> 666 compile, 16 matches directly
- **sinit-init** `auto_match.integrate` + `workbench submit-many` - a `__sinit_` that matches as plain C is written in
  `.init` with its `.ctor` pointer (pragma placed above the function: line 1 stays the compiler marker; dsd's
  `.p__sinit_X` renamed `__sinit_X_ctor`). Spyro: 25 matches that submit-many used to refuse ("not in .text")
- **label-global** `auto_match.globalize_called_labels` - a call to a second entry point inside a library routine
  (`.L_ADDR`, dsd cannot split it) is written `lbl_ADDR`; the label becomes global in symbols.txt on integrate
- **asm-sig** `asmsig.py` (auto_match.profiles_for hook, AUTO_NO_ASMSIG=1 off) - compiler fingerprints read in the
  target: `add rX, rY, #off` + `ldr/str [rX]` = 1.2/b56 only (481 unmatched Spyro functions, 0 matched non-b56 ones)
- **return-arg** `retarg.py` - void draft whose target keeps r0 to the end: `return arg0;` (constructor returning
  `this`). Spyro class `reg` (2 diffs: constant put in r2, not r0): permrand 0/36, this matched at once
- **ldst-fix** `ldstfix.py` - width/sign-only diffs (`ldr` vs `ldrsb`): swap the draft's pointer type for the one the
  target instruction needs, occurrence by occurrence, climbing
- **proto:pragsweep** / **pragma-profile** `pragsweep.py` - every pragma name read out of mwccarm.exe (77 for 2.0/sp1p5) on/off x -O levels, keeps those that change the code, then pairs. A source `#pragma` of the original = a `-pragma` profile in compilers.txt (TnJ: `opt_propagation off` solved 6 functions, `opt_dead_assignments off`+`opt_propagation off` kept an empty loop, CTRDGi -O2+propagation off)

## Manual techniques (no script yet - turn into a prototype when reused)
HoM r58 lists 13-15 (2026-12-08)
- **const-local-early** `prototypes/slide.py NAME FILE | --dir DIR...`: where a const local is assigned relative to
  the nearest call decides where its `mov rX,#K` lands. slide moves each `local = const|local;` to every top-level
  boundary it can legally reach, judged on the header profile, then on every profile (func_ov119_020f1680: the
  match needed `-flag no-opt_dead_assignments`, not the header's no-opt_propagation; 4 -> 0 in 9 s).
  r59: also off -flag no-opt_propagation (func_ov123_0206b2e0 on 1.2/sp2p3, `i = 0;` moved: 54 -> 9;
  func_ov112_020e7d20 42 -> 31); `--budget` (80 s) caps a run on big functions
- **or-tree-order** `prototypes/ortree.py NAME FILE [--line N]`: mwcc evaluates a `|`/`+`/`^` chain in written order,
  which picks the registers and the orr order. ortree judges every operand order x bracketing of each 3-5 operand
  chain (inner bracketed sub-chains kept whole or opened), nearest first. Pair with a local assigned just before
  the store (`lo = e->h.lo;` before `ob->w0 = ...`: OAM family func_ov113/114/115/116/117/121, 52 -> 20, r59)
- **memcpy-small (finder)** `prototypes/memcpyhint.py NAME... | --all`: finds in the target the byte copies mwcc
  emits for `__memcpy(d, s, N)`: unrolled ldrb/strb at consecutive source offsets, and `[rX],#1` pair loops with
  their count + tail byte (`6*2+1 = 13`). r59 list6: func_ov123_0208e11c (82 -> 0, 13 + 8 + 4 bytes) and
  func_ov123_0208cbd8 (88 -> 0, `__memcpy(&b->buf[b->len], &sw, 2)`), both 1.2/sp3
- **assert-comma** a dead-looking `movs r0,#0` right after a `bl` = `(void)(STATE == N || (f(), 0));` falling through,
  kept only by `-flag no-opt_propagation -flag no-opt_dead_assignments -flag no-opt_optimizecontrolflow` TOGETHER
  (one or two of them drop it; if/else, ternary, do-while(0), inline returning 0 do not give it). r59 list15: WH_StartScan,
  WH_StateInStartScan, WH_ChildConnect, WH_ParentConnect (NitroWiFi WH sample, ov003) MATCH; profsweep adds the set
  when the target has the pattern. -O1 also keeps it but breaks the rest (no strhhi, no cmpne chains)
- **thumb-arm7tdmi** an ov123 Thumb miss whose epilogue is `pop {r3}; bx r3`: `1.2/sp3 -proc arm7tdmi -thumb` first
  (func_ov123_020a7de4 264 -> 0 after a clean rewrite with one shared `fail:` label)
- **oam-getters** (struct-offset alias) when an OAM routine's counter and OAM table globals are offsets inside one
  struct (pool words base+0xab0), declare that struct and use pointer locals `tbl = g.oam; cn = &g.c;`: stores may
  alias, so the counter is reloaded every pass like the target (separate externs keep it in a register).
  func_ov117_020e5510 125 -> 70 (-> 54 with `Attr *at = &tbl[k].a` bitfields read through the pointer, low bit first),
  r59 list16; same loop in ov119_020ebc54, ov112_020e3e44, ov122_0205507c
- **param-copy-local** a stack parameter copied to a local (`py = p5`): try `u32` before `volatile`: it keeps its own
  slot without moving the reads (CheckOneYOKOlineNinja 14 -> 8, r59 list14)
- **draft-rewrite** a function whose best attempt is still a raw m2c/errfix draft (size miss or no compile): do not
  patch it, rewrite from the target asm with typed bitfield structs, one access path per global, the stack parameter
  structs and hidden call arguments. r59: AppearOneUnit (444 instr.) and PutUnitStatusInShip MATCH on the first judge,
  func_ov119_020ed9d8 (+ `p = &p[n / 4]` instead of `p += n >> 2`), ov123 Thumb a7de4/a97d8/ad584/a8cf8/ab818.
  List them: besttry rank 2/3 (build/hunt/r59/mkdraft.py)
- **bitfield-position** a counter read as `<< 8 >> 24` where the target does `<< 24 >> 24` = the field is the low byte:
  fix the struct layout first (func_ov120_020ec2c8, ov116/117 `Cn{v:8; r:24}`)
- **radump-order** (r58 list16, func_0200273c 40 -> 0): the first-declared local gets the highest vreg index and the
  lowest callee-saved register; compiler temps (an induction `j*2`, a CSE'd load) get indices below every local.
  When the target colours a local after such temps, name them as locals, then `declperm --subset` over them
- **int-cast-rmw** a load the target keeps after a store to another global: write the store as a word RMW through
  a cast (`*(u32 *)((u8 *)g + off) |= bit`) (func_ov121_020f3294 25 -> 23)
- **eh-data-string** ehsplit now takes a table pointing into the object's .data (throw spec string): func_0202f470
  (operator new[] `throw(std::bad_alloc)`) delinked with its "!std::bad_alloc!" string, local `@9` + relocs.txt
HoM r58 lists 10-12 + EH (2026-12-08)
- **hidden-sibling-consts** `prototypes/sibling.py NAME --consts`: SIBLINGS.txt (mnemonic similarity) missed
  PutSelUnitKazuIcon's real sibling checkMakeUnitKazuByRace, found by grepping 0x2c0; this ranks matched sources by
  the rare immediates (>= 0x40) they share with NAME, rare ones weighing more (cache build/hunt/constcache.json)
- **sibling-copy-0.96** a sibling at 0.96+ in SIBLINGS.txt: copy it word for word WITH its profile first; leftover
  1-2 diffs come from one reused variable or one init placement (OnStartFly, func_ov115_020e7164, func_ov116_020e5158)
- **cpp-trycatch** an fp frame with `str sp,[fp,#N]` + a separate fragment calling __end__catch = MSL helper code:
  `.cpp` with try/catch(...) (+ `throw;`) on `2.0/sp1p5 -Cpp_exceptions on`; `workbench.py merge NAME 1` absorbs the
  fragment, `ehsplit.py NAME --src FILE` splits the tables (f538, f6fc, f78c, bb24 done)
- **eh-table-format** decode a table: `mwldarm.exe -dis -show exceptions x.o` (paste ROM bytes over a .o's .exception).
  Header 4 bytes (saved regs, frame size, fp), then a halfword PC range (hi = start*2, lo = length*2, first to last
  call return address), actions (0x8f SPECIFICATION + type-string pointer, 0x8d ACTIVECATCHBLOCK). A throw(T) spec
  points to the compiler's "!T!" string in .data: operator new[] = `throw(std::bad_alloc)` (func_0202f470 table
  matches but the pointer is a relocation: ehsplit refuses relocations, TODO). func_0202f3f8 (operator new): ROM range
  starts after the malloc call, every source/profile tried covers it (scratchpad eh.py prints tables)
HoM r58 lists 7-9 (2026-12-08)
- **stack-param-O2p** radump shows the coloring already right and only one load sits in the wrong place (scheduled at
  entry): make the value a plain stack parameter (its vreg gets a low index) and try `-O2,p`, which keeps the load in
  the loop preheader (func_ov004_020bb174/bb328 12 -> 0; profsweep finds the profile at once)
- **extern-array-1** `extern T sym[1];` walked past its end makes the alias set ALL: a store stays before a load
  (func_ov112_020e1d9c 7 -> 4)
- **sibling-split-stmt** an expression-order search stalls: copy the sibling's split statement as is, a two-term
  partial first, then a scoped block with named temporaries ORing in the rest (func_ov117_020ecbe4 8 -> 0, OAM word)
- **judge reads the header** `workbench.py judge` now tries the file's `/* compiler: */` profile first; before
  2026-12-08 it ignored it (a -Cpp_exceptions on .cpp compiled as a tail call and looked like 11 diffs)
HoM r58 list5 (2026-12-08)
- **copy-1.00-sibling** a sibling at 1.00 in SIBLINGS.txt: copy its source word for word, rename name/callees/data
  (func_ov004_020bb518 from bbe18). Now done without AI by clone-modules
- **noreturn-ending** a function that ends in a call that never returns: `while (1) { f(); }` and `f(); while (1) {}`
  give different branch targets; the final `b` target is not flagged by the diff, so try both
HoM r56 list22 (2026-12-08)
- **struct-pad-shift** every load/store past some offset differs by the same constant (4): a padding array of the struct
  has the wrong size (changeMoveAction `padc[0x10]` -> `[0xc]`, 38 -> 9), check the layout before registers
- **copy-then-advance** (1.2 Thumb, func_ov123_020ac654 29 -> MATCH): the parameter stays the fixed base; a copy
  `p = start;` as the FIRST statement is the moving pointer, advanced in separate statements (`p += 6; p += len;`): one
  expression folds the copy back into the parameter
- **stack-local-order** the declaration order of address-taken locals sets their stack slots (`s32 sp8; s32 sp4; T t;`
  took changeMoveAction 9 -> 0): permute only the address-taken ones
- **volatile-reload** (r56 list21 func_ov112_020e7ecc 15 -> MATCH): the target reloads a global field inside a loop
  whose only store is to a field of another type; type-based alias analysis hoists our load: make that field (or that
  one read) volatile
- **stack-slot-from-target** read the sp offsets of the struct locals in the target and declare them highest offset
  first (func_ov004_020c3b10 43 -> 34, every sp offset right)
- **decl-subset-exhaustive** `declperm.py NAME FILE --subset a,b,c,d` (r56 list20 setOneMojiChr: random declperm
  stalled at 11, the 24 orders of the 4 inner-loop locals gave MATCH): every order of only the locals whose registers
  still differ. declperm now also reads the file's profile header, skips brace-initialised arrays and trailing comments
- **repeat-to-inline-helper** (r56 list20 MoveViewPoint 21 -> MATCH): 3 near-identical `g->X += div(g->Y - g->X, n)`
  lines -> one `static inline` helper taking the struct pointer and an index (`p[k]`, `p[k + 3]`): the counter/pointer
  register swap went away
- **cpp-vcall-regs** (r56 list20 func_ov110_020e1ef4 1.2/sp3, 25 -> MATCH): a C function-pointer vtable call has the
  same instructions as a C++ virtual call but other registers; a real class with dummy virtuals for the slot offsets
  (+8/+12 = two dummies first) and `extern "C"` fixed it; other VX stream readers in ov110/ov111 are candidates
- **pool-dup-addend** a target pool holding the same address twice: an access through another symbol with a negative
  index (`data_ov105_020d0904[-2]` = `data_0900`) makes its own pool word (r56 list20 func_ov105_020d04a4, still 1 word)
HoM r57 lists 2-5 (2026-12-08)
- **chain-assign** `a.h112 = a.h110 = 0;` when the target makes a constant early and the other registers shift around
  it (func_ov119_020ecb24 44 -> 4); chain order = reverse of the target's store order (relcheck catches a wrong one)
- **assign-in-call-arg** `f(0, g.x = h(), n)`: the field address is loaded after the call (func_ov119_020ecb24 4 -> 0)
- **index-cast-1.2** `in[(u32)(i + 13)]` gives `add rX, i, #K; ldrb [base, rX]` instead of a folded `(base+i)[K]`;
  `x = x ^ y` instead of `x ^= y` keeps a constant-index address from being hoisted (func_ov123_02093e68 45 -> 0)
- **separate-loop-locals** two inner loops whose counter/pointer registers are swapped: own locals for the second loop,
  increments in the target's order `e++, j++` (func_ov112_020e8330 42 -> 17)
- **head-merge** two branches that start with the same loop setup get merged and hoisted above the `if` (size miss):
  change one branch's layout (`if (m < 0x80) *d = x; else *d = 0;`) (putOneSomeFrame 53 -> 29)
- **by-value-struct-1.2** an 8-byte struct kept on the stack, global fields reloaded after each store = an inline
  by-value struct return; out-params, arrays and constructors fold into registers (func_ov123_020c8d2c, not matched)
- **rewrite-raw-draft-first** (r57 list6: both matches, func_ov111_020e2e9c 65 -> 0, func_02006ff8 62 -> 0): a dir
  file that is still raw m2c (M2C_UNK, wrong strides): rewrite from the asm with typed structs before any lever, then
  profsweep again (02006ff8 moved from 2.0 -pid to 1.2/sp3: only 1.2 makes the `orreq` if-conversion)
- **frame-size-struct** `sub sp, #N+4` instead of pushing r3: the first-declared address-taken struct is a word bigger
- **guard-then-base** a table base loaded after the early-exit guard is the compiler's strength-reduced `tab[i]`: drop
  the walking pointer local and write `tab[i].field`
- **regnorm** `workbench.py judge` now also returns `lcs` and `regnorm` (instructions without a partner, with registers
  renamed): a near miss with small regnorm is a pure allocation problem (declperm/loopvars), a large one is shape
- **cxa-vec-abi** (r57 list9, func_0202f64c / func_0202f594 MATCH on `2.0/sp1p5 -Cpp_exceptions on`): HoM main
  0x0202f4xx-0x0202f7xx is libsupc++'s array new: `__cxa_vec_ctor`, `__cxa_vec_new`, `__cxa_vec_cleanup`
  (func_0202f538), operator new[]/delete[] (func_0202f470 / f49c); write them from the Itanium ABI semantics with
  try/catch, for-header `p += size, n--` (counter decremented last). Same family: f744, f580, f7d4
- **pressure-mode** (r57 OAM family, Frida schedtrace + pr.py): a loop body that starts with more than 14 live values
  is scheduled in register-pressure mode, which ignores critical-path heights (increment first, dependent loads late);
  no statement order fixes that: cut the live values entering the block (shared global pointer, fewer pool addresses)
HoM r58 lists 3-4 (2026-12-08)
- **partial-sum-temp** mul/mla chain in the wrong order / accumulator: `t = ah*bl + al*bh + ((ah*bh) << 16);
  ret->v = t + ((u32)(al*bl) >> 16);` then the orders of the extraction lines (func_ov004_020b9490 3 -> MATCH)
- **cpp-zero-in-callee** ov004 Fx family: `out->Set(Fx(x), Fx(y), Fx(z))` with the zeroing inside the inlined
  setter (func_ov004_020cb0a4 MATCH); a const-reference setter copying field by field, called with a constructor
  temporary, reproduces dead stack-temp stores that `o = VecF(...)` cannot (func_ov004_020beea4 MATCH)
- **callee-param-signedness** an `s32` length parameter (FS_ReadFile style) instead of `u32` moved a load before the
  argument movs (func_ov112_020eaa90 3 -> MATCH)
- **inline-method-hand-expand** C++ inline method (`PVec::push_back`) written out in the caller with its locals at
  function scope fixed an r7/r8 swap (func_ov004_020c20c8 34 -> MATCH)
Statement / expression shape (HoM r55, 2026-12-06)
- **iv-offset-order** loop: only `add rX, iv, base` operand order wrong: write that ONE access as `s32 off = i * K;` at the loop top and `*(T *)((u8 *)(off + (s32)base) + offs)`, other accesses stay typed (KihonPalTrans, last diff)
- **cpp-member-on-temp** ov004 Fx C++ family: member function/operator on the rvalue of a struct-returning call (`g(a).deg()`, `tbl[(f(a) >> 16) + 0x5A]` with `struct Fx { s32 v; Fx(){} s32 operator>>(s32) const; }`, `extern Fx tbl[]`): gives `add r1,sp,#0; ldr r1,[r1]` and stops the index add folding into the pool address (func_ov004_020b90c0)
- **expr-temp-chain** mwcc 1.2 xor/or chain: accumulator is the 2nd `eor` operand; `t = x ^ y; u = t ^ b; r = u ^ a;` with a NEW temp each step puts it first (reusing one temp scrambles registers) (func_ov123_02087348); 2.0: nest right `(a<b) ^ ((b<0x4F) ^ (...))` fixes the schedule (func_ov123_02090a5c)
- **split-reused-var** one pointer reused for two call results -> two locals, then permute declarations (1 order of 12 matched ReadOneString); **merge-var** the reverse: two short-lived values in one variable / a dead parameter reused as a later loop counter (020a1a28 21 -> 11, ov118_020e28cc 22 -> 15)
- **index-reexpr** recompute a modulo index inline in each section instead of a shared sum (func_ov117_020e66f8 28 -> 9)
- **loop-rewrite-from-asm** when m2c is hopeless: plain nested loops indexing `base[x + yy*W + dx]` directly, no row pointers, decl order from the asm (SetCarisumaMap 28 -> 0)
- **byte-temps** 2-byte unaligned copy: two u8 temps then two byte stores keep the destination pointer in a register (a B2 struct copy folds it into the sp offset)
- **o3p-1.2** 1.2 if-converted where the target branches, or `arr[i-1]` folded into the store offset: `1.2/sp3 -O3,p` (func_ov123_020bad8c 30 -> 4, func_ov123_02087348 MATCH); block-local `u8 prev = buf[i-1]` gives `sub`+`ldrb [r0,r7]`, a function-scope one `add`+`[r7,#-1]`
- **loop-tail-return** target `b <loop>; pop; bx lr` (dead epilogue after an infinite loop): `for (;;) { ...; if (e > d) return 1; p += d - e; }` with the update LAST, no if/else, no continue; `if (e <= d) { p += ...; continue; } return 1;` if-converts and inlines the epilogue (func_ov123_02076a00, 31 -> MATCH after its split symbol was merged)
- **struct-array-global** (arrayglobal.py variant `struct-array-global:X`): keep the struct type but declare the global as an unsized array of it, `extern T x[]; x->f` (SND_RecvCommandReply 4 -> MATCH where `extern s32 x[]` gave 17)
- **idx-k-locals** `i2 = idx - 2; i1 = idx - 1;` at the loop-body top (reverse order) fixes 2.0 register order of index subexpressions (forShipHPbarMake 58 -> 47)
- **split-loop-vars** a second loop gets its own pointer variables (`d2, s2`, declared d2 first) instead of reusing the first loop's (func_ov004_020bbe18 5 -> MATCH)
- **global-u32-local** `sp = (u32)data_X;` then `(u8 *)(sp + j * K)`: changes which value gets which register; with a full declaration permutation (2.0 picks registers from the highest-numbered variable down) PutIconInit 9 -> MATCH. mwcc_ra tools take .cpp since 2026-12-06 (radump.flags_for)
- **const-table** (arrayglobal.py variant `const-global:X`): `const` on a read-only extern table lets 2.0 schedule its loads past pointer stores (mtx_RotateX size miss -> MATCH, recovered by the tool)
- **switch-cases-no-rangefold** `switch (a) { case 4: case 5: ... }` when the target has `cmp/cmpne` and `a==4 || a==5` folds to `sub/cmp/bhi` (CheckCanTargetting MATCH)
- **profile-2.0-first** a function calling __PROFILE_ENTRY: always judge `2.0/sp1p5 -profile` too (CheckCanTargetting and mtx_RotateX matched on 2.0 after every earlier try used 1.2)
- **double-plus-assign** soft-float double field: `*(double *)&e->pl += q;` (not `x = x + y`) gives the `add r5, e, #4` high-word base; the quotient in its own statement before (func_ov111_020e994c size miss -> MATCH)
- **struct-copy-init** a byte array local copied from data 2 bytes per iteration in the asm: `T24 t = data_X;` struct copy (func_ov123_0209407c MATCH)
- **reread-not-temp** read `*p` twice instead of through a temp to swap two registers (func_ov112_020e8e7c MATCH)
- **family-check** conditional-compare chains (cmpeq/lsleq) or if-conversion in the target under a 1.2 profile line: the function is 2.0 (GetKazeSortieWaitFromShip 55 -> MATCH on 2.0). declperm (and declclimb/declrand/profdecl) split `T x = E;` locals into declaration + assignment since 2026-12-06
- **thumb-1.2base** ov123 Thumb = `1.2/base -thumb` (`bx rN` jump table, `pop {r3}; bx r3`), `-flag no-opt_loop_invariants` keeps pool addresses/0 in the loop; in auto_match.THUMB_EXTRA since 2026-12-06 (func_ov123_020ac014, 020a90a8 MATCH)
- **flag-pairs** 2.0 -profile functions: `-flag no-opt_common_subs` (reloads kept) and the pair `-flag no-opt_common_subs -flag no-opt_propagation` (a local kept alive): changeKiseki2short, WH_StateOutStartChildMP, GetType_cross MATCH; `prototypes/flagsweep.py --all-modules --pairs` sweeps them
- **local-struct-escape** dead local arrays the target still stores: put them in one local struct and pass its fields (func_ov004_020ca768 105 -> 40)
- **case-order** 1.2 lays out switch case bodies in source order: reorder the cases to the target's order (func_ov123_02095274 MATCH)
- **index-cast-nofold** `p[(u32)(len - 1) + 6]`: the cast stops 1.2 folding the constants into the load offset (`subs; adds; ldrb [r0,#6]`) (func_ov123_020a74d8 MATCH)
- **narrow-stack-param** a 5th+ parameter typed u8/s8/u16 makes 2.0 load and store it back to its own slot (`ldr/str [sp,#80]` in the target)
- **family-by-push** `besttry.py profcheck/seed`: a target whose first push saves r3 (alignment padding) is 2.0, a 1.2 header becomes 2.0/sp1p5 (CalcModelMatrix: every attempt 1.2, MATCH on 2.0 -profile)
- **cast-breaks-cse** a stride multiply the target recomputes after a loop: `(u32)idx * 0xd0` on the second use breaks the common-subexpression merge (EndMessageScreenForDS MATCH); `&arr[idx]` with a stride struct (`extern Obj arr[]`, stride 0x110) instead of `idx += idx << 4; base + idx` keeps the parameter's register (setHataPat3D MATCH)
- **O2p-noprop** loops not rotated (`b` to the test at the head) + a constant pointer held from entry: `2.0/sp1p5 -O2,p -flag no-opt_propagation` (CTRDGi_InitModuleInfo 84 -> 3)
- **scope-sink + stmt-perm** move locals set late into the innermost block that uses them, then permute them (`prototypes/stmtperm.py NAME FILE PROFILE START END`): 2.0 spill slots and registers follow (SearchXZinCutModel 20 -> MATCH)
- **io-local-pointer** target `mov #0x5000000` + `strh [rX,#34]`: a function-top `u16 *pal = (u16 *)0x5000000; pal[0x11]`; constant casts fold into a pool word
- **profile-misdecode** m2c -profile drafts with `x = __PROFILE_ENTRY(...)` or `M2C_FIELD(__PROFILE_ENTRY(...), ...)`: the arguments were misdecoded and the function is often `void` with a dead return value (`mov r0, rN` before the epilogue): fix the signature and return first (KeepTouchPanelActionInShip, TG_setObjDirection_withRelay MATCH); deprofile.py only removes the calls
- **cmp-chain-is-if** a cmp/bne chain with no jump table in the target = if/else-if in the source, even where m2c writes an irregular switch
- **type-split-reload** read the same field once as s32 and once as u32 (or pointer / `(void *)` of an s32) to stop the load being reused, where the target reloads it
- **resweep-after-rewrite** re-run the fj flag sweep after any structural rewrite: -flag no-opt_rebuildconditionals found the last 6 diffs of func_ov117_020ec514 on the new shape only
Compiler flags
- **cpp-vcall** target `mov r0,rX; ldr r1,[r0]; ldr r1,[r1,#K]; blx r1` where C gives `ldr r1,[rX]`: real C++ virtual call (`struct VA { virtual void f0(); ... }; ((VA *)p)->fN();`, `extern "C"` on the function and callees: judge then builds f.cpp with -lang=c++). Solved the HoM/Sims 2 vcall order family (Sims 2, func_02045e10)
- **embedded-object** target `add r0,#0x3bc; add r0,#0x2400; ldr r2,[r0]; ldr r2,[r2,#K]; blx r2` with the object INSIDE a global: `((VA *)(data + 0x3bc + 0x2400))->fN(...)` in C++ (`extern u8 *data`), no deref. A `*(void **)(data + 0x27bc)` folds to `add #0x2000; ldr [r0,#0x7bc]`. Solved the HoM ov123 family, unsolved since r15 (func_ov123_020d45ac)
- **sret-virtual** target `ldr r2,[r1]; mov r0,r4; ldr r2,[r2,#K]; blx r2`: virtual returning a struct by value, sret pointer in r0 and `this` in r1 (`struct S8 {s32 a,b;}; virtual S8 f6();`, our function is `S8 f(...)`, `return z->f6();`) (HoM func_ov123_020d4148)
- **volatile-stack** frame `sub sp,#N` bigger than the locals with stores nobody reads: `volatile s32 tmp[N]`, stores in asm order (Sims 2, func_0201af10)
- **nointerworking** target returns with `mov pc, lr` / `moveq pc, lr` where we get `bx lr`: add `-nointerworking` to the profile (`1.2/sp2p3 -nointerworking`, `2.0/sp1p5 -nointerworking`). `-proc` does not change it (Sims 2, func_020de834)
Rewriting
- **asm-rewrite** write the function fresh from `workbench.py info NAME` asm when the m2c draft has the wrong size or does not compile (TnJ: 8/12 fresh writes matched, old drafts useless)
- **typed-struct** replace pointer+offset by a typed struct / struct array (fields, sizes from the asm)
- **sdk-inline** SDK-style `static inline` helpers (G3_Translate, G3_Scale, G3_LightVector, GX visible plane, IME enable/restore, FX_Mul, register writes); `#define` is refused
- **hidden-arg** a value set in r1-r3 before a call and otherwise unused = an extra argument m2c dropped
- **varargs** `push {r0-r3}` prologue = `(a, b, c, d, ...)`; or a `volatile` param read late (Rayman func_02028024)
- **callee-type** declare the callee with its real return type (u8 return avoids `and 0xff`; s32 callee in s16 caller gives lsl/asr)
- **symbol-names** use symbols.txt names for every call (judge masks bl targets; wrong name = link fails, dropped silently)
- **irq-state-return** scratch registers come out shifted by one (r1/r2/r3 in the target, r0/r1/r2 in ours): a value kept live in r0, e.g. the IRQ state `s32 ie = func_0200fa98(); ... func_0200faac(ie);` (HoM r39n func_ov123_020c5908, func_ov123_0206fcf0)
- **guard-preheader** an invariant (`n << 1`) hoisted to the top in ours but computed in the loop preheader in the target: set a local inside the loop guard, `if (i < end) { sz = n << 1; do {...} while (i < end); }` (HoM r39n func_ov123_02078e64)
- **goto-shared-tail** an early return if-converted in ours: nested `if` with `goto done` onto one shared `return K` (HoM r39n func_ov123_0209321c)
- **inline-expr** named intermediate locals break the scheduling: write the bit merge as one expression `*p = (*p & m) | (a & 0xFF) | ((b & 0x1FF) << 16)`; also an address passed inline `&data_x` instead of a `dp` local (HoM r39n func_ov123_020b4e18, func_ov123_02082ef8)
Order / registers
- **branch-invert** swap the two bodies of an if/else (`if (b < n) {A} else {B}` instead of `if (b >= n) {B} else {A}`): block order follows the source (HoM r39n func_ov123_0206b264)
- **loop-counter-type** `u32 i` instead of `s32 i` (bcc/bcs loop exit) and its declaration place moves the registers (HoM r39n func_ov123_020b36e8)
- **decl-order** local declaration order (first declared = higher register on HoM; TnJ: decl order = r4,r5,...) - not for params
- **stmt-order** reorder independent statements / stores (stores keep source order when they may alias)
- **reuse-var** reuse a dead variable / the param itself as loop counter or running pointer (`font = g + 2; *font++`)
- **chain-order** `b = a = 0` vs `a = b = 0` (pool order); **nested-assign** `b = (a = 0) - 1` (no const fold, distinct regs)
- **use-count** a local's register depends on how many statements use it: assign the same variable in every test (`dd = dot - d - r; if (dd > 0)` x3 instead of only the last) gave TnJ func_01ff8e94 the target registers (74 -> 26)
- **swap-temps** pointer/value swaps: `t = a1; pe = e1; ...` all temps first, then all `x1 = x0`, then all `x0 = t` (distinct temp regs), and the order of the groups inside each line = instruction order (TnJ func_01ff99e8 sort of 3 axes)
- **temp-split** `w = d2 - d6; w = FX_Div(d2, w);` instead of `FX_Div(d2, d2 - d6)` keeps the value in r0 (TnJ func_01ff8ac4, last 7 diffs)
- **goto-loop** search loop `b cond` (not rotated, no pre-check): `j = 0; goto check; next: if (..) goto done; j++; check: if (j < n) goto next; done:` (TnJ func_01ff9518)
- **donor-shape** take the C shape of a public donor of a similar SDK function (MTX_Concat43 locals xa/ya/za, xb/yb/zb reused across rows) -> TnJ func_01ff87b4 matched
- **cross-branch** an asm-only function (clz...) that branches INTO another function with no relocation (TnJ _fsub -> _fadd+0xc, _dsub -> _dadd+0x10): add `NAME kind:label(arm) addr:X` to symbols.txt + `from:A kind:arm_branch to:X` to relocs.txt, declare `void NAME(void);` before the asm function and branch to it; compute X from the ROM word (the disassembly offset is NOT pc+8-relative); objdiff needs the patched dsd (dsd-dsi.exe, keeps the bmi condition of arm_branch relocs)
- **static-anchor** a duplicated pool entry for the same address, or `[base, #32]` loads of a neighbour object = mwcc addressing FILE STATICS from one anchor: define the tables as `static const` in the C file (try the declaration orders), let the file own their .rodata/.bss range, rename the symbols to the static names with `local` (TnJ __ieee754_exp)
- **whole-file-ipa** an SDK function stuck on load scheduling / pool order next to file statics: rebuild the WHOLE original file (every function in address order + its statics in definition order) at `2.0/sp1p5 -O4,p -lang c99 -ipa file -inline on,noauto`, compare it as one range with `prototypes/rangecmp.py`, then one delinks entry (.text + .bss) replaces the split files and the .bss blob; statics = `local` symbols with sizes, relocs into an array -> `to:ARRAY add:OFF`. A matched donor file (DQIV) is the fastest source. TnJ SND_RecvCommandReply (snd_command.c, 16 functions, s36)
- **runtime-asm-split** hand-written runtime (_ll_mod/_ll_udiv/_u32_div_f/_dadd/_fadd/_ddiv, proven asm: DQIV libs/Runtime/src/*.s, pokediamond RUNTIME_*.s) whose entries branch into each other: one asm function per entry point, contiguous in source order (`prototypes/split_asm.py`, AWDS ll_sdiv.c/ll_udiv.c/u32_div_f.c CC0 reusable as is); split the symbol in symbols.txt + arm_branch relocs; an inline byte table = `dcd` words (dsd-dsi.exe now marks inline tables $d so objdiff agrees). TnJ s36: +6 routines
- **param-reuse** a load landing in the register of a parameter copy (`ldr r4, [r3, r4, lsl #2]` with r4 = idx) = the original reassigned the parameter (`idx = tab[idx];`), not a new local. `prototypes/varmerge.py` merges every local into every param/local. TnJ func_0203cd5c, func_0203cdd0 (s36)
- **hidden-return** a `void` draft whose target leaves r0 = the search result on the early exit (`bl find; cmp r0,#0; popge`) and r0 = the new slot index on the other path really returns it: `i = find(); if (i < 0) {...; i = count; count = i + 1;} return i;`. TnJ func_02032598, func_02033a2c (s36)
- **local-static** an SDK `if (flag) return; flag = TRUE;` whose store is delayed / whose constant lands in a callee-saved reg: the flag is a FUNCTION-LOCAL `static` (mwcc knows nothing else sees it). The file must own the flag's .bss word: symbols.txt `NAME$N kind:bss(size=4) addr:X local` (mwcc names it NAME$N), shrink the neighbouring .bss blob. TnJ OS_InitLock (s36)
- **shape-first** `build/hunt/s36/msbs.py` (register-blind diff) before anything: a few shape lines = a real source error (TnJ func_02006178: two bitfield names swapped, then varmerge+cmutate+declperm climb 49 -> 0)
- **callee-types** declare every callee with its REAL matched signature (src/ definition), above all the return type: a `short` return kept in an s16 local turns `mla` into `smlabb` (TnJ func_02037bb8: func_02037a38 returns short, pos s16 -> match). Caller side: `prototypes/callsig.py` reads u8/u16 params and used returns from the callers' code (func_02012e28 k is u16; B-spline helpers (u8, u16, s32) -> exact size)
- **exceptix** a data blob at the end of .text = (addr, size, action) triples of MSL functions + 8-byte action records
  before them: the C++ exception index table the linker builds (EXCEPTION command). mwcc emits one `.exceptix`
  entry per (non-leaf) function and `@ET@func` records in `.exception` when the file is compiled with
  `-Cpp_exceptions on` -- even for C, code unchanged. Recipe: delinks header `.exception`/`.exceptix` sections,
  per-file `.exceptix` (12 B per entry) + `.exception` (8 B per record) ranges, `-Cpp_exceptions on` in
  compilers.txt for those files, `@ET@func kind:data(byte[5]) ... local` symbols for the records.
  `prototypes/exceptix.py START END` checks every file first (entries + text unchanged). TnJ data_02063a48 (55 files).
- **literal-owner** a donor's string literals/zero words sitting at an old data symbol: give the C file that .rodata/.data range in delinks.txt, delete the src/data file, replace the symbol by a sized local `@name kind:data(byte[N]) ... local` (dsd check matches any @ names), keep padding inside the range (TnJ __strtold, __pformatter)
- **call-temp** one call per statement / temp for the call result (`s32 t = f(); return t + a;`); args of calls in one expression are all evaluated first
- **accumulate** `ret = A; ret += B;` keeps term order (mwcc reorders `a + b + c` with s64 divisions)
- **inline-addr** pass `L.buf` / `&L` inline instead of a pointer local (changes the prologue)
Types
- **int-vs-long** `int` instead of `s32` (= long in m2c.h) for indexes
- **u8-ptr** byte pointer arithmetic `(u8 *)p + K` (m2c scaled offsets), **extern-type** extern u8 vs s32
- **u32-local** u32 locals for ldrb values compared with bhi/bls; `return (u8)r` for the final `and 0xff`
- **enum-local** an enum-typed local is NOT constant folded (func_0203e12c)
- **neg-mul** `x *= -1` vs `-x` (smulbb), `(s16)*(s16)` product for smulbb, `(long long)a*b + 0x800 >> 12` for smull fixed point
- **double-order** `t = itod(x); t *= 1.8` puts the constant second in _dmul
- **bitfield** `u32 f:1` structs for lsl/lsr/bic/orr; bool flag `long & 0xFF` for `tst #0xff`
- **volatile** `volatile` on HW registers / one table (moves a load); non-volatile 64-bit register write = one stm
Data / addresses
- **dup-pool-prev-array** same symbol twice in the pool = address one past the PREVIOUS array (`&data_021a7224[4]`), only where the address is used whole
- **extern-split** separate extern arrays at struct+offset let mwcc hoist loads (no alias); objdiff accepts sym+off relocs
- **block-init** `V3 z = {0,0,0};` initializer (not assignments) = stores through a pointer reg; initialized locals use reverse-declaration stack order
- **stack-order** stack arrays are laid out in reverse declaration order; a 4-long array forces padding
- **runtime-names** name runtime helpers as mwcc emits them (`_ll_udiv`, `_ull_mod`, `_ll_sdiv`, `_ll_mod`, `_dneq`...) then plain `/`, `%`
- **global-as-array** `extern u8 X[]` / `extern s32 X[]` / `extern T *X[]` + casts instead of `extern G X;`: mwcc moves loads of an array global above stores to locals and stops sinking `n + 1` (TnJ s38, 7 functions)
- **volatile-field** volatile on ONE struct field (not the object) pins one store/copy order (TnJ func_02030388)
- **inline-subexpr** repeat `k - 3` / `idx + dir` at each use instead of a local (temp register swaps, loop IV order)
- **inline-helper** a `static inline` per repeated block / getter changes register colouring (TnJ func_02039e84 84 -> 0)
- **callee-sig** real callee arity, names and param types (missing arg = constant in a register; names alone moved registers in TnJ func_020289e8; u8 stack param fixed the entry arg-save order)
Control flow
- **loop-form** `for`/`do while`/`if (i < end) do {} while` instead of goto loops; unsigned `n > 0` guard only as a for loop
- **if-invert** invert a branch / early return / `if (f()) break; continue;` vs `if (!f()) continue; break;`
- **switch-form** switch vs if/else; `default:` last; case order = body order; explicit `case 4:` before default -> jump table
- **dead-bx-merge** a 4-byte `bx lr` after a no-return function split by dsd: merge it into the previous symbol
Store order / alias (TnJ s42, 2026-11-30)
- **volatile** two stores to different globals in the wrong order: `volatile` on the SPECIFIC fields (not the whole object) + declare the other global at a size that leaves a later store out of range (TnJ func_0203075c: `volatile s32 result` + `volatile s16 prevSel`, 36-40 B struct; ~20000 variants without it)
- **type-pun** scalars the target keeps in stack slots with direct `[sp,#k]` ldr/str (no pointer code): read them once through `*(u32 *)&x` (or a union member); plain `&x` only works while the pointer survives (TnJ func_020343a4 3420 -> 3476/3520)
- **block-scope** declare a local inside the block that uses it: block locals get lower vreg indices, the allocator colours by index (TnJ func_01ff9518 insertion block exact)
- **peephole-alias** clue: a dead spill store is deleted by the peephole only if no memory pcode with flag 0x20 (symbol+nonzero offset folded into the pool constant) sits between it and the reload; offset-0 fields or separate globals do not block it (TnJ func_01ff9518, unsolved)
- **spill-cost-X** spill cost = 2*X + defs - copies, X = use-regions split by any last-use pcode: a named `d = kN - t;` statement right before a term lowers the cost of CSE temps (TnJ B-spline pair, mwcc-re costdump.py)
- **named-knot-vreg-order** move one long-lived value in the vreg index order (named local <-> CSE temp, e.g. `k[i+3]` inline instead of `k3`): the allocator simulator (mwcc-re/t/f368fc/sim.py) says which node must move (TnJ func_02011d5c 94 -> 32)
- **opaque-cast** `((T *)(s32)&global)->field` on BOTH the load and the store of a non-zero-offset field: the alias record stays exact, the peephole deletes a dead spill store (TnJ func_01ff9518)
- **block-cut** mwcc cuts a block when > 100 raw pcodes at a statement start; long blocks run the scheduler's register-pressure mode (limit 14). Keep a block under the cut (`t < (k2 = k[i+2])` in the condition + `k2` in the body saves reloads) (TnJ func_02011d5c, func_020124d8 406 -> 4; mwcc-re/t/s42_fable_*/sc.py, sc2.py, pr.py)
- **post-ra-resched** a block is scheduled again after RA only if a pcode was inserted/deleted in it: duplicate a statement at the end of both if/else branches (`p += 6;`) so it is merged after RA (TnJ func_020368fc)
- **self-ref-ptr** `{ T *t = G->tab; t += j; t->f = rhs; }`: a pointer that refers to itself is not substituted back, so the address loads are scheduled before the RHS (TnJ func_020368fc: right load order, wrong registers)
- **reference-source** library/crypto code (HoM ov123 Thumb, 1.2/base or 1.2/sp3 -thumb): the public reference source matches as is (rijndaelKeySetupEnc/Encrypt/Decrypt from rijndael-alg-fst.c, FULL_UNROLL off); try the textbook source before rewriting from the asm
- **donor-variant** sibling.py >= 0.85 against a matched MSL donor = a variant of the same source (wide char: wchar_t = u16, `L'0'` literals, wcscpy/mbstowcs; s32 -> s64): copy and retype the donor (HoM __wpformatter, float2str wide, longlong2str); a macro-heavy donor goes through `arm-none-eabi-gcc -E -P` (HoM __strtold, literal-owner merge needed)
- **fx-default-zero** C++ V returned by value with doubled zero stores on the return pointer: Fx members whose default ctor zeroes + V(s32,s32,s32) assigning in its body; naming the temporary (`V w = f(); Angle(w)`) restores a copy the target keeps (HoM func_ov004_020c2cdc)
- **inline-repeat** identical repeated blocks (4 unrolled vertex writes, 3-word G3 commands) written as calls to a `static inline` helper with parameters change the register allocation (putOneP_Obj 30 -> 0); but an inline holding a lone volatile store of 0 is dropped by 2.0
- **var-presence** which loop counters exist matters more than their order: a separate counter per loop opens declperm (40 -> 10), merging a counter into an earlier variable or adding a fresh one declared LAST for the last loop fixed what 720 orders could not (SetDamagePutWithID, func_ov122_0205ef68; script build/hunt/r59/d9c/t/merge.py in HoM, to promote)
- **loop-var-swap** nested loop: the outer loop uses the variable later loops reuse (InitMessageScreenForDS 19 -> 0)
- **for-incr-order** `for (...; r++, i++)` order sets the order of the two increments at the loop end
- **u16-signed-cmp** a u16 field compared with blt: copy it to an s32 local first (direct u16 compare gives bcc); a u8/u16 parameter removes an and-mask when stored to two fields
- **chain-assign** `a = b = x` stores b first; `(v << 1) | (v >> 1)` emits the lsr first; `&((Tbl *)((u8 *)tbl + 8))[idx]` for `add r3,base,#8; add r2,r3,idx<<5`
- **sizemiss-score** while the size is wrong the judge's diffs stay at the total: rank variants by difflib over the WB_FULL listings (HoM build/hunt/r59/d9c/t/vj.py, d11/t/dd.py, to promote)
- **scene-asm2c** per-overlay scene state machines (func_ovNNN_020d0xxx) where m2c, sibling and scenefix fail: `prototypes/scene/scene2c.py NAME` writes a first body from the asm (one call per bl with r0-r3/stack args and real arity, exact case labels by simulating the dispatch, step/b0 idioms), `scene/ifconv.py` folds skip blocks; fix protos.h arity/return types by hand, write the rest from the asm, then declperm --subset (HoM r59 d13: func_ov026_020d0fa0, func_ov014_020d08e8)
- **rebuildconditionals** target `moveq rX,#a; movne rX,#b` in the written if/else order where 2.0 swaps them whatever the source: `-flag no-opt_rebuildconditionals` (profsweep tries it; HoM OverLayControl)
- **typed-global-noalias** `prototypes/typeglobals.py IN.c OUT.c`: m2c's `M2C_FIELD(&data_X, T *, off)` -> one typed extern struct per global (skips globals also used as array bases); distinct objects let mwcc reorder loads/stores across globals like the target (HoM ov117_020ea064 size miss -> 7 diffs with the fixes below)
- **inline-addr-temps** write `&data[idx]` inside the expression instead of m2c's `temp = data + idx*0x110` (MomentTouchPanelAction 71 -> 1)
- **hidden-args** m2c drops stack args and r3=0 args: getComIconRect(p,x,y,lo,hi) 5th on [sp]; ov117 020ec328/ec1ec/ec38c `(a,b,x,0,9,0)`; MessageCodeControl 6 args
- **case-ffff-default** one `switch (v)` with `case 0xFFFF: default: return 0;` last gives the two separate `mov r0,#0` return sites m2c splits into two switches
- **vram-base-local** `u8 *vram = (u8 *)0x06400000; vram + 0xAA00` gives mov+add instead of a pool load
- **fakematch-consts** three or more `0xE.......` constants are read as ARM opcodes by fakematch: write them in decimal (MD5Transform, 1.2/base -thumb, RSA reference source)
- **early-break** inside a switch case, `if (p == NULL) break;` instead of `if (p != NULL) {...}`: the NULL path jumps to the switch-exit return, not to a tail-merged `return 0` of another case (HoM MomentTouchPanelAction 1 -> 0)
- **draw-inside-guard** when failing guards branch past a whole later block, that block belongs inside the guard (ComIcomPut 8 -> 5)
- **fold-constant-at-load** add the constant where the value is loaded (`x2 = w->f + K; h = x2 / D;`), not at the use: changes register colouring, keeps store order (MapScrolByPress 7 -> 1)
- **open: higher-scratch** ComIcomPut, func_ov117_020ea064, MapScrolByPress: the target takes a higher scratch register (r3) where ours reuses the lowest free one (r1/r2); no source form found yet
- **persistent-counter-last** (alias scene-asm) a counter zeroed in the prologue and only incremented sits in r5 in the target with short-lived values in r4: declare it LAST, put its `= 0` before the big struct copy, and give cases that reuse other locals their own (`m = max;` between two calls, a separate `mb`); declperm alone does nothing until then (radump.py: mwcc numbers named locals in reverse declaration order; extra live ranges of a reused variable get the lowest numbers) (HoM ov011, ov013)
- **pair-loop-index** an index stepping by 2 next to `i` (`add rX,rX,#2`) is `for (i = 0, j = 0; ...; i++, j += 2)`, not `w[i * 2]`; `[pos << 1]` keeps a `lsl #1` that `[pos * 2]` folds away (HoM ov030, ov007)
- **int-base-operand-order** (alias operand-order) target `ldrh/ldr rD, [Ridx, Rbase]` (index register first): make the scaled index the pointer and add the base as an integer, `*(T *)((u8 *)(i * size) + (u32)base)` (HoM MapScrolByPress 1 -> 0); a call result indexing 8-byte structs with the address in the wrong register: index a flat `s32` array, `((s32 *)&arr)[n << 1]`, `[(n << 1) + 1]` (func_ov007_020d09f4 2 -> 0). Try shapes in bulk with `prototypes/shapesweep.py`
- **switch-fallthrough** `case 3: default: f();` gives the target's `cmp #3; b f` (HoM ov105)
- **sched-tie** two equal-latency movs before a call (`mov r1 / mov r3` order) that no source order moves: known open tie (HoM func_ov026_020d0b9c, 2 diffs)
- **sibling-constants** overlay copies at sibling.py 0.9+ (ov064/ov060, ov056/ov074, ov092/ov045): copy the matched C, change step numbers, call constants, one extra test; clone_match misses them when one call or condition differs
- **msl-eh-record** an MSL C function with a record in the main .exceptix (a load from the exceptix range to it in relocs.txt) is built with `-Cpp_exceptions on` even in C: add the flag, then `prototypes/ehsplit.py NAME --src FILE` (now takes .c) gives it its .exception/.exceptix ranges; literals at an old data symbol become `@x kind:data(byte[N]) ... local` symbols, one per literal, or objdiff rates the .rodata ~50 % (HoM __strtold)
- **bitfield-rmw** a hand-written byte-field read-modify-write of a global (`(x & ~0xFF00) | (((x >> 8) - 1) << 8)`) colours registers differently from the same write through a bitfield struct (`s.mid--`): use the bitfield (HoM func_ov122_02055af0 105 -> 81)
- **rewrite-from-asm** (id) the default for big draft-only functions: typed rewrite from the target asm, not a patched m2c draft (HoM r59: OverLayControl, ov121_020ece28, ov121_020f166c, SetDamagePutWithID...)
- **direct-global-not-local-ptr** writing `g.x` everywhere instead of through `T *p = &g` lets mwcc keep the address in a callee-saved register itself and emit the target's `mov rX, r10` copies (HoM ov121_020ece28 -56 B)
- **sdk-inline-wrapper** when the target loads a size/constant argument before a nested call (`MIi_CpuCopy32(src, f(), size)`), call through a NitroSDK-style `static inline MI_CpuCopy32(...)` wrapper (ov121_020f166c -32 B)
- **inline-const-base** `mov base; add off` where a pool literal was expected: return the base from a static inline (`GetVramB()` -> 0x06600000) and add the offset
- **struct-not-array-alias** a global declared as a struct instead of `u8[]` stops mwcc reordering its store with other globals' loads (13 -> 4)
- **last-case-break** in the final switch case `break;` instead of `return;` reschedules the last call's arguments (4 -> 0)
- **byte-offset-cell** `*(u16 *)((u8 *)&g + i * 2)` instead of `g.c[i]` keeps mwcc from folding a constant offset into the load (one more add per access, as the target has) (HoM ov117_020e3bc8)
- **sched-block-find** on a 4-6 KB function `mwcc_ra/schedtrace.py FILE FUNC --blocks` lists the scheduling blocks; trace the one with the miss with `--pass N --dag`
- **hoist-then-declperm** in a big switch, hoist every block-local variable to function scope and run declperm over all of them (the target reuses callee-saved registers across cases: 231 -> 93), then move single-case variables back into their case (-> 73) (HoM ObjOneParaSet)
- **byte-view-copy-src** `((u8 *)&pk->field)[i]` as a copy-loop source gives mwcc's post-increment pointer (`ldrb r0, [r2], #1` set up after the guard); `p[i + 8]`, `src[i]`, `*src++` do not
- **quotient-local** `off = x / 720; if (k == off)` instead of dividing inside the comparison changes register colouring (64 -> 53)
- **base-offset-struct** `struct { u8 pad[0x14]; T e[]; }` reproduces `mla` + `ldr [#0x14]` with a stride
- **pin-store-before-read** a store of a constant to one global written BEFORE the read that feeds the next call (`g61da8 = 0xFFFF; t = slots[i].b0;`) fixes an r1/r2/r3 swap of the call's arguments (HoM func_ov122_02055af0 cases 0x22/0x24/0x29, 46 -> 22)
- **volatile-bitfield-chain** mwcc 2.0 Alias.c: a struct field with `sizeof(struct) < 2 * (offset + size)` is vague (may alias every extern global), which pins unrelated global stores before it. Pad the struct past twice the offset (`u8 tail[0x800]`) to make it precise, and make its bitfield members `volatile` so their read-modify-writes stay chained in program order while the other globals schedule freely (padding alone: 56 -> 198; with volatile: 56 -> 46)
- **hidden-arg** `prototypes/arity.py NAME FILE` now also counts outgoing stack words (str [sp,#k], stmia sp) before each bl: finds dropped 5th/6th arguments (seven ov122 calls in func_ov122_0205b384)
- **void-callee-blockcut** mwcc 2.0 opens a new scheduling block when a statement starts with > 100 raw pcodes in the current one; an `M2C_UNK` (non-void) return costs one raw pcode per call even unused. When the block cut is a few pcodes off (`stmtcount.py`, `mwcc_ra/schedtrace.py --blocks`), declare unused-result callees `void` (HoM func_ov117_020ea064 7 -> 0)
- **bitfield-cell-view** a u16 cell tested on several bits/fields: read it through a bitfield struct pointer `cb = (CellBF *)((u8 *)&g + i*2); if (cb->b1 && cb->id != 1)` = one ldrh with the target's registers (ov117_020e3bc8 34 -> 16)
- **sym-plus-off-pool** relcheck DIFFERENT because the target pool holds `data_X+0x16`, not a symbol at X+0x16: declare `extern u8 data_X[];` and write `((T *)(data_X + 0x16))->f++` (`f = f + 1` missed on size)
- **redundant-null-test** a doubled dead `beq` comes from `if (p == NULL || (p != NULL && p->f != 2))` (HoM MoveActionsObj case 15)
- **bitscan-for-break** `for (;;) { if (m & bit) break; bit <<= 1; }` gives `tst / lsleq / beq`; `while (!(m & bit))` rotates the loop
- **index-incr-not-plus1** `x = tbl[t]; t = t + 1; y = tbl[t];` instead of `tbl[t]` / `tbl[t + 1]` (the latter folds a second pool word base+2, +4 bytes)
- **hoist-field-read** right size but only r0-r3 diffs = a load-order problem, not a declaration-order one: read the field into a local before the block (`flag = obj->we0;` then `flag & 2`, `flag & 0x10`); declperm can't fix it (MoveActionsObj last 59 diffs)
- **thumb-O1-div** Thumb mwcc 1.2 target calls `_s32_div_f` for a loop-invariant `/` `%` INSIDE the loop: the default level always hoists it (volatile, &x, static const divisor... fail); `-O1` keeps it (profsweep adds `1.2/* -O1[,p] -thumb` for Thumb functions) (HoM func_ov123_020a80b8 158 -> 2)
- **arm-1.2-branchy** 2.0/sp1p5 used conditional execution and stayed 12 bytes short; 1.2/sp3 (branches) matched: try 1.2 on ARM ov123 functions too (func_ov123_020a09ec)
- **alias-object-size** mwcc 2.0 alias pass: a field with `sizeof(struct) < 2 * (offset + size)` is vague (aliases every global), so a draft struct holding only the used fields pins stores/loads in the wrong order. `prototypes/aliaspad.py FILE OUT --judge NAME` pads each extern global's struct type to 2x its size, one type at a time then all, and keeps the best (HoM func_ov120_020f02b8: none 37, all 21, CursorA alone MATCH)
- **zero-local-hoist** a hoisted constant 0 in the wrong order against another preheader statement: an explicit `s32 zero; zero = 0;` local, `~zero` for the -1 (HoM func_ov123_020a80b8 2 -> 0, 1.2/base -O1 -thumb)
- **entry-const-spills** a run of `mov rX,#k; str rX,[sp,#n]` at function entry = loop-invariant constants hoisted out of a retry loop around the whole body: write plain literals inside a `for(;;)` body, they are not variables (func_ov123_020975dc)
- **frame-gap-buffer** unused arrays are dropped, so fill a frame gap by widening the next used buffer and offsetting the pointer (`u8 buf[0x254]` passed as `buf + 0x1c0`), or by making a scalar an array (`s32 st[4]`, used as `st[3]`) (func_ov123_020975dc frame 0x2d4)
- **cse-breaks-named-local** a spilled local keeps its slot whatever its declaration order: radump shows its vreg without flag 0x40 = CSE turned it into a temp (`atks[idx].kind` merged it into `&atks[idx]`). Route the other accesses through the local (`a->kind`), then permute declarations: named locals take vregs and spill slots in reverse declaration order (HoM calcDamage 9 -> 0)
- **direct-volatile-chain** an inline helper writing hardware registers gives the wrong registers: `pos.x = x = expr` chains plus direct volatile stores (putOne_FlyArm 28 -> 6)
- **volatile-mmio-reload** `*(volatile u16 *)0x027FFFA8` makes each branch reload the keypad word instead of one merged load (onceLoopOnAna, last instruction)
- **case-layout-order** mwcc emits switch case bodies in source order: write them in the target's code-layout order, not by case value (StringToChrData 666 -> 82)
- **fulldiff** `prototypes/fulldiff.py NAME FILE [--regs]` aligns the whole target and candidate listings (difflib, addresses masked) and prints only the differing runs; `--regs` masks registers too: what is left is shape/order, the rest is colouring
- **unsigned-index-cast** mwcc folds a constant part of an index into the load offset (`[base, #-184]`) where the target keeps a `sub`: cast the whole index `cells[(u32)(a + t - 0x2E)]` (HoM func_ov115_020e2a80 2864 -> 2868)
- **split-orr-statement** `x = (x & ~0xFF) | 0x34; x |= 0x60000;` as two statements picks the target's orr register (func_ov115_020e2a80 cases 9-11)
- **dead-bit-test-two-lvalues** a dead `lsrs` bit test (no branch) before a store is reproduced only when the two branches write the same field through different lvalues (`g->h344 = 0` / `*(u16 *)((u8 *)g + 0x344) = 0`) (MessageCodeControl)
- **judge-sym-on** (tool fix 2026-12-09) the judge compiled without `-sym on` while the build has it: on mwcc 1.2 -O1 debug info changes register allocation, so a judged MATCH broke the ROM (func_ov123_020a80b8). probe_compiler.BASE_FLAGS now has it; a "1 of the group blamed" with relcheck SAME is worth re-judging
- **no-propagation-literal-reuse** the target loads a constant from the pool then shifts/adds it (not folded): constant in a local + `-flag no-opt_propagation` (with no-opt_strength_reduction for `mla`): func_ov122_0205b384 size miss -> 3 diffs
- **array-elem-base-order** `&((ElemT *)&g)[i + 1]` instead of `(i + 1) * size + (s32)&g` changes which register keeps the base in a loop
- **volatile-spill-local** the target loads a value, stores it to `[sp,#k]` right away and reloads that slot for its first use: declare the local `volatile s32` (frame and spill set fixed: HoM MessageCodeControl 3144 -> 3128 bytes)
- **fresh-local-blockcut** to save one raw pcode before a block cut, give a reassigned shared local its own fresh local (`{ u16 b = expr; f(Sin(b), Cos(b)); }`) or inline its expression; worked where void callees, casts and store forms failed (putOne_FlyArm 6 -> 0). `mwcc_ra/stmtcount.py` now prints the real source line of each statement (was `line 1` everywhere)
- **preheader-join** mwcc 1.2 hoists the constants of an outer loop to function entry while the target keeps them at each inner-loop preheader: put an if/else right before the outer loop (`if (a->f8) again = 1; else again = 0;`, even if it becomes movne/moveq): the loop then has no clean preheader and LICM leaves the constants inside (`again = a->f8 != 0` and `?:` hoist everything) (HoM func_ov123_02083c5c size miss -> right size)
- **mla-form** `d * 3000 + 3000` gives `mla`; `3000 * (d + 1)` gives add + mul (func_ov123_020a3744)
- **voidsweep** `prototypes/voidsweep.py NAME FILE [OUT]` declares each always-unused-result callee `void` (one at a time, then all) and judges: the tool form of void-callee-blockcut
- **recompute-mul-index** the target recomputes `win*0xd0` (`mul`/`mla`) at some accesses instead of reusing the value it holds in r9: mwcc does not share the multiply between different index forms, so write those accesses `[(u32)win]` or through `off = win * sizeof(Win)` (HoM SyncPutMessageOneCharONE). `fulldiff.py --score` ranks such variants (runs / register-masked runs / lines)
- **tail-merge-per-branch** the target recomputes loads or a `/2` in both arms of an if/else that rejoin into a shared tail: write the whole expression in each arm and let mwcc tail-merge it; it also stops a shift being folded into the following `cmp` (a plain local does not) (HoM SyncPutMessageOneCharONE 3300 -> 3344 of 3348)
- **mixed-index-loop** a pre-test and the bottom test of a loop written with different index forms (`[(u32)win]` / `[win]`) reproduce the target's two different loads (same function)
- **store-forward-copy** two stores of the same constant (`a->x = 0x20; a->y = 0x20;`): write the second as a copy of the field just stored (`a->y = a->x`): the constant stays in a register as in the target and the following pool loads move to the target's place (HoM MakeObjWorkByOBJTRS_PARA_0 28 -> 2)
- **table-word-bitfields** a table word read with `& 3` / `>> 2` is a struct array with bitfields `{u32 lo:2; u32 hi:30;}` (same function)
- **builtin-clear** mwcc's byte-zero block (fully unrolled `strb #0` for n <= 8, else `mov rC,#n/4` + 4x `strb rZ,[rP],#1` + subs/bne) is the intrinsic `__builtin__clear(p, n)` (memset, loops, struct copies, compound literals never give it): HoM func_ov123_0207cdd4, func_ov123_02081fd0 (1.2/sp3)
- **shared-done** (1.2) a flag reused by several sibling blocks is one function-level variable: block-local copies take spill slots in another order; **cb-hoist** block-local struct temporaries of sibling blocks declared at function level, in reverse block order, reach the target's slots (func_ov123_02083c5c 100 -> 0)
- **idxsweep** `prototypes/idxsweep.py NAME FILE OUT --lines A-B` tries `(u32)`/`(s32)` on each array index of a range, greedy, scored by fulldiff --score (recompute-mul-index as a tool: SyncPutMessageOneCharONE size gap 48 -> 0 with 3 casts)
- **block-local-vreg** block-scoped locals get higher vreg numbers than function-top ones, so they come first in mwcc's select order and take the low registers: hoist a case's block locals to function top, then declperm (HoM StringToChrData 62 -> 42 -> 26)
- **postinc-split** `*p++ = e` makes a low-numbered temp coloured last; `*p = e; p++;` keeps p its own variable (StringToChrData 26 -> 10); also `v = v - div * q` instead of `v -= q * div`, a quotient as a named block local (-> 2)
- **aliaspad** (id) see alias-object-size
- **licm-order** a preheader whose hoisted `add rX, sp, #off` come in another order than the target is the LICM insertion order (schedtrace keeps it): not a scheduling or register question (func_ov111_020e3ac8, open)
- **type-slot-order** (2.0) spill-slot order follows the locals' types, not declaration order: GetSaveGameData's three slots came out right only with two locals u32 and one s32; tool `prototypes/typesweep.py NAME FILE OUT [--lines A-B]` flips each local's signedness, greedy
- **split-counter** a separate counter per loop, then declperm, closed RestoreLoadGameData's last register swap (stream pointer vs loop variables)
- **byval-ctor-temps** (C++) extra dead V3-sized stack temporaries in the target frame come from a by-value constructor `V3(Fx a, Fx b, Fx c)`; and a "void" constructor-like function may really return `this` (`mov r0, r4`) (HoM func_ov004_020c0098 544 -> 600 of 604)
- **nested-zero-block** (1.2) a big local struct zeroed by an stm loop in the middle of a function: open a nested block `{ T x = {0}; ... }` running to the end; its FIRST declared local gets the lowest slot (opposite of the usual order); memset gives another size, `= {0}` at function level zeroes too early (HoM func_ov123_02081048 518 -> 0, with statement order for two hoisted constants)
- **local-width-swap** two locals take each other's registers and declaration order does nothing: retype one to another width (`u16` -> `s32`); typesweep.py now tries widths too (HoM Move_FlyArms last 7 diffs; typesweep finds it alone)
- **magic-divisor** `umull/smull` by a constant then `lsr #k`: `prototypes/magicdiv.py MAGIC k` gives the divisor (0x248926db >> 14 = / 114800, not / 0x1C000)
- **one-object-globals** a pool holding `sym+off` words or data symbols packed close together (`eca1c`, `+0x408`, `+0x810`...): declare them as ONE struct; separate externs let mwcc assume a store to one cannot touch another, so it caches source loads and merges bitfield stores (HoM func_ov112_020e72cc size 2024 -> 2164)
- **hidden-args-first-try** a call whose arguments look short: check the callee's real arity (5th arg on the stack, a 2nd `1`): KeepTouchPanelAction matched on the first compile once `getComIconRect(p, x, y, id, id)` and `SetCameraObject(obj, 1)` had them (arity.py)
- **empty-last-case** `case N: break;` with nothing in it keeps the jump table at N+1 entries (func_ov113_020e2fe0)
- **raw-word-toggle** a 1-bit toggle written as a bitfield `b8 + 1` makes mwcc emit a separate `&W+off` pool word; the raw-word expression does not (func_ov114_020e282c)
- **dead-var-counter** reuse a dead variable as a late loop's counter to get the target's register order; a fresh counter lands elsewhere
- **const-cse-copy** `a = <constant already in a register>` instead of `a = b` gives the target's `mov rX, rY` where the copy would be coalesced away (HoM func_ov112_020e72cc)
- **size-temp-sched** an argument expression put into a temporary local first moves its instructions earlier (ties broken by creation order) (same function); **inline-fn-vs-macro** an SDK size macro written as a `static inline` function changes the shift folding order (`lsl #2` then `lsl #1`)
- **joint-levers** two changes that each make it worse can match together: SHA-1 func_ov123_0207800c (1.2/sp2p3) 91 -> 0 only with the first loop's counter reused in rounds 20-79 AND the context loaded a..e in order (alone: 171 / 215)
- **copy-temp-blockcut** a statement starting just under the 100-pcode block cut (stmtcount.py): `t = x; field = t;` before it adds pcodes and moves the cut to the target's spot (HoM SetUpOneFlyShip, last 10 diffs)
- **iv-at-use** a strength-reduced index written `k = i * 2` where it is used (not a `+= 2` counter) gives the target's prologue and loop-end order (MoveUnitAllInShip)
- **obj-assign-out-of-condition** `(obj = e.obj) == 0` inside an `||` makes obj a temp; assigned after the test it is a user variable with the target's colouring (MoveUnitAllInShip)
- **case-list-not-range** `switch (x) { case 5: case 6: }` gives `cmp #5 / cmpne #6` where an `if (x == 5 || x == 6)` gives the range check `sub/cmp/bhi`; `if (c) d = 3; else d = 0;` for a partial if-conversion (FlyArmOneAnime)
- **guarded-explicit-iv** register swaps from compiler-made loop variables: write them yourself (a pointer `e++` and a byte offset `off += sizeof(T)`, declared before i) and set their starting values after the loop guard, as a guarded do-while (HoM func_ov111_020e26c4 37 -> 0)
- **hoist-into-guard** a value the compiler hoists out of a loop (`col << 4`) written as a local set inside the loop guard swaps its register with the loop temporary (func_ov111_020ea9b0 8 -> 4)
- **pad-after-rewrite** after a rewrite from asm, run aliaspad: a struct typed only up to the last field used (0x24) let mwcc reorder stores against table loads; padded to 0x54 it matched (func_ov111_020e4cfc)
- **no-propagation-callee-saved** a constant kept in a callee-saved register across calls (r6 = 0x6600000) needs `-flag no-opt_propagation` (func_ov122_02052ec0 61 -> 21)
- **fixed-point-pair** 64-bit fixed-point code: `-flag no-opt_strength_reduction -flag no-opt_common_subs` together (profsweep tries the pair when the target has smull/umull) (func_ov117_020e5f50 358 -> 49)
- **sym-plus-off-split** `src = data; src += 0x140;` keeps mwcc from folding `sym+0x140` into one pool word (SetKazuByObj)
- **ptr-for-index** where `ent = &ents[k]` exists, read the fields through `ent->f` instead of `ents[k].f` and declare `ent` before `k`: the pair swapped k/ent back to the target's registers (HoM CountingTimeInShip 29 -> 3); a future declswap sweep: swap each pair of declarations together with `a[k].f` <-> `ptr->f`
- **first-created-temp** with identical colouring, the vreg that gets the lower register is the temp created first: an operand-order miss means the C must create the other operand's temp first (radump --map shows which) (func_ov112_020e1d9c, open)
- **s32-callee-blockcut** the inverse of void-callee-blockcut: a void callee declared `s32` (result unused) adds one pcode per call and moves a block cut (HoM func_ov120_020ee458 8 -> 0); voidsweep.py tries both directions
- **result-temp** prologue spill stores of hoisted zeros in the wrong order: give each switch case its own join block, `res = ...; ok = res; break;`, in every case (func_ov123_020a51c8 28 -> 0, 1.2/sp3)
Section / build
- **init-section** `#pragma define_section INIT ".init"` + `__declspec(INIT)` for `__sinit_*` only
- **text-data** `#pragma define_section TEXTDATA ".text" ".text"` + `__declspec(TEXTDATA)` on NON-const data, BuildInfo only (crt0 module params + SDK version string; one file per object)
- **link-time-const** relocs `kind:link_time_const(X)` -> `extern T X[];`

## Code rules: which techniques are source, and which are clues

Identical bytes alone are not a match ([CODE-RULES.md](../CODE-RULES.md)). A technique that finds the original's
source is a match. A technique that only steers the compiler is a **clue**: log it (`techlog.py add ... ok`), keep
the file, and report the function as `MATCH-PENDING` with what the trick probably hides. `coderules.py` holds such
functions out of the count until the real source is written.

| technique ids | under the rules | what to look for instead |
|---|---|---|
| typed-struct, callee-type, callee-types, callee-sig, hidden-arg, hidden-return, return-arg, varargs, symbol-names, runtime-names, link-time-const | source | - |
| loop-form, if-invert, switch-form, decl-order, stmt-order, chain-order, accumulate, block-init, bitfield, int-vs-long, u32-local, local-static, static-anchor, whole-file-ipa, cpp-vcall, embedded-object, sret-virtual | source: what a programmer writes | - |
| sdk-inline, inline-helper, donor-shape, donor | source when the helper has evidence (a public decompilation, the same shape in several functions): R16 | - |
| hw-volatile, `volatile` on a 0x04xxxxxx register or the shared work area the ARM7 writes (0x027FFxxx, 0x02FFFxxx on DSi) | source: hardware registers and shared memory are volatile | - |
| profile-sweep, profile-prior, nointerworking, pragma-profile, exceptix, init-section, text-data, ld-align, literal-owner | build facts, not source: no rule applies | - |
| param-volatile, volatile-stack, volatile-field, `volatile` on ordinary data | clue (R17) | varargs, a struct passed by value, a wrong type, an aliasing pointer, a missing call |
| pad-param (`hunt_pad`) | clue (R17) | the real first argument: a method's `this`, a callback cookie |
| call-temp (`hunt_t`), cmp-hoist (`hunt_v`), temp-split | clue (R17) unless the temporary has a meaning and a name | a named intermediate, or an inlined accessor |
| reuse-var, use-count, swap-temps | clue (R30): one variable, several meanings | separate locals; `param-reuse` is source only when the code really reassigns the parameter |
| byteptr, u8-ptr, ptr-u8, extern-u8, extern-type, extern-split, global-as-array, dup-pool-prev-array | clue (R4, R2) when a struct or one global exists | the struct and its member, the containing object |
| goto-loop | clue (R14) | a `for`/`do`/`while` shape, a `continue`, another condition |
| nested-assign, neg-mul, inline-subexpr, enum-local, double-order | check case by case: source when it reads as something a programmer wrote, a clue when it is a contortion | the plain expression with the right types |
| vcall, vcall-this2 through `*(u8 **)obj + K` | clue (R4, R13) | cpp-vcall: the class and its virtuals |
| asm-only, asm-function, asm-rewrite to `asm` | `MATCH-PENDING` (R18) | `ORIGINAL-ASM` needs `config/asm_allowed.txt` or an `// ASM:` citation (runtime-asm-split, cross-branch have one) |
| stmt-perm, rand-perm, near-perm, permuter, declperm, declclimb, cmutate, regfocus, varmerge | searches: their result is a diagnosis, never source to copy as is | read what changed, then write it the way a programmer would |

The search tools mark what they add (`hunt_pad`, `hunt_t`, `hunt_v`), so the checker finds it. Do not rename a probe
to hide it: replace it.

### Games built at -O1 (Toy Shop Tycoon, 2026-12-24)

- **o1-symoff** profile `2.0/sp1p5 -O1,s -sym off`: loads in source order (`mov r2, #0; ldr r1, =x`), loops entered by `b test`
  with the test at the bottom, no conditional execution. `-sym on` (our default) turns the peephole pass off at -O1:
  `mov r4, r0; cmp r4, #0` where the game has `movs r4, r0`. Every version at -O4: 4 exact drafts of 941; with it: 239, then
  600+. `versionsweep.py` tries it on every game. `-opt peephole`, `-flag opt_peephole` and the pragmas change nothing.
- **o1-shapes** `prototypes/shapes_o1.py` (used by `beamsweep.py --prof "... -O1..."`): goto loops as `while` (over half of the
  drafts left), `if ((p = new(n)) != 0)`, member reads kept in a variable before the call (inlined functions evaluate their
  arguments last to first), structures of 8 and 12 bytes copied, s64 stores.
- **sinitgen** `prototypes/sinitgen.py ASM_DIR --prof P`: the `__sinit_*` that are only calls, C from the disassembly (75 of 75),
  then `workbench.py submit-many build/hunt/sinit`.
- **normalize / rulesweep** `prototypes/normalize.py --prof P` rewrites the drafts in the shapes above; `prototypes/rulesweep.py
  --prof P --save` tries each named rule of `shapes_o1.py` alone, in greedy rounds, and prints how many drafts each one helps
  (first round here: 145 closer, 30 exact). Then `armsweep.py abisweep --near`, `famport.py`, `sweepcommit.py`.
- **text_var** a constant address used twice in a row stays in a register only when a variable holds it
  (`const char *p = data_X; f(s, p, strlen(p))`); the address of a named object is loaded again each time.
- **ipa-file** a constructor inlined only where it is used once in the file is `-ipa file`. Seen on the TinyXML 2.5.2 (zlib) inside
  this game: 54 functions exact without it, 66 with it. No effect on a draft alone in its file (0 of 256): it needs the whole
  source file, or the inline function defined in the one-function file.
- **embedded library** strings such as `tinyxmlparser.cpp` name a public library: compile its sources with the game settings,
  compare every function, take the names of the callees from the relocations (`names.apply`), one function per file.

### Functions `dsd init` missed (ARM games)

- **text-holes** `prototypes/findfuncs.py` (report, then `--write`): run it first on a new game. `dsd init` stops at the first function it
  cannot read (signed jump table `subs; addpl pc, pc`), so later code has no symbol and the percentage ignores it. Check: every `bl`
  lands on a function start. Higurashi 3 2026-12-24: 996 -> 4,503 functions, the displayed 60.45 % was really about 12 %
- **abisweep --all-asm** pass a full disassembly (config copy with empty delinks): signatures known went from 1,701 to 4,543
- **near-repair** `prototypes/errnear.py --prof "1.2/sp3"` between two `armsweep.py abisweep --near`: the drafts that do not compile are often one
  type away (149 drafts, 104 KB on Dr Kawashima's Brain Training, 2026-12-24).
- **second-compiler-zone** judge the near misses again with the older builds (1.2/sp2p3, 1.2/base) and look at the addresses of the exact ones:
  Dr Kawashima is 1.2/sp3, its libraries (0x0209a000 to 0x020c4000, one of them linked twice, 0xD048 apart) are 1.2/sp2p3.
- **call-variants** `prototypes/armsweep.py rules`: `f(x) op y` split through a local, `(u8)/(u16)` casts removed, pointer/global widths
  taken from the asm, `if (c) return A; return B;` written as a ternary or inverted

### A game with a dozen guessed profiles (Cooking Mama, 2026-12-24: 33.43 % -> 59.61 % code, no AI)

- **recompile-the-matched** a game matched for months with many profiles: compile again every function ALREADY matched with each version, by
  address. The right compiler re-makes nearly all of them (1.2/sp4: 956 of 1,004 of the game code, the default 2.0/sp1p5: 385) and the
  library shows as an address range (1.2/sp2p3). Then `prototypes/profclean.py 1.2/sp4 --lib 1.2/sp2p3 --apply`: compilers.txt 950 -> 588 lines.
  `-O2,p` or `-O4,s` that win on some drafts only are not a profile: they undo the shape of the draft (`*(s16 *) ((s8 *) X + i * 2)`)
- **near-diff reading** `prototypes/nd.py NEAR.json - func...`: count the differing opcodes of all near drafts, read the largest classes, write
  one rule of `shapes.py` per class, sweep again (5 rounds of 2 minutes: 50 functions)
- **normsweep** `prototypes/normsweep.py --prof P --start build/hunt/abi_near.json`: the corrections TOGETHER; a rule alone often looks worse
- rules that paid: signed division (`(x >> 0x1F) + x / 9`), struct copy cut by m2c (`ldm/stm` tail), typed arrays instead of byte offsets, arguments still
  in r0/r1 at `f()` (`atan2(dy, dx)`), linear congruential generator as an inline function, `switch` with cases below zero (`adds; addpl pc`),
  `X[(u32) (i + 6)]` written twice instead of a temporary, `X[i][j]` for `mla`, extern table of the wrong width

## Library sources with every compiler, statics owned by the function (HoM EU, 2026-12-25)
- **donorver** `prototypes/donorver.py DONORS_DIR REPO[,REPO] [--match RE] [--versions V,V] [--glob '**/*.cpp'] [--opt=...] --unmatched`:
  compiles the public library sources with every mwcc version and compares with the functions still missing. donors.sqlite only
  knows two compilers. A `near` line above 80 % is worth reading (`--keep` leaves the object): MBi_ParentCallback and
  MBi_ChildCallback were an older SDK version, only the `ending` checks had to go. C++ sources need `--opt="-O4,p -Cpp_exceptions on"`
- one overlay can mix compilers: HoM ov123 has 1.2/base (CPS, SSL), 1.2/sp3 (G2D, DWC) and 1.2/sp4 (DWC utility windows)
- **((void) 0)** keep the emptied SDK asserts inside the inline functions of a header: they change the 1.2/sp3 schedule
- **ownstatic** `prototypes/ownstatic.py DRAFTS.json OUT`: a variable declared `static` in the function instead of `extern` moves
  its store across volatile reads (CTRDGi_InitModuleInfo). `/* thunkobj: rename OLD = NEW */` also accepts such a static, for the
  other files that still share the variable
- **autoperm** has a new move, a parameter copied into a local (CPSi_big_div), and `--seed`, `--pad`
- **asmunit** `prototypes/asmunit.py SRC MODULE START END` (hand-written asm range -> C asm file, checked) and
  **draftmatrix** `prototypes/draftmatrix.py` (all drafts x struct padding x profiles)
- (dead end) MB_Init is byte-identical only with a function of the same file that uses mbi_life_frame: a stand-in is fake code
  (R17). It needs mb_wm_base.c merged, whose ChildCallback wants `-O2,p`

## Last-mile levers: near misses of 2 to 50 words (HoM EU, 2026-12-26, three teams of Opus agents, all 89 matched)
Order to try on a near miss: globsize, guardforms, argcount, rettype, typeclimb (each under a minute), then the manual levers.
- **batchscore** `prototypes/batchscore.py NAME FILE...`: 40 variants/s in one compiler call (library for all the tools below).
- **globsize** `prototypes/globsize.py NAME FILE`: declares every extern object with its REAL size (up to the next symbol) and `int`
  index parameters. QuadArrow 53 -> 0, func_ov112_020e7d20 31 -> 0; also removed odd profiles on two matched functions.
- **guardforms** `prototypes/guardforms.py NAME FILE`: `if (ok) { A } else { return; }` for each early exit. The block's last `b` is deleted
  after register allocation and the block is scheduled again. ScanParentCallback 6 -> 0 (after 30,000 blind variants).
- **argcount / rettype / typeclimb** `prototypes/*.py`: missing call arguments; callee `void` against `s32`; `int` against `s32` (long).
- **real constructor** (manual): a function that stores a vtable at [this] and returns `this` is `T::T()`; when it resists, give the base class a
  destructor (`struct T : B`, `~B();`): the loop addressing changes even with exceptions off. Marker `thunkobj: keep NAME = _ZN..C1Ev`.
- **new X** (manual): `void *m = alloc(size); return m != 0 ? Init((X *) m) : (X *) m;` with an inline Init: the ternary's copy is deleted late.
- **100-pcode block cut** (manual, `mwcc_ra/stmtcount.py`): stores after a loop in the wrong order by groups = the cut has to move a few pcodes;
  a zeroing constructor costs 2 pcodes per field, `Fx r; r.v = v; r.v -= b.v;` and `return Fx(v - b.v);` do not count the same.
- **inline getter on an index** (manual): two scratch registers swapped between a table base and `id * sizeof`: read the fields through
  `static inline u32 GetX(s32 id)`. A getter taking `u32` beside direct `int` indexes forces the address to be computed again.
- **repeat the expression** (manual): only `[sp, #N]` differ: write `y + k` everywhere instead of a local; give each `case` its own counters.
- **function-owned .rodata/.data/.bss**: block-scoped initialised arrays and statics. In symbols.txt the names become `@NN` / `name$NN`, `local`;
  when another file uses the static, `thunkobj: rename` (C++ file only).
- **function-owned globals + `-ipa file`** (manual): an extern "struct" whose order looks like a hidden block boundary or an impossible alias can be
  several globals DEFINED in the function's own file: with `-ipa file` mwcc addresses them from one base (`[r1]`, `[r1, #0xc]`). Sign: the draft
  needs a struct larger than the space before the next symbol. Every global must be used in the file, so bring the neighbour functions into
  it, and try the declaration orders (offsets follow them). func_ov119_020efe68, 8 functions in one file, after three failed teams.
- **real class tree** (manual): constructors storing several vtables: write true `virtual` classes, with the abstract class in between (a slot
  shared by all derived vtables and missing in the root vtable). Its vtable stores are deleted but count for the 100-pcode cut.
  Markers `thunkobj: vtable _ZTVx = data_y` and `extern OLD = NEW`. func_ov004_020cbb8c; one tree for 8 functions, two odd flags gone.
- **repeat the common product** (manual): fixed-point code with rotated registers: `Mul(Mul(cx, dist), sy)` and `Mul(Mul(cx, dist), cy)` instead of
  a local for `cx * dist`. func_ov111_020e24fc 17 -> 0.
- **shared helper with a parameter that is 0** (manual): a flag test with an unused result before the same store on both sides:
  `static inline void SetLineStart(s32 n, s32 side, s32 indent)`. MessageCodeControl and its twin.
- **ghoststore** `prototypes/ghoststore.py NAME FILE`: finds a deleted store `x = 0; x = v;`. ObjAnimePatWorkSetForAob2Data 8 -> 0 (diagnosis; keeping it
  in the source is the user's decision).
- **thunkobj: data NAME**: adds the `$d` mapping symbol to data placed in .text (SDK version strings, module params). Only needed with a dsd that marks
  such data in the target object: 0.12.1-dsi.3 does not, and the published games need no marker.
- **count the file's variables** (manual, `-ipa file`): mwcc sorts ALL the variables of a file together, .bss ones included, with an unstable sort. When
  two variables of `.data` come out swapped whatever their declaration order, a variable of the original file is missing: declare the ones the
  SDK file has, then try the declaration orders. MB_Init (NitroSDK mb_wm_base.c): the invented callback of the first match was
  only standing for `scanParam`, `wmBuf`, `p_mbi_param`, `mbc`. Functions the linker removed (MB_SetLifeTime) can stay in the source: `ld_align`
  empties an unreferenced function that the game's symbols do not know, when the size then fits exactly.
- **thunkobj: join .bss**: a variable with `aligned(32)` gets a .bss section of its own; joined as the linker does.
- **inline tables of hand-written assembly**: `.L_ADDR kind:data(any) addr:... local` in symbols.txt gives the target its `$d`, so objdiff stops reading a
  jump table as instructions (96.7 % -> 100 %). Needs dsd 0.12.1-dsi.3 (`dsd = "dsi-enhanced"` in game.toml) (no type, no size, not checked by name). A second entry point that
  starts with a conditional branch: `kind:function(arm,size=N,unknown)`.
- **compare the dropped exception record** (`-Cpp_exceptions on` + `thunkobj: keep`): compile without the marker and compare `.exception` with the ROM's
  record (address in the third word of the .exceptix entry). Identical = right source and options (UnwindStack, HandleUnexpected, __unexpected).
- `mwcc_ra/passes.py FILE FUNC`: pcode after every backend pass, only the passes that change something.

## Known dead ends (do not retry without a new idea)
- **bitfield-u32** `prototypes/bitfield.py` (m2c `(u32) (E << A) >> B` -> read through a bitfield struct at E's
  address): HoM 2026-12-04, 15 near misses with such pairs -> the compiled code is identical every time (0 changed).
  The 293 -> 26 of func_ov120_020ee458 came from the rewrite around it, not from the bitfields
- (SOLVED 2026-11-10: profile `-pragma "opt_propagation off"` + first arg in a block local) 5th stack-argument register order for calls to func_0203d498 (TnJ func_02016a94, 020116d8, 0200d854, 02028714)
- "param kept in r0 + copy" (TnJ func_02013198, func_02031cf0): copies/u32/const/inline all coalesce
- func_0203075c: sub hoisted above str only with a longer chain (~7500 variants + permuter)
- vsweep on TnJ: 2.0/sp1p5 is the only compiler; leftovers are source-level
- `_b` alias symbols in symbols.txt (C-defined bss): use dup-pool-prev-array instead
