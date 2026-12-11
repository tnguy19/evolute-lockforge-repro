# Stage 3b: Refinement after judge round 1 (LLM-A)

Round 1 result (see `docs/agent_logs/llm_b/round1_*.md`): Score 8 (B 0.8, C 1.0, S 1.0, R 0.5, P 0),
T/F 10/10, comparison SIMILAR. Both targets were met. Following LockForge, the judge's findings
were fed back to LLM-A for one more refinement iteration.

## Prompt R2.1 (user → LLM-A; the judge's four replies, pasted back verbatim)
> *(round1_01_explain.md … round1_04_score.md)*. Patch the code so these findings are addressed, re-run
> the tests and experiments, and regenerate code_bundle.md.

## Reply (LLM-A): each finding and what changed

| Judge finding (round 1) | Change | Where |
|---|---|---|
| **Bug:** `pipeline._adj` caches by `id(part)`, which can return a stale adjacency set | Cache removed. The edge set is computed per call | `pipeline.redaction_point` |
| SAT: UNSAT racing the timer was reported as a timeout | An UNSAT result is checked first, so it always counts as `broken` | `sat_attack.sat_attack` |
| SAT: the final key extraction is unbounded | Now bounded with `conf_budget` and noted if unfinished | `sat_attack.sat_attack` |
| **B4:** `key_correct` could be `None` (budgeted arithmetic CEC) | New `equiv.keys_equivalent`: the recovered key is compared with the correct key on a miter that duplicates only the cone of the differing key bits. It is exact and fast. The test now requires `key_correct is True` | `equiv.keys_equivalent`, `tests/test_attack_efpga.py` |
| The logs print neither DIP counts nor `key_correct` | Every log line has `DIPs=` and `key_ok=` | `pipeline.run_benchmark` |
| **B5:** the eFPGA bitstream is only an analytic count | `efpga.generate_bitstream` emits the full fabric bitstream (CLB frames plus IO). Its length equals the analytic count, and `decode_lut_bits` reads back the programmed LUTs, which match the attacked netlist's key. Checked in the pipeline (`bitstream_ok=`) and in the tests | `efpga.py`, `pipeline.efpga_point` |
| The eFPGA is IO-bound, which inflates its area | Both are reported: the IO-and-logic-bound grid (what a real fabric must provide; the paper also notes that IO or CLB demand leaves the other under-used) and a logic-only lower bound | `efpga.build_fabric`, `EFPGAResult.area_logic` |
| Key storage is counted for the eFPGA but not for the LUTs | A new column, `area_overhead_keystore_pct`, adds one latch per LUT key bit, the same accounting as the fabric | `pipeline.redaction_point` |
| Area may be dominated by ABC noise | The deterministic `unit` Nangate45 model is reported next to the Yosys area at every point (`a%unit=`) | `pipeline.redaction_point` |
| The eFPGA key reported isn't the key that was attacked | `attack_key_bits` is reported separately from the bitstream | `pipeline.efpga_point` |
| ‖k‖ overstates entropy: inverters create unreachable LUT entries | (1) `lut.lut_support` folds NOT/BUF chains into the truth table, so x and ¬x give one select line. (2) `effective_key_bits` gives a lower bound on addressable entries (random simulation). (3) A new test flips single key bits on addressed entries | `lut.py`, `tests/test_lut_redaction.py` |
| Inverters inflate gate and granularity counts | `iter0` groups each logic gate with the inverters it drives (as with AIG complemented edges). Logs show logic gates and NOT/BUF separately. `eligible` counts logic gates only | `splitter.iter0`, `selection.eligible` |
| `_command_attack` matches "unbroken" | Exact match on the last line | `backends._command_attack` |
| Minor: unused args, IO bits 2 vs 3, the obscure `out_bits`, CLI IndexError, AIGER name collisions, `read_bench` key prefix, unpinned Liberty | All fixed. The Liberty is shipped in `pdk/` with `SHA256SUMS` | various |
| Minutes-long timeouts aren't evidence of resilience | We can't run 24 h attacks (4-core container). Instead, `make_tables.growth_fit` fits SAT time vs #LUTs (quadratic and exponential, the paper's own description) on the broken points and extrapolates the k that reaches 24 h. The report presents a TO as "resists ≥ T s", not as "secure" | `scripts/make_tables.py`, `docs/REPORT.md` |
| Incomplete logs and missing files in the bundle | The bundle now carries full logs, the generated tables, `requirements.txt`, `run_all.sh` and `make_judge_bundle.py` | `scripts/make_judge_bundle.py` |

## New errors met during this refinement

| # | Symptom | Root cause | Fix |
|---|---|---|---|
| E12 | `ValueError: net x_10_ (fanin of x_10__inv) has no driver` in `region_equivalent` | After the support folding, the LUT reads the root `x` while the cut only freed `NOT x` | The cut-point check now frees the roots of the NOT/BUF chains and keeps the chains |
| E13 | Three experiment logs vanished (`/proc/<pid>/fd/1 -> ... (deleted)`) | `rm ...log && nohup A &` put the `rm` in the background, so it raced the jobs started next | Recovered from `/proc`. Re-runs now go through `scripts/run_all.sh` |
| E14 | `ValueError: net _n63 (fanin of lut43__n85_m1_0) has no driver` on `log2_s` | Support tracing went through an inverter that belongs to another sub-circuit. When that neighbour was also redacted, the traced root disappeared | Trace only through inverter-only sub-circuits (never redacted). Regression test `test_all_subcircuits_redactable_together`. All experiments were re-run from scratch with the fixed code (the partial run is kept in `results/round1_partial/`) |
