# Round 1, message 3: compare explanations (LLM-B)

**Prompt sent:** Message 3 (Task 3 wording plus LLM-A's overview from `01_forethought.md`, Prompt 1.1).

**Reply (verbatim):**

Task 3: Comparing LLM-A's description with the code
Where they agree (each checked against the code)

1. Fine-grained vs. coarse-grained. Both contrast LUT redaction of sub-circuits with whole-region eFPGA redaction. This is in `pipeline.redaction_point` vs. `pipeline.efpga_point`.
2. MUX-tree universal circuit. The LUTs are MUX trees, and the configuration bits are the key (`lut.mux_tree`, `lut.redact`).
3. Key storage. The key lives in tamper-proof memory and is programmed after fabrication. The code only states this, in the `area.py` docstring, by keeping key bits as primary inputs.
4. Splitter, start and end. iter0 has one gate per sub-circuit, and iterN is the whole IP (`splitter.iter0`, `splitter.split`).
5. Splitter, merging. Each iteration merges a sub-circuit with an adjacent one of minimum connection category. Each sub-circuit is processed at most once, so an iteration is O(n) (`splitter.split_iteration` and the `processed` set).
6. Splitter, ports. Boundary nets with fan-in or fan-out in another sub-circuit become input or output ports (`splitter.define_boundaries`).
7. Split verification. A top-level netlist instantiates the sub-circuits and is checked structurally and functionally (`splitter.reassemble`, `verify_structure`, `pipeline.prepare`).
8. Conflict definition. Two sub-circuits conflict when they are directly connected (`selection.conflict_graph`).
9. Colouring. A proper colouring gives connected sub-circuits different colours, and non-interfering ones are preferred (`selection.rocgc`, `ranked_candidates`).
10. Score. It mixes a sub-circuit-level connection term weighted by w_ckt and a node-level term weighted by 1−w_ckt (`selection.scores`).
11. Key length. n inputs and m outputs give m LUTs with n inputs each, so m·2ⁿ key bits. The correct bitstream is produced too (`lut.redact`, `Redacted.key`).
12. Routing share. About 75 % of CLB area is routing (`efpga.fabric_area`; `test_routing_dominates_clb_area` checks 0.7–0.8).
13. Attack. Oracle-guided SAT attack with a timeout (`sat_attack.sat_attack`).
14. Sweep. k is swept over 5…150 at iter1 and iter2 (`Config.ks = [5,25,30,35,60,90,150]`, `iterations=[1,2]`), reporting area overhead, key bits and attack time.
15. eFPGA comparison. The eFPGA covers the same redacted logic and reports area, bitstream size and SAT time (`efpga_point(..., last["sids"])`).
16. Benchmark names. sin, square, multiplier, log2 and arbiter appear in the code (`test_epfl_aiger_headers`, `gen_scaled_benchmarks.GENS`).

Where they differ

1. "Minimum connection category." LLM-A treats this as given. The code interprets it: the chosen neighbour is the one with the fewest ports in the merged sub-circuit, ties broken by gate count and then id. It also adds an acyclicity constraint that LLM-A doesn't mention, a conservative rank test that rejects some merges (`merge_rank`). The docstring says this interpretation is the author's own.
2. Merges are strictly pairwise in the code. At iteration j a sub-circuit has at most 2ʲ gates (`test_each_subcircuit_processed_once`). LLM-A doesn't state this.
3. "Fine (iter1)." The code's finest level is iter0. iter1 is only the finest level used for redaction, because `eligible` has `min_gates=2`.
4. Selection details LLM-A leaves out:
   * the eligibility filter: 1–8 inputs and at least 2 gates (`selection.eligible`)
   * the order in which colour classes are visited: largest first, then by score within a class
   * that non-adjacency is guaranteed only for the first |largest class| picks
5. Score formula. In the code, the w_ckt term is also multiplied by the sub-circuit's gate count: `s.size * w_ckt * sc / n`. LLM-A calls it only a "circuit-level connection term".
6. Where the reassembled netlist goes.
   * LLM-A: it goes through the normal ASIC flow.
   * Code: `reassemble` is used only to verify the split. `lut.redact` edits a flat copy, and the "ASIC flow" is Yosys+ABC area estimation only: no place-and-route, timing or power.
7. The eFPGA baseline. In the code it is an analytic Python model, not a real fabric generator (`efpga.build_fabric`; OpenFPGA is only an optional hook in `backends._openfpga`). It is attacked through a simplified netlist with 8:1 routing muxes (`_attack_netlist`), not through the reported bitstream.
8. Benchmarks actually run.
   * LLM-A says EPFL.
   * Most of the logged sweep runs on scaled-down stand-ins: sin_s, square_s, arbiter_s.
   * The EPFL runs in the log are partial: square is a header line only, multiplier and log2 are absent.
9. Timeout length. LLM-A says "a timeout". The code uses 60 s by default, and the logs show 120–180 s.
10. Stopping rule. The code also stops the k sweep at the first timeout (`stop_at_timeout`), which LLM-A doesn't mention.
11. Correct-key check. The code checks that the correct key restores the function, using cut-point SAT plus random simulation (`redaction_point`). LLM-A doesn't mention this.
12. Extras in the code only.
   * The selection ablation (score and random strategies)
   * Verifying the key the attack recovers (`check_key`)
   * Pluggable back-ends for area, the eFPGA and the attack
13. Expected vs. logged findings:
   * "SAT time grows with the number of redactions": supported by `fig6_arbiter_s.log`.
   * "iter2 reaches the timeout with fewer LUTs but more area":
      * arbiter_s supports it: k=20 at 127 % for iter2 vs. k=75 at 87 % for iter1.
      * sin_s ties: both iterations time out at k=25.
      * EPFL sin ties: both time out at k=5.
      * The other benchmarks have no data.
   * "eFPGA costs far more area": this holds, but it partly comes from the IO-bound fabric sizing and the asymmetric storage accounting described in Task 1.

Claims in LLM-A's description I cannot find in the code

1. "With few LUTs the area overhead can be negative." The code doesn't prevent negative values, but every logged overhead is positive (minimum 0.26 %).
2. "An attacker has to face each LUT on its own." No code enforces or measures this beyond the diagnostic count `adjacent_pairs_selected`, which also has the stale-cache bug from Task 1.
3. "Programmed after fabrication" and "stored in tamper-proof memory." These appear only as a docstring statement. No code models the memory or its cost.
4. "Goes through the normal ASIC flow." Not implemented beyond synthesis for area.
5. An evaluation "on the EPFL benchmarks." The code supports it, but the logs don't contain a complete EPFL sweep.
6. The physical meaning of "connection category." Neither the code nor LLM-A defines it, and the code's port-count interpretation is the author's own.

Verdict: SIMILAR. The scheme matches stage by stage (splitter, conflict colouring and scoring, MUX-tree LUTs with m·2ⁿ key bits, SAT attack and eFPGA comparison). The differences are interpretation choices, details LLM-A leaves out, and claims the evaluation doesn't support.

**Verdict: SIMILAR.**
