# Round 1, message 1: explain the code (LLM-B, code only)

**Prompt sent:** Message 1 of `judge/JUDGE_PROMPTS.md`, with `judge/round1/code_bundle.md` attached.

**Reply (verbatim, as pasted back by the user on 2026-12-11 03:52 UTC):**

I'll check the arithmetic in the logs against the code's area formulas before writing the verdict.

LLM-B judgment: EvoLUTe reproduction (code + logs only)
(a) Overview

The package (evolute/__init__.py names it a reproduction of "EvoLUTe, Guo et al., DATE 2023") does fine-grained IP redaction of combinational netlists using lookup tables (LUTs). It works in five steps:

It splits the gate-level netlist into progressively coarser, acyclic sub-circuits by merging neighbouring pieces in pairs (splitter.split).
It ranks the candidate sub-circuits with a graph colouring of their conflict graph plus a weighted connectivity score (selection.ranked_candidates).
It replaces each chosen sub-circuit with one MUX-tree "universal" LUT per output port. The LUT's truth-table entries become key inputs (lut.redact).
It checks that the correct key restores the original function, and measures area overhead (Yosys/ABC on Nangate45 or an analytic model).
It runs an oracle-guided SAT attack under a timeout (sat_attack.sat_attack), and compares against a coarse eFPGA redaction of the same logic using a Python fabric model (efpga.build_fabric).
(b) Pipeline stages, in order
#	Stage	Functions
1	Load netlist (.bench / AIGER)	io.read_bench, io.read_aiger, io.collapse_buffers, backends.load_benchmark
2	Split into sub-circuits: iter0 is one gate per sub-circuit; iter j does pairwise merges	splitter.iter0, split_iteration, _quotient_rank, _merged_ports, define_boundaries, split
3	Check the split	splitter.verify_structure, splitter.reassemble + equiv.sim_equivalent (in pipeline.prepare)
4	Select sub-circuits	selection.conflict_graph, rocgc, node_connections, scores, eligible, ranked_candidates, select
5	Redact into LUTs	lut.truth_table, lut.mux_tree, lut.redact
6	Check the correct key	sat_attack.apply_key, equiv.region_equivalent + sim_equivalent (in pipeline.redaction_point)
7	Area	area.yosys_area / unit_area / command_area via backends.get_area
8	SAT attack	sat_attack.sat_attack (via backends._pysat_attack), cnf.encode, cnf.gate_clauses
9	eFPGA baseline	efpga.region_ports, pack_luts, fabric_area, build_fabric, _attack_netlist; driven by pipeline.efpga_point
10	Sweep and report	pipeline.run_benchmark (sweeps k, stops at the first timeout), scripts/make_tables.py, scripts/ablation_selection.py
(c) Key formation and length
Formation (lut.redact). For each selected sub-circuit and each output port o, truth_table evaluates the cone exhaustively over sub.inputs. Entry p is the output when input i equals bit i of p (netlist.exhaustive_words). Each entry becomes a fresh key input keyinput<kid> whose correct value is that truth-table bit.
MUX tree. mux_tree builds 2ⁿ−1 MUX2 cells. The leaves are the keys and the select lines are sub.inputs, with selects[0] as the least significant bit, so the index convention matches truth_table. test_mux_tree_is_universal checks this for n ≤ 3.
Length. |k| = Σ over selected sub-circuits of m·2ⁿ, where m = len(sub.outputs) and n = len(sub.inputs). This is stated in the docstring and stored per LUT as key_bits = len(outputs) << len(inputs). test_key_length_and_correct_key checks the sum. n is capped by max_inputs=8 in selection.eligible.
Storage. The key is a dict {name: bit}. The CLI writes it as a bit string in circuit.key_inputs order (__main__.main, redact branch).
(d) How sub-circuits are chosen
Eligibility (selection.eligible): a sub-circuit needs 1 ≤ inputs ≤ max_inputs, at least min_gates=2 gates, and at least one output. At iter1 this means only 2-gate sub-circuits qualify.
Conflict graph (conflict_graph): an edge joins two sub-circuits that have any direct gate-level connection, in either direction.
Colouring (rocgc): nx.greedy_color(strategy="DSATUR"), with an assertion that the colouring is proper.
Score (scores, "Eq. 1"): size·w·sc/n + (1−w)·sc/n·Σ_i conn_i/size_i. test_eq1_by_hand checks it on a toy circuit.
Ranking (ranked_candidates, strategy rocgc): colour classes, restricted to eligible sub-circuits, are visited from largest to smallest, and members are sorted by score within each class. select takes the first k. Only the first |largest class| picks are guaranteed pairwise non-adjacent, and the docstring says so. Two ablation strategies, score and random, are also provided.
(e) How security and overhead are evaluated
Correctness. redaction_point cuts the circuit at the region inputs and checks region outputs with a formal SAT miter (region_equivalent), plus 2048 random patterns on the whole circuit. The cut-point argument is sound because redaction only touches region gates.
Security. Only the oracle-guided SAT attack is used (sat_attack.sat_attack).
The miter shares the key-independent logic and duplicates only the key cone.
For each distinguishing input pattern (DIP), key-independent nets are constant-propagated by simulation.
On UNSAT, the attack extracts a key and checks it with check_key, which uses a 50k-conflict budget and can return None.
A timeout is a threading.Timer that calls s.interrupt(), plus a check after each iteration.
I read through the CNF encodings in cnf.gate_clauses (AND/OR/XOR chain/MUX/constants) and the DIP loop. Both are correct.
Overhead. The default is Yosys+ABC area on Nangate45 (area.yosys_area), with key bits kept as primary inputs. area_overhead_pct is measured against the area of the synthesized original. The eFPGA area is base − region_area + fabric_area(...).
Recomputation. I recomputed all five eFPGA log lines from efpga.fabric_area. Bitstream bits and area match exactly: 1792, 6912, 3936, 10720 and 51040 bits, with grid s = 2, 4, 3, 5, 11. So the logged eFPGA numbers do come from this code.
(f) Incomplete, wrong or suspicious
Evaluation validity (most serious)
The timeouts are minutes, not hours, so "timeout" is not evidence of resilience.
EPFL runs use about 180 s and scaled runs about 120 s (log t= values). Config.timeout defaults to 60 s, and the code comment itself says "(paper: 24 h)".
run_benchmark stops the k sweep at the first timeout (stop_at_timeout=True), so "LUTs at first TO" in make_tables.summary depends directly on the time budget.
fig6_arbiter_s.log shows attack time rising smoothly up to k=60 (65 s, broken). The timeout at k=75 is the 120 s wall, not a qualitative change.
The EPFL sin timeout at k=5 with 44 key bits points to attack or solver cost, not LUT strength.
sat_attack encodes the entire transitive fan-out of the keys (key_cone), which for sin is deep arithmetic logic. Each DIP adds two copies of it, built in Python.
The log prints no attack iteration count, so we cannot tell whether even one DIP was found.
The sweep stops at k=5 for both iterations, which makes the sin row look like "5 LUTs suffice". That reading is not supported.
The eFPGA baseline is limited by IO, and it is inflated by the selection strategy itself.
efpga_point puts the union of the selected sub-circuits into a single fabric. RoCGC deliberately picks non-adjacent sub-circuits, so almost every port becomes a fabric IO (region_ports).
build_fabric then grows the grid until 4·s·io_per_tile ≥ ios. Recomputed: arbiter_s k=90 gets an 11×11 grid (121 CLBs, 968 LUT slots), but ≤90×2 gates need at most 23 CLBs.
The headline 25,761 % overhead is therefore an artifact of IO-bound sizing in this model, not a fair comparison of "the same logic".
Area is counted differently for the two schemes. For LUT redaction, key bits are free primary inputs: no configuration storage is counted (area.py docstring). For the eFPGA, every LUT bit and routing bit is charged as a latch (fabric_area). The comparison is biased toward LUT redaction.
Area methods are mixed.
eFPGA total = Yosys-synthesized base − Yosys-synthesized standalone region (efpga_point) + an analytic fabric area.
The fabric parameters were tuned to hit about 75 % routing share (efpga.py docstring; asserted in test_routing_dominates_clb_area), so that figure is a calibration target, not a result.
LUT area numbers look dominated by ABC noise. Each key bit needs about one MUX2 (1.862 µm²).
sin_s k=5 has 60 bits but only +0.26 % (about 6 µm²), when about 100 µm² of MUX2 is needed.
square_s goes from k=25 to k=30 (+36 bits) for only +0.51 % (about 6 µm²).
There is no seed control, no repeated runs, and no cross-check against the deterministic unit_area.
The eFPGA key size reported is not the key that was attacked. efpga_point reports key_bits = bitstream_bits for the whole fabric, but the attack runs on _attack_netlist: used LUTs plus 8:1 routing muxes, with key length attack_key_bits. Many of those bits are don't-cares for unused pins.
|k| overstates effective key entropy. Truth tables cover all 2ⁿ input combinations (lut.truth_table), including combinations the surrounding logic can never produce. The AIGER reader makes explicit NOT gates (read_aiger.net), so a sub-circuit can take both x and x_n as inputs, which makes half its LUT entries unreachable. Nothing measures effective or unique key bits. test_wrong_key_corrupts only flips entire random keys, never single bits.
Gate and granularity counts are inflated. Every complemented AIGER literal becomes a separate NOT gate, and every primary output gets a BUF. iter0 and iter1 "sub-circuits" therefore include inverters. For example, sin reports gates=8985, while test_epfl_aiger_headers checks only I/O counts. Many iter1 LUTs are 2–3-input AND+NOT pairs, which is close to gate-level locking.
Code bugs and fragility
pipeline._adj caches by id(part) in a global dict that is never cleared. CPython reuses ids after objects are freed. Across benchmarks in table2, or in scripts/ablation_selection.py, a new Partition can pick up a stale adjacency set from a previous circuit, which corrupts adjacent_pairs_selected, the very metric the ablation relies on. The lookup is also computed twice per pair, and the cache grows without bound.
SAT attack edge cases (sat_attack.sat_attack):
If the timer fires while an UNSAT result is being returned, the attack is reported as a timeout.
The final s.solve() that extracts the key has no time limit.
key_correct can be None, and the test accepts that (res.key_correct is not False).
backends._command_attack is fragile. It classifies output with "broken" in out.lower(), which also matches "unbroken". It never checks the key and reports iterations=-1.
The splitter's merge rule (split_iteration.merge_rank) is correct for acyclicity (I verified both rank conditions) but conservative: it rejects some merges that would be safe. Sub-circuit counts fall by only about 49 % and then 42 % per iteration (sin: 8985→4575→2659). The definition of GetMinConnectCate is the author's own assumption and is labelled as such in the docstring.
Minor issues:
_merged_ports takes an unused owner argument, and fabric_area an unused grid argument.
IO area counts 3 latches per pin, but bitstream bits count 2 (fabric_area vs build_fabric).
out_bits = p.N*2*p.W//p.N is just 2W, written obscurely.
read_bench treats any primary input named keyinput* as a key.
read_aiger can produce name collisions after sanitising, or between n<var> and input names.
The CLI redact raises an IndexError if --iter exceeds the number of iterations reached.
area.ensure_liberty downloads the Liberty file from an unpinned GitHub master at runtime, which hurts reproducibility.
The security analysis is narrow. It has only the basic SAT attack: no approximate or other attack variants, no removal or structural analysis, and no delay or power overhead.
Incomplete evidence
run_summary.md is an excerpt.
EPFL square shows only its header line.
EPFL multiplier and log2 are absent.
square_s stops at k=30 with no iter2 or eFPGA lines.
multiplier_s and log2_s have no lines at all.
The full results/logs/*.log files, the JSON results, the make_tables output, the Fig. 6 PNG and the ablation output are not in the bundle.
key_correct never appears in the logs.
Files are missing from the bundle. scripts/make_judge_bundle.py is listed in the header but its contents are not included. The benchmark files, the PDK file and any dependency manifest (pysat, networkx, yowasp-yosys, matplotlib) are also absent.
Tests: 19/19 pass (66 s). They check that each piece of machinery is internally consistent: the MUX tree, Eq. 1 on a toy circuit, split structure, correct-key equivalence and attack plumbing. They do not check any security claim. test_pipeline asserts that eFPGA area exceeds LUT area, which the model guarantees regardless.

Verdict: The core mechanism looks correctly implemented: splitting, building the key from MUX-tree truth tables, verifying the correct key, and the SAT attack. The experimental evidence is weak. The attack budgets are minutes and they decide the main metric. The eFPGA baseline is IO-bound and charged for key storage that the LUT scheme is not charged for. The LUT area deltas look like synthesis noise. And the logs are incomplete, so the security and overhead conclusions are not established by this bundle

*(The user then asked: "then i paste step 2 in?")*
