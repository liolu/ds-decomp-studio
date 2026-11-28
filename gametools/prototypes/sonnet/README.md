# prototypes/sonnet - eight ways to use Sonnet-class models for matching (prototypes 2026-11-28)

Every tool runs from a game folder (`cd projets/<game>` or `All-nds-decomp-games/games/<L>/<game>`), writes under
`build/sonnet/<tool>/`, judges with `workbench.judge` (so every miss goes to missdb), and never submits or commits:
matches land in `build/sonnet/<tool>/match/` + `results.json` for `workbench.py submit-many`.
The "LLM step" of a tool is a **brief** (markdown) that an orchestrator gives to a Sonnet sub-agent; the agent writes
files into an `inbox/` (C) or `rules/` (Python), and an `ingest`/`apply` command judges them. There is no API call in
these scripts: the rounds are run by Claude Code agents, like agentfresh/agentnear.

| # | tool | what | test on Sims 2 (2026-11-28) |
|---|---|---|---|
| 4 | `linediff.py NAME F.c` | the diff told per C LINE (`-sym on` + .debug_line), kinds (reg, width/sign, frame size, order, extra, condition), register-swap story; `explain()` used by the others | works; found frame 0x38 vs 8 and r2/r3 swap on func_02002464 |
| 1 | `distill.py mine/stats/learn/brief/apply` | missdb miss -> matched C pairs cut into token edits, classified; patterns seen in >= 2 functions = auto rules; `brief` lets a Sonnet write Python rules in `rules/`; `apply` replays all rules on near misses with per-rule yield stats | 1370 pairs, 273 auto rules; top edit `add-cast u8 *` (289); Sonnet wrote 7 rules (inline_alias, enum_zero_local, cmp_zero_var...) |
| 2 | `evolve.py init/run/brief/ingest/batch` | population of C per function: mechanical mutations + crossover between parents, then a Sonnet gets the best parents WITH their linediff and writes children | Sonnet child matched func_02002464 (22 -> 0) in 13 judges (function was already matched in src/auto: rediscovery) |
| 3 | `equiv.py NAME F.c` / `--selftest` | unicorn runs target and candidate on the same random state, calls stubbed by address: EQUIVALENT (logic right, codegen differs) or DIFFERENT + first divergence | selftest: 57/58 matched functions EQUIVALENT; constant+1 mutants: 23/35 caught |
| 5 | `structs.py scan/show/of/brief` | per module, argument registers followed through mov/add, every field access, unions through calls (hub callees excluded) -> struct groups + draft structs.h | 99 groups on main; Sonnet named 4 and flagged 2 as MERGED subclasses (shared base ctor) |
| 6 | `famround.py list/brief/ingest` | families of unmatched look-alikes (techtags skeleton, re-checked against src/) -> one brief per family: C for members + the shared trick as a rule | Sonnet matched 7/7 of family f0e375876 (all already in src/auto: techtags was stale; filter added since) |
| 7 | `dataset.py export/stats/teach/merge-teach` | (asm -> matched C) chat pairs from every game, deduplicated, held-out games for validation; Sonnet annotates "asm symptom -> C choice" for the LoRA of a local Qwen | 3 games: 4776 pairs (train 2851, val 1925 = Pokemon Dash) |
| 8 | `router.py learn/plan/show` | yield per (worker, size x diffs x attempts bucket) from techlog journals; Thompson sampling / cost -> queue per worker | Sims 2: Sonnet 35 % vs Haiku 24 % overall; s<300, d20+, 2nd try: Sonnet 52 %, Haiku 18 % |

Real run on Sims 2 (343 unmatched functions with a hunt best C, build/sonnet/realtargets):
- distill apply (120 functions, auto + Sonnet rules): 1 match (func_0200cbc8, auto rule drop-volatile), 20 closer
  (func_020044d4 47 -> 7, func_02044a8c 137 -> 57, func_0202e130 108 -> 46).
- evolve batch (40 functions, 4 mechanical generations, no LLM): 2 matches (func_0200cbc8, func_0201ee38 2 -> 0), 9 closer.
- Sonnet children on 3 real targets: func_0206addc 32 -> 30 (loop-head check moved into the loop), the 2 others no gain;
  one agent report (7 diffs with -pid) did not reproduce: always trust ingest, not the report.
- Sonnet family round on f3686896c (3 real ITCM functions): right size, 63 diffs (register allocation), no match.
- equiv on 40 real near misses: 19 EQUIVALENT (logic right, only codegen left), 20 DIFFERENT, 1 compile error.
Both matches pass relcheck (SAME); not submitted.

Known limits / next steps
- linediff: several functions in one file share section offsets; rows are filtered by the function's line span.
- distill: the matched C of old pairs was often reformatted / renamed after the match; `other` holds most edits.
  Auto rules are token patterns with 1 token of context: noisy, `apply` drops rules with 25 tries and no gain.
- equiv: pointers to the candidate's own .rodata (string literals) get fake addresses -> false DIFFERENT on calls
  that take them; Thumb skipped; random inputs miss rare paths (12/35 mutants not caught).
- structs: subclasses calling one base constructor are merged; next: split a group when its members store
  different vtable constants at +0 or pass different type ids to the base ctor.
- famround: techtags.sqlite must be rebuilt (`techtag.py build`) for fresh families; cross-game families not used yet.
- router: the model of each `by` label is guessed by DEFAULT_MAP; rounds should log their model and tokens.
