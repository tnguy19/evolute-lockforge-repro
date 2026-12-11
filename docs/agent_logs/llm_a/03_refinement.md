# Stage 3: Refinement loop (LLM-A)

## Prompt 3.1 (verbatim)
> Generate the YAML file for the BCSRP checklist for this logic locking scheme.

### Reply (LLM-A)
`judge/bcsrp_checklist.yaml`: 5 behaviour checks (B1–B5), 12 concepts (C1–C12, from
`01_forethought.md`), 11 structural elements (S1–S11), reproducibility R1, and six penalties
(P1–P6, each graded minor, major or severe). The score is
`max(1, floor(10(0.4B + 0.3C + 0.2S + 0.1R)) - P)`, which is LockForge Eq. 1.

## Prompt 3.2 (verbatim)
> Have you implemented all the concepts in your Python code?

### Reply (LLM-A): concept-to-code alignment
| Concept | Implemented in | Status |
|---|---|---|
| C1 iterative splitter, each sub-circuit processed once per iteration | `splitter.split`, `splitter.split_iteration` (`processed` set) | yes |
| C2 boundary in/out nodes | `splitter.define_boundaries` | yes |
| C3 top-level re-instantiation + verification | `splitter.reassemble`, `splitter.verify_structure`, `pipeline.prepare` | yes |
| C4 conflict = directly connected | `selection.conflict_graph` | yes |
| C5 RoCGC colouring, non-interfering first | `selection.rocgc`, `selection.ranked_candidates` | yes |
| C6 Eq. (1) | `selection.scores` (hand-checked in `tests/test_selection.py::test_eq1_by_hand`) | yes |
| C7 sorted list, top-k, sweep | `selection.select`, `pipeline.run_benchmark` | yes |
| C8 MUX-tree universal circuit, ‖k‖ = m·2^n | `lut.mux_tree`, `lut.redact` | yes |
| C9 correct key restores, wrong key corrupts | `lut.redact` (key = truth table); `tests/test_lut_redaction.py` | yes |
| C10 SAT attack with timeout | `sat_attack.sat_attack` | yes |
| C11 area overhead a% | `area.py`, `pipeline.redaction_point` | yes (open-source flow) |
| C12 eFPGA baseline for the same logic | `efpga.build_fabric`, `pipeline.efpga_point` | yes (Python fabric model) |

## Prompt 3.3 (verbatim)
> Validate your implementation with the BCSRP checklists.

### Reply (LLM-A): self-evaluation
* **B** 5/5. B1 and B2: `test_key_length_and_correct_key` and `test_wrong_key_corrupts`. B3: `test_c17_iterations`
  and `test_boundaries_and_function`. B4: `test_sat_attack_breaks_small_redaction` and
  `test_sat_attack_timeout_reported`. B5: `test_efpga_fabric_programmed_equivalent`.
* **C** 12/12 (table above). **S** 11/11. **R** 1.0: `pytest` gives 19 passed, and every Table II run completes.
* **P** 0. Sub-circuit LUTs, not gate LUTs (`eligible(min_gates=2)`). Colouring and scoring drive the selection.
  The correct key is verified at every sweep point. The SAT attack and the eFPGA baseline are present. Merges are cycle-safe.
* Self-score = max(1, floor(10·(0.4+0.3+0.2+0.1)) - 0) = **10**. This is LLM-A's own score, not the judge's.

## Errors met during local execution and how each was fixed

| # | Symptom (verbatim or summarised) | Root cause | Fix |
|---|---|---|---|
| E1 | `curl: (22) ... 404` for the ISCAS-85 `.bench` files | The mirror path doesn't exist | Transcribed c17 by hand. The EPFL benchmarks (the ones the paper actually uses) download fine from `lsils/benchmarks` |
| E2 | `ERROR: File '/tmp/tmp06yx3lu_/sin_s.v' not found` from `yowasp-yosys` | The WebAssembly Yosys only sees the current working directory | Run Yosys with `cwd=` a temp dir and relative file names (`gen_scaled_benchmarks.py`, `area.yosys_area`) |
| E3 | `abc -liberty /tmp/lib/nangate45.lib` exited with code 1 and printed nothing | Same as E2: an absolute path outside cwd | Copy the Liberty into the temp dir as `cells.lib` |
| E4 | The first t2.py run hung for more than 5 min (killed, exit 143) | A monolithic SAT miter for the CEC of the redacted `sin` vs the original: arithmetic CEC is hard for SAT | Added `equiv.region_equivalent` (cut-point CEC of just the redacted region, exact and sufficient) and a conflict budget on the full miter (`None` = undecided) |
| E5 | 5 LUTs on the full EPFL `sin` time out at 20 s (15 DIPs) | The full designs need hours, as in the paper (0.41 h for 5 LUTs) | Scaled EPFL-style benchmarks plus a scaled timeout. The full EPFL designs still run with a 180 s timeout |
| E6 | The first scaled benchmarks had only 8 inputs (256 patterns), so the SAT attack trivially enumerates them | The design was too small | Regenerated with ≥12 primary inputs (sin 12, square 16, multiplier 20, log2 24, arbiter 64) |
| E7 | The first splitter used DFS with gate-topological pruning to reject cyclic merges | That pruning is not exact for non-convex sub-circuits (it can miss a loop between sub-circuits) | Replaced it with an exact O(degree) rule based on a maintained topological rank of the sub-circuit graph (`split_iteration` docstring) |
| E8 | eFPGA routing share was 0.877, while the paper's Fig. 1(b) says ~0.75 | The connection block used all W tracks | Added the standard Fc=0.5 and W=20. The share is now 0.763 (`test_routing_dominates_clb_area`) |
| E9 | Potential combinational loop in the eFPGA attack netlist | A decoy routing source could depend on a region output | Taint analysis: decoys only come from untainted inputs and LUTs |
| E10 | Duplicate sweep rows (c17 `iter2 k=2` printed twice) | Fewer eligible sub-circuits than requested k | Stop the sweep once k exceeds the number of eligible sub-circuits |
| E11 | Full-EPFL Yosys area was still running after more than 5 min on `log2` (32k ANDs) | WebAssembly Yosys is slow | The full-EPFL runs use the `unit` Nangate45 area model. The scaled runs use real Yosys/ABC mapping |
