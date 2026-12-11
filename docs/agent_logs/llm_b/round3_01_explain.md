# Round 3, message 1: explain the code (LLM-B = Claude Opus, code only, fresh chat)

**Prompt sent:** Message 1 of `judge/JUDGE_PROMPTS.md`, with `judge/round3/code_bundle.md` attached.

**Reply (verbatim, as pasted back by the user on 2026-12-11 15:22 UTC):**

LLM-B judge report, Task 1: what this code implements

Everything below comes from the code and logs in code_bundle_round3.md. I did not look at the paper.

(a) Overview

The project builds a LUT-based IP redaction scheme. It works on a combinational gate-level netlist and goes through these steps:

Partition. The netlist is split into sub-circuits by iterative pairwise merging. Each iteration ("iter") is coarser than the one before.
Select. At a chosen iteration, it picks k sub-circuits. The ranking comes from a greedy graph colouring of the "sub-circuits that touch each other" graph, plus a connectivity score.
Replace. Each output port of each selected sub-circuit becomes a MUX-tree LUT. The select lines are the sub-circuit's input nets, and the leaves are new key inputs.
Key. The key (the "bitstream") is the concatenation of the truth tables of the removed logic.
Evaluate.
Security is tested with a built-in oracle-guided SAT attack (Subramanyan-style DIP loop).
Area overhead comes from Yosys/ABC on Nangate45, or from a pure-Python cell-area model.
As a baseline, the same logic is redacted with an analytic island-style eFPGA model. That model also produces a programmable netlist that the same SAT attack runs on.
(b) Pipeline stages, in order
#	Stage	Implementing code
1	Load netlist	backends.load_benchmark → io.read_aiger (EPFL .aig/.aag) / io.read_bench; io.collapse_buffers
2	Gate-level split (iter0)	splitter.iter0: one logic gate per sub-circuit, with NOT/BUF absorbed into the driver (or into the only consumer of an inverted PI)
3	Iterative merging (iter1…N)	splitter.split → split_iteration (pairwise merge of unprocessed neighbours; acyclicity via _quotient_rank + merge_rank; partner chosen by _merged_ports), then define_boundaries
4	Split verification	pipeline.prepare → verify_structure, reassemble, reassembly_isomorphic, equiv.sim_equivalent
5	Candidate selection	selection.select → ranked_candidates (conflict_graph, rocgc = nx.greedy_color(DSATUR), scores (Eq. 1), eligible)
6	Redaction	lut.redact → lut_support (traces NOT/BUF), truth_table, mux_tree
7	Correct-key check	sat_attack.apply_key + equiv.region_equivalent (cut-point SAT miter) + sim_equivalent
8	Area	backends.get_area → area.yosys_area / unit_area / command_area; keystore variant in pipeline.redaction_point
9	SAT attack	backends.ATTACKS["pysat"] → sat_attack.sat_attack (uses cnf.encode, cnf.encode_simplified); recovered key checked by equiv.keys_equivalent
10	Addressable-key estimate	lut.effective_key_bits
11	eFPGA baseline	pipeline.efpga_point → efpga.build_fabric (pack_luts, fabric_area, _attack_netlist, generate_bitstream), then program_from_bitstream
12	k-sweep driver	pipeline.run_benchmark: loops over iterations and ks, stops at the first timeout (stop_at_timeout), then runs one eFPGA point at the last k
13	Reporting	scripts/make_tables.py (summary, table, growth_fit, ablation_md, fig6)
(c) Key formation and key length
Where the key comes from (lut.redact): for each selected sub-circuit and each output port o, the code computes truth_table over the LUT support. The table index is Σ sᵢ·2ⁱ, with selects[0] as the LSB.
Each table entry becomes a fresh key input keyinput<N>.
Numbering is sequential, one LUT after another, in truth-table order.
mux_tree builds 2ⁿ−1 MUX2 cells with these keys as leaves.
Support (lut.lut_support): this is the list of input ports after tracing back through NOT/BUF chains. It only traces when the inverter sits in a sub-circuit that contains nothing but NOT/BUF gates. In that case x and NOT x collapse to one select line and the inversion is folded into the table.
Length formula: key_bits = Σ_selected m · 2ⁿ, where n = |support| and m = the number of output ports that get their own LUT.
The bound is n ≤ max_inputs = 8 (enforced in selection.eligible). So one output can need up to 256 bits.
With fold_outputs=True, an output whose table equals another output's table (or its complement) becomes a BUF/NOT and gets no key. The default is False, and every logged run uses the default.
pipeline.redaction_point still records a key_bits_folded field.
Addressable bits (effective_key_bits): a lower bound on how many LUT entries are actually reachable. It simulates 2¹⁴ random primary-input patterns and counts the distinct select combinations seen.
eFPGA key: the full bitstream (efpga.fabric_area → bits_clb, bits_io). It is much larger than the key the eFPGA attack netlist actually exposes (attack_key_bits; see (f)).
(d) How sub-circuits are chosen
Eligibility (selection.eligible): a sub-circuit needs at least 2 logic gates (NOT/BUF don't count), at least 1 output, and a support of 1 to 8 inputs.
Conflict graph (conflict_graph): there is an edge between two sub-circuits when any gate-level net connects them, in either direction.
Colouring (rocgc): networkx.greedy_color with DSATUR. This is a heuristic colouring, not an optimal one.
Score (scores, Eq. 1): size·w·deg/n + (1−w)·deg/n·Σ conn_i/size_i, with w = 0.5. Here size counts NOT/BUF gates too.
Ranking (ranked_candidates, strategy rocgc): colour classes are ordered by how many eligible members they have, largest first. Inside a class, members are sorted by descending score. select then takes the first k.
The picks are only pairwise non-adjacent while k ≤ the size of the first class. After that, adjacent sub-circuits are allowed. The logs record this as adjacent_pairs_selected, but nothing enforces non-adjacency.
score and random exist only as ablation options.
(e) How security and overhead are evaluated

Security

sat_attack.sat_attack runs an exact oracle-guided SAT attack:
The key-independent logic is shared; only the key cone is duplicated.
Each DIP is constant-propagated through encode_simplified.
A wall-clock timer interrupts the solver (Glucose 4).
The output is broken or timeout, together with the time and the DIP count.
A recovered key is verified two ways: by random simulation against the original, and with the formal keys_equivalent miter against the correct key.
The headline security metric is the number of sub-circuits (k) at which the attack first times out, using a 120 s budget (scaled designs) or 180 s (full EPFL).
The eFPGA netlist is attacked the same way.

Overhead (area only)

area_overhead_pct: Yosys/ABC area on Nangate45 (scaled designs), or unit_area (full EPFL). Key bits are treated as free primary inputs.
area_overhead_unit_pct: the cell-sum model.
area_overhead_keystore_pct: adds one latch (2.66 µm²) per key bit.
eFPGA overhead: base − region_area + fabric_area, reported for both the IO-bound and the logic-bound grid.

Correctness

Correct-key equivalence for every point.
Split/re-assembly isomorphism for every iteration.
For the eFPGA, programming the fabric from its own emitted bitstream must give the same function.

Delay, power, removal, structural and ML attacks, and approximate SAT variants are not evaluated anywhere in the code.

(f) Incomplete, wrong or suspicious
Conclusions the logs do not support
The selection ablation does not show that RoCGC helps; at equal key budget it is often the weakest. Data from ablation_selection.log (a longer attack time means more resistant):
arbiter_s: RoCGC ≈ 4.8 s vs score-only ≈ 27 s vs random ≈ 3.8–5.6 s. RoCGC is about 5× easier to break than score-only.
square_s: RoCGC is broken at about 116 s (just under the 120 s timeout). Score-only times out on both runs.
multiplier_s: RoCGC is 4.9 s vs score-only 3.7 s. Random seed 1 times out.
The "repeats" of rocgc and score re-time one identical deterministic instance: the DIP counts are identical (57/57, 463/463). So each strategy is really one sample, compared against 4 random seeds. Nothing here supports the claim that non-interfering selection improves SAT resilience.
The "LUTs at first TO" metric is mostly censored. In 7 of the 10 full-EPFL summary rows (table2_epfl_*.log), the attack already times out at k = 5, the smallest value tested. The real threshold is ≤ 5 and unknown, but make_tables.summary prints a bare "5". The sweep grid (5, 25, 30, 35, 60, …) is also coarse, so the scaled-set thresholds are only bracketed.
The timeouts measure the solver, not security.
The budgets are 120–180 s.
Several full-EPFL timeouts come after very few DIPs (sin iter1: 19 DIPs on an 80-bit key; log2 iter1: 16 DIPs). The time goes into hard SAT calls through arithmetic logic, not into a large key space.
The code comments say this, but the summary table still lists these as security results.
The two area models disagree by up to ~4×, and not in a consistent direction.
arbiter_s k=5: 42.4 % (Yosys) vs 11.55 % (unit).
log2_s iter1 k=60: 581.8 % vs 208.9 %.
multiplier_s iter2 k=5: 54.5 % (Yosys) vs 113.7 % (unit), so here unit is larger.
unit_area costs the raw AIG, including every inverter as an INV cell, without technology mapping. That gives a larger base (arbiter_s: 1234.8 vs 502.5 µm²), which pushes overheads down.
The full-EPFL rows (unit model) and the scaled rows (Yosys) sit in the same summary table.
The eFPGA vs LUT comparison is uneven.
The eFPGA percentage includes configuration storage, while the headline LUT percentage does not. The keystore column fixes this, but it is not the headline.
The eFPGA side subtracts a region area from Yosys (synthesised on its own, so cross-boundary optimisation is lost) and adds an analytic sum of Nangate cell areas.
The 75 % routing share is calibrated, not derived; test_routing_share_of_clb_area says so.
The eFPGA security result comes from a reduced model, not the fabric. efpga._attack_netlist gives each LUT pin an 8:1 routing mux (3 key bits). Decoys are only fabric inputs or earlier LUTs. Switch-box bits are all zero and not attacked. As a result, the attacked key is a small fraction of the bitstream (sin iter1: 310 of 1856 bits; arbiter_s: 6053 of 61056). program_from_bitstream checks that the encoding is consistent; it does not show that the fabric is as hard to attack as the bitstream size implies.
Key-length inflation
‖k‖ overstates the secret.
Inverter tracing in lut_support is deliberately limited to inverter-only sub-circuits. In iter0, absorb_inverters puts most AIG inverters inside logic sub-circuits, so a sub-circuit that reads both x and x_inv still gets two select lines, and part of its LUT can never be addressed.
effective_key_bits shows how much of the key is reachable: sometimes 30–60 % (multiplier_s iter2: 276 of 736; arbiter_s iter2 k=90: 1758 of 6264). That figure is itself only a random-simulation lower bound.
All runs use fold_outputs=False, so the reported ‖k‖ also counts LUTs whose tables are exact copies or complements of another LUT (redundant_outputs, up to 37 per point).
Labelling and reporting bugs
"k LUTs" is the wrong name. k counts sub-circuits, and each one emits one LUT per output port. This affects make_tables.table ("5 LUTs"), fig6 (x-axis "(LUTs)") and summary ("LUTs at first TO").
Duplicate, indistinguishable rows in growth_fit. make_tables.__main__ merges the fits from the Yosys table2 run and the unit-area fig6 run, which produces two "arbiter_s | 1" rows in the growth table with no label to tell them apart. Separately, the log2_s fits use 4 points each, so R² = 1.00 tells you very little.
Timing contention. Table II timings come from 4 parallel processes on 4 vCPUs (run_all.sh). The same arbiter_s instance takes 5.22 s in one log and 4.8 s in another, and some sweeps are not monotone (log2_s iter2: k=30 at 6.88 s is faster than k=25 at 7.29 s).
Possible code issues (edge cases)
Key extraction can fail after an interrupt. In sat_attack, the timer's s.interrupt() can fire between the final UNSAT call and timer.cancel(). The extraction call s.solve_limited() that follows is made without clearing the interrupt, so it may return None. The attack would then be reported as broken with key_correct=None. Rare, but not handled.
The redacted netlist reveals its own structure. In lut.redact/mux_tree, MUX nets are named lut{sid}_{o}_m…. LUT outputs keep their original net names, and key inputs are numbered in contiguous per-LUT, truth-table order. This exposes sub-circuit boundaries and the key layout to a structural attacker. There is no renaming or obfuscation step.
Selection details that differ from what the docstrings imply.
scores uses s.size, which includes NOT/BUF gates.
rocgc colours all sub-circuits, but ranks colour classes only by their eligible members.
Non-adjacency is not guaranteed beyond the first colour class (see (d)).
Limits of efpga.pack_luts. It raises an error for any gate with more than K = 4 fan-ins, so .bench designs with wide gates cannot run through the eFPGA path. EPFL AIGs are 2-input, so the logged runs are unaffected.
Missing entirely
Hooks that were never exercised. OpenFPGA (backends._openfpga), the external attack (_command_attack) and commercial synthesis (command_area) are tested only with fake scripts (tests/test_backends.py). No log comes from a real run of any of them.
No full-scale security results. The scaled benchmarks come from gen_scaled_benchmarks.py and are different, much smaller circuits (for example, sin_s is x − x³/6). Most of the meaningful SAT curves come from them. On the real EPFL designs, the attack almost never finishes, so the code produces no security results there.
Metrics not evaluated at all: delay and power overhead, output corruption (only spot-checked in test_wrong_key_corrupts), and resistance to removal, structural, AppSAT or ML attacks.
What is solid
The SAT attack is a correct, exact formulation, and every recovered key is formally checked.
Correct-key equivalence is proven at the cut for every point.
The split/re-assembly check is a real structural proof.
The eFPGA bitstream round-trips through program_from_bitstream.
The bitstream arithmetic is consistent: for a 2×2 grid, 4 × 416 + 192 = 1856 bits, which matches the logs.
The logged keystore percentages check out by hand (e.g. sin_s 8.66 %).
All 32 tests are accounted for in pytest.log.

The machinery is sound. The weak points are the interpretation layer: censored thresholds, key lengths that include unaddressable and duplicate bits, area models that disagree, and an ablation that does not support the selection method.
