# Stage 3c: Refinement after judge round 2 (LLM-A)

Round 2 result (see `docs/agent_logs/llm_b/round2_*.md`): Score **9** (B 0.8, C 1.0, S 1.0, R 1.0, P 0),
T/F 10/10, comparison SIMILAR. Both targets were met again. The two partial checklist items (B3, B5)
and the findings of the round-2 explanation were fed back to LLM-A for a third refinement iteration.

## Prompt R3.1 (user → LLM-A; the judge's four round-2 replies, pasted back verbatim)
> *(round2_01_explain.md … round2_04_score.md)*. Patch the code so these findings are addressed, re-run
> the tests and experiments, and update the report.

## Reply (LLM-A): each finding and what changed

| Judge finding (round 2) | Change | Where |
|---|---|---|
| **B3 partial:** the full-level split/re-assembly check was formal only on c17; other designs were checked by simulation | New `reassembly_isomorphic`: after removing port buffers and mapping instance nets back, the re-assembled top-level netlist must contain exactly the original gates (same op, same fan-ins, same owner). This is a formal proof, needs no SAT budget, and now runs on **every level of every benchmark** in `prepare` (plus simulation). Test on all levels of log2_s and multiplier_s, with a mutated gate that must be caught | `splitter.reassembly_isomorphic`, `pipeline.prepare`, `tests/test_splitter.py` |
| **B5 partial:** the fabric was never programmed from the bitstream (only LUT fields were read back and compared with the key) | New `efpga.program_from_bitstream`: decodes LUT fields, connection-box fields and output-switch fields from the stream alone into a key for the attack netlist; rejects a stream whose CB field selects a track the model lacks. The pipeline now programs the netlist from the stream and checks it with the cut-point equivalence (`programmed_from_bitstream_equivalent`). CB field width: the physical field is ceil(log2(Fc·W+N)) = 5 bits, the netlist models an 8:1 mux, so the index sits in the low 3 bits and the upper bits must be 0 (documented, checked). SB bits stay 0 because the attack netlist abstracts the switch boxes into the CB muxes | `efpga.py`, `pipeline.efpga_point`, `tests/test_attack_efpga.py` |
| SAT attack re-encodes the key cone per DIP without propagating the known input values (slow on EPFL k=5) | New `cnf.encode_simplified`: per DIP, inputs and the key-independent nets are constants from simulation; constants and aliases are propagated forward through the key cone before any clause is emitted, and constant outputs are checked against the oracle instead of being encoded. arbiter_s k=25: 15–21 s → 4.6 s. EPFL k=5 is not faster (multiplier 143 s, sin still TO): the cost there is the solver on deep arithmetic cones, not the encoding | `cnf.encode_simplified`, `sat_attack.sat_attack` |
| The 24 h extrapolation is not valid (time-outs are censored; fit forced through the origin) | Removed. `growth_fit` now fits a power law and an exponential with free intercepts in log space on the solved points only, reports the k range and the number of censored TO points, and does not extrapolate | `scripts/make_tables.py`, REPORT §4.2 |
| The selection ablation is confounded (different key lengths, one run each, CPU shared by 4 jobs) | Rewritten: every strategy adds sub-circuits until an **equal key budget** (512 bits) is reached; rocgc and score are attacked twice (median), random uses 4 seeds; it runs alone after the table jobs | `scripts/ablation_selection.py`, `scripts/run_all.sh` |
| Redundant output LUTs: a sub-circuit exporting d and ¬d gets two LUTs | `redact` now detects outputs whose table equals another output's table or its complement and logs them (`redundant_outputs`, `key_bits_folded`). `fold_outputs=True` (`--fold-outputs`) rebuilds them as BUF/NOT. Default stays the paper's ‖k‖ = Σ m·2^n. Measured: 10–30 % of key bits are redundant at k = 150 | `lut.redact`, `pipeline.redaction_point`, test |
| `gates_redacted` not visible in the tables | It is in every log line and in the summary table, with redundant outputs | `pipeline.run_benchmark`, `make_tables.summary` |
| The summary mixes area back-ends | Summary has an `area back-end` column and the unit-model a% for every row | `make_tables.summary` |
| **Bug:** OpenFPGA back-end left `area_logic = 0` → −100 % headline overhead | Falls back to the reported area / bitstream / grid (or uses `*_logic` keys if the tool reports them) | `backends._openfpga`, `tests/test_backends.py` |
| No tests for the plug-in back-ends | `tests/test_backends.py` drives the `command` area, `command` attack and `openfpga` back-ends with fake external scripts, pinning the documented contracts | `tests/test_backends.py` |
| The O(n) claim | The docstrings now say: O(n) sub-circuit *visits* (the paper's claim); port counting adds O(|a|+|b|) per candidate | `splitter.py` |
| Housekeeping: requirements calls yosys optional; `ensure_liberty` does not check SHA; `unit_area` counts dangling inverters; `truth_table` default path ignores `part` | yosys marked as the default back-end; SHA256 checked against `pdk/SHA256SUMS` (mismatch raises); `unit_area` removes dangling gates first; `truth_table(..., part=)` | `requirements.txt`, `area.py`, `lut.py`, tests |

Tests: 22 → 32, all passing.

## Not changed (and why)

* **Corruptibility / other attacks (thin security evaluation).** The paper evaluates the SAT attack only; we
  match it. `effective_key_bits` and the single-bit-flip test give a first corruptibility signal.
* **Attack netlist routing flexibility (8:1 vs a real CB).** Kept: a fuller routing model makes the SAT
  instance much larger without changing the conclusion (eFPGA ≫ LUT area). The eFPGA SAT time remains a lower bound.
* **Minimum 2×2 grid on tiny regions.** Kept and documented; the logic-bound figure is reported next to it.
