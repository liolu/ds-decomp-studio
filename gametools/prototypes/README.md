# prototypes/ - every technique script that is not proven yet

Rule: **every technique is a file.** A trick tried by hand, by an agent or in a session scratch dir is written here as a
script (never only in /tmp, a scratchpad or `build/hunt/w`), so the next session runs it instead of re-inventing it.

- A new technique script starts HERE, with a docstring (usage + what it changes + where it came from).
- If it can run unattended on one function, give it `proto_run(ctx)` (see `../protorun.py`): `protorun.py NAME` then
  runs it on every function before hand work, and logs the result in that function's journal (`proto:<tool>`).
- Paths: import the shared tools with `sys.path.insert(0, str(Path(__file__).resolve().parent.parent))`; run from the
  project dir (`projets/<game>`), write outputs under `build/hunt/`, never next to the script.
- When it MATCHES a function (journal entry `ok`, checked by `../techlog.py stats`), promote it:
  `python ../../studio/gametools/protorun.py promote TOOL` (moves it to `gametools/`), and move its line in
  `../TECHNIQUES.md` from "Prototypes" to "Functional tools".
- A prototype that never helps (many `fail`, no `ok`/`better`) stays here with a note in TECHNIQUES.md: it documents
  what does not work.

Current prototypes (details in each docstring and in `../TECHNIQUES.md`):

| file | runs in protorun | what |
|---|---|---|
| runtimeport.py | no (whole game) | copies the split C runtime (`_dadd`, `_fsub`, `_ll_mod`, `_u32_div_f`...) and the Thumb BIOS swi stubs from Tom and Jerry Tales when the bytes are identical; dry run without `--write` (Higurashi 3: 25/25) |
| findfuncs.py | no (whole game) | first tool on a new game: declares the ARM functions `dsd init` missed (holes of .text, wrong end of .text), so progress counts all the code (Higurashi 3: 996 -> 4,503 functions) |
| versionsweep.py | no (whole game) | also `--overlays --thumb`: every open Thumb function of the overlays in one run (GTA Chinatown Wars: 21,441 raw drafts exact) |
| sweepcommit.py | no (whole game) | every `found*.json` report integrated at once, one build, culprits dropped, ROM check (6,000 functions in 4 minutes) |
| abisweep.py | no (whole game) | signatures of every function from the disassembly, ARM and Thumb, given to m2c; then repairs of its usual errors, 8-byte member pointers by value, C++ virtual calls (GTA: +13,000) |
| famport.py | no (whole game) | matched function -> its twins, numbers and symbols changed (GTA: 160 of 174); `--list N` = open families worth the most |
| bulkperm.py | no (whole game) | decomp-permuter mutations, hundreds of variants per compiler call, one draft per family |
| arrayglobal.py | yes | `extern T data_X;` -> `extern s32 data_X[];`, `extern T X[]; X->f` and `extern const` variants, any global name (HoM: 3 matches out of 51 near misses; r55 variants recover SND_RecvCommandReply and mtx_RotateX) |
| bitfield.py | yes | m2c shift pairs -> bitfield reads (dead end on HoM: code unchanged) |
| m2cstride.py | yes | m2c `&data_X + E` on an `M2C_UNK` (s32) global is scaled by 4: `(s8 *)&data_X + E` (HoM r55: 7 of 31 raw drafts closer) |
| deprofile.py | yes | m2c's explicit `__PROFILE_ENTRY/EXIT` calls removed, `-profile` set (HoM r55: 8 of 31 raw drafts closer, e.g. onceLoopOnAna size gap 40 -> 4 bytes) |
| ivtype.py | yes | loop counter declared u32/u16 with the test kept signed `(s32)v < N` (HoM SetObjBitMap 10 -> 0, recovered by the tool) |
| earlyassign.py | yes | move `local = field/global;` earlier in its block (register order) |
| splitsym.py | no (whole game) | functions whose epilogue dsd split off as its own unreferenced symbol: prints the symbols.txt fix (HoM: 4 cases, func_ov123_02070c78 MATCH once fixed) |
| besttry.py | no | index name -> best earlier attempt in build/hunt + missdb.sqlite (per-name query); `seed` an agent dir with it; `profcheck DIR` fixes `-profile` in the headers against the target's prologue |
| profextra.py | yes | judge the C on every compiler profile hunt knows + 1.2/sp2p3 and -O1/-O2/-O4,s variants |
| stmtperm.py | no | every order of a block of lines (declarations in any scope, independent statements) (HoM SearchXZinCutModel 16 -> 4, then MATCH) |
| declperm.py | yes | random orders of the local declarations (callee-saved register order) |
| declclimb.py | no | hill climb on the declaration order (one line moved per step, parallel) |
| declsubset.py | no | every order of a few named locals, the other declarations fixed |
| declrand.py | no | random full declaration orders in a process pool |
| donorpp.py | no | one function out of a preprocessed donor file (prototypes for the rest, renames) |
| cmutate.py | yes | session-lesson mutations: `s32`->`int`, `x = -x` <-> `x *= -1`, chained assignment order, return cast |
| asmconv.py | yes (asm-only functions) | whole-function `asm` version for swp/swi/mrs/coprocessor functions |
| mscore.py | no | rank variants by mnemonic/shape mismatches, registers ignored |
| regions.py | no | count diffs per region of the target (where is the function still wrong) |
| regcause.py | no | deletes/duplicates each statement and counts which wrong target instructions become right: which statement drives a register/schedule choice |
| regfocus.py | no | after regcause: mutations of the named lines only (move, swap, reuse/inline, split, cast, temp), climbs |
| pragsweep.py | no | every pragma hidden in mwccarm.exe on/off x -O levels, then pairs of those that change the code |
| schedscan.py | no | parallel judge of many variants, compare an exact instruction window (scheduling puzzles) |
| blockmap.py | no (whole game) | every function: matched how / blocked by which parameter (diff class); export + run per class |
| errfix.py | no (whole game) | greedy repair of drafts that do not compile, one rule per mwcc error family |
| asmsig.py | auto_match hook | compiler fingerprints in the target asm -> profile to try first (1.2/b56) |
| retarg.py | no (whole game) | void drafts whose target keeps r0: `return arg0;` (constructors returning this) |
| ldstfix.py | no (whole game) | width/sign-only load/store diffs: pointer type swapped to what the target needs |
| c2asm/c2asm.py | no (whole game) | phrasebook: C idioms in c2asm/patterns.c compiled with the game's profile -> asm signatures, then where they appear in unmatched functions (exact + same shape + spread), every (compiler, cc_extra) setting of build.ninja (+ --sweep: flags of other games), `// @vary` parameters expand one pattern into many, pool constants resolved. c2asm/linemine.py: the phrasebook from .debug_line of matched objects (C line -> its instructions), `mine` / `scan [--from games]` / `check` (leave-one-out). c2asm/loops.py: loop bodies (backward branch) and jump tables (lookup switches). Test 2026-11-27 Sims 2 |
| sonnet/ | no (briefs + ingest) | eight LLM-assisted prototypes: linediff, distill, evolve, equiv, structs, famround, dataset, router (sonnet/README.md) |
