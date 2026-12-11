# Round 2, message 3: compare explanations (LLM-B, fresh chat)

**Reply (verbatim):**

Task 3: my Task 1 description compared with LLM-A's
The two descriptions describe the same scheme. Most differences are details the code fills in or interprets differently, and several of LLM-A's claims (mostly the expected findings and the rationale) have no support in the code or logs.

Where they agree

1. Scheme. Fine-grained redaction: sub-circuits are replaced by MUX-tree LUTs (universal circuits), and coarse-grained eFPGA redaction is the comparison baseline. Code: `lut.mux_tree`, `lut.redact`, `pipeline.efpga_point`.
2. Key. The LUT configuration bits are the key. The correct key is the truth table (`lut.redact`).
3. Key storage. The key is assumed to live in tamper-proof memory and be programmed after fabrication. This appears only as a docstring in `area.py`; in the code it means key bits stay free primary inputs.
4. Routing share. About 75% of a CLB is routing (`efpga.fabric_area`, `test_routing_share_of_clb_area`).
5. iter0. The split starts at iter0 with one gate per sub-circuit (`splitter.iter0`).
6. Merging. Each iteration merges a sub-circuit with an adjacent, still unprocessed one, and each sub-circuit is processed at most once per iteration (`splitter.split_iteration`).
7. O(n) claim. Both state O(n) per iteration (the `split_iteration` docstring).
8. Ports. Boundary nodes become input and output ports (`splitter.define_boundaries`).
9. Granularity. Sub-circuits go from fine to coarse, with iterN as the whole IP (`splitter.split`).
10. Split verification. A top-level netlist instantiates the sub-circuits, and the split is checked structurally and functionally (`reassemble`, `verify_structure`, `pipeline.prepare`).
11. Conflict. Two sub-circuits conflict when they are directly connected; the conflict graph is properly colored (`selection.conflict_graph`, `rocgc`).
12. Preference. Non-interfering sub-circuits are preferred (`ranked_candidates`: largest colour class first).
13. Score. It has a circuit-level term weighted by `w_ckt` and a node-level term weighted by `1 − w_ckt` (`selection.scores`).
14. Key length. One LUT per output gives m·2ⁿ key bits (`lut.redact`).
15. Correct bitstream. It is produced alongside the redacted netlist (`Redacted.key`).
16. Attack. Oracle-guided SAT attack with a timeout (`sat_attack.sat_attack`).
17. Benchmarks. The five EPFL circuits are present: `benchmarks/epfl`, `test_epfl_aiger_headers`, `run_all.sh`.
18. Sweep. LUT counts from 5 to 150 at iter1 and iter2. These are the `Config` defaults `ks=[5,25,30,35,60,90,150]`, `iterations=[1,2]`.
19. Metrics. Area overhead, key size and attack time are reported (`pipeline.redaction_point`).
20. eFPGA comparison. An eFPGA of the same logic, reporting area, bitstream size and SAT time (`pipeline.efpga_point`).
21. Findings supported by the logs:
   * SAT time grows with the number of LUTs (`fig6_arbiter_s.log`, iter1).
   * iter2 reaches the timeout at fewer or equal LUTs with more area: fewer LUTs for square_s, multiplier_s, arbiter_s and EPFL multiplier; the same number for sin_s, log2_s and most EPFL rows.
   * eFPGA costs far more area (every row).

Where they differ

1. What iter0 contains. LLM-A puts every gate in its own sub-circuit. The code makes one logic gate per sub-circuit and absorbs NOT/BUF gates into their driver or consumer (`iter0`, `absorb_inverters=True`).
2. "Minimum connection category". LLM-A uses the paper's term. The code admits it is undefined and implements it as the merge with the fewest merged ports, restricted to merges that keep the sub-circuit graph acyclic, with ties broken by size and then id (`split_iteration`, `merge_rank`, `_merged_ports`). LLM-A doesn't mention the acyclicity constraint.
3. O(n). LLM-A states it as fact. In the code, `_merged_ports` costs O(|a|+|b|) for each candidate, so it is not strictly O(n).
4. Where "fine" starts. LLM-A says the iterations go "from fine (iter1)". In the code the finest level is iter0, and the splitter can stop before a single sub-circuit if no merge is possible (`split` breaks when the count stops changing).
5. What n means. LLM-A sizes the LUT by the sub-circuit's inputs. In the code, n is the support after NOT/BUF chains are traced back, so x and ¬x share one select (`lut.lut_support`). n can therefore be smaller than the number of input ports.
6. Eligibility. The code only redacts sub-circuits with at least 2 logic gates and at most 8 support inputs (`selection.eligible`). LLM-A has no such filter.
7. How coloring and score combine. LLM-A doesn't say. The code visits colour classes by size, sorts by score inside each class, and takes the top k. Only the first class is guaranteed non-adjacent.
8. What happens after redaction. LLM-A says the reassembled top-level netlist goes through the normal ASIC flow. In the code, `redact` edits a flat copy; `reassemble` is used only to verify the split; and the redacted netlist goes only through Yosys/ABC to get an area number (`area.yosys_area`). There is no layout or timing step.
9. Sweep range in practice. LLM-A sweeps 5 to 150. The code stops at the first timeout (`stop_at_timeout`), so no logged run goes past k = 60 except the no-stop Fig. 6 sweep, which reaches 90. The EPFL runs time out at k = 5 in 7 of 10 iteration rows.
10. Benchmarks used. LLM-A says EPFL. The code mostly reports on downsized stand-ins (`gen_scaled_benchmarks.py`) with a 120 s timeout. The EPFL runs use the cell-count area model with a 180 s timeout.
11. The eFPGA itself. LLM-A implies a real eFPGA build. The code uses an analytic fabric model plus a simplified attack netlist with 8:1 routing muxes and no switch boxes (`efpga.build_fabric`, `_attack_netlist`). The attacked key is far smaller than the bitstream.
12. The 75% routing share. LLM-A states it as a property of eFPGAs. In the code it is a calibration target for W and Fc, not a result (comment in `test_routing_share_of_clb_area`).
13. Negative area overhead. LLM-A expects it for few LUTs. The logs never show it: the smallest value is +0.28% (EPFL multiplier, iter1, k = 5).

LLM-A claims I cannot find in the code

1. That preferring non-interfering sub-circuits makes the attacker "face each LUT on its own". The code gives no rationale, and the ablation suggests the opposite: score-only selection, with more adjacent pairs, timed out or took longer on all three circuits (`ablation_selection.log`).
2. That the reassembled netlist goes through the normal ASIC flow.
3. That the area overhead can be negative with few LUTs. No code path or log entry shows it.
4. That tamper-proof memory is used. It exists only as a docstring assumption and is never modelled, apart from the optional one-latch-per-key-bit "keystore" figure.
5. That "minimum connection category" has a defined meaning. The code says it is undefined.
6. That iterN is always reached as the whole IP. The code doesn't guarantee it.

Verdict: SIMILAR
