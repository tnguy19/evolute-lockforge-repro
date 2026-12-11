# Round 2, message 1: explain the code (LLM-B, code only, fresh chat)

**Prompt sent:** Message 1 of `judge/JUDGE_PROMPTS.md`, with `judge/round2/code_bundle.md` attached.

**Reply (verbatim, as pasted back by the user on 2026-12-11 13:38 UTC):**

LLM-B judge report, Task 1: the EvoLUTe reproduction (code and logs only)

I worked only from the attached bundle. I read it statically and did not run anything. Every reference below is file → function.

(a) Overview

The project describes itself as a reproduction of "EvoLUTe … LUT-based fine-grained IP redaction (Guo et al., DATE 2023)" (evolute/__init__.py). It reads a combinational gate-level netlist (AIGER or .bench) and repeatedly splits it into larger and larger sub-circuits. At each split level ("iteration"), it ranks the sub-circuits with a graph-coloring-plus-score heuristic and picks the top k. Each picked sub-circuit is replaced by key-programmable MUX-tree LUTs, one per output port. The LUT select lines are the sub-circuit's (de-inverted) inputs, and the correct key is the sub-circuit's truth table. The locked netlist is then checked three ways:

Correct key: it must restore the original function.
Area: measured with Yosys/ABC on Nangate45, or with a cell-count model.
SAT attack: an oracle-guided attack with a wall-clock timeout.

The same logic is also costed as a coarse-grained eFPGA (an analytic fabric model plus a simplified attackable fabric netlist) for comparison.

(b) Pipeline stages, in order

The driver is pipeline.run_benchmark; the CLI wrapper is __main__.main (table2).

#	Stage	Functions
0	Load netlist	backends.load_benchmark → io.read_netlist → io.read_aiger (one NOT per complemented literal, a BUF per PO, collapse_buffers) or io.read_bench
1	Split and verify	pipeline.prepare → splitter.split → iter0 (one logic gate per sub-circuit, inverters/BUFs absorbed into their driver), then split_iteration repeated (pairwise merge of an unprocessed neighbour with minimum merged port count; acyclicity kept via _quotient_rank / merge_rank; ports via define_boundaries). Checks: verify_structure, plus reassemble + equiv.sim_equivalent on 1024 patterns
2	Base area	backends.get_area → area.yosys_area or area.unit_area. unit_area is always computed as well
3	Selection (per iteration, per k)	pipeline.redaction_point → selection.select → ranked_candidates (conflict_graph, rocgc, scores/node_connections, eligible)
4	Redaction	lut.redact → lut_support, truth_table, mux_tree
5	Correct-key check	sat_attack.apply_key + equiv.region_equivalent (formal cut-point miter) + sim_equivalent (2048 patterns)
6	Overhead	configured area back-end, unit_area, and back-end area plus one LATCH per key bit ("keystore")
7	Attack	backends.ATTACKS["pysat"] → sat_attack.sat_attack. The recovered key is verified with equiv.keys_equivalent
8	Extra metrics	lut.effective_key_bits; number of adjacent selected pairs
9	k-sweep control	stops at the first timeout (stop_at_timeout) or when eligible sub-circuits run out (n_elig)
10	eFPGA baseline on the last k's sub-circuits	pipeline.efpga_point → efpga.build_fabric (region_ports, pack_luts, fabric_area, _attack_netlist, generate_bitstream), then region_equivalent, decode_lut_bits, and the same SAT attack
11	Reporting	scripts/make_tables.py (table, summary, growth_fit, fig6); scripts/ablation_selection.py

(c) How the key is formed and its length

Support. In lut.lut_support, each input port of the sub-circuit is traced back through a NOT/BUF chain to a root. This only happens when the chain's gates sit in an inverter-only sub-circuit (traceable). Ports that share a root (x and ¬x) share one select line, and the inversion is folded into the truth table.

Key bits. In lut.truth_table and lut.redact:

For each output port o, the sub-circuit is simulated exhaustively over the support (netlist.exhaustive_words). Entry index = Σ sᵢ·2ⁱ, with LSB = support[0].
Each truth-table bit becomes a fresh key input keyinput{kid}. The correct key is that bit.
kid runs in order: sub-circuit → output port → table index.
mux_tree builds a 2ⁿ:1 tree of 2ⁿ−1 MUX gates. Its leaves are the key inputs, its selects are the support signals, and its root takes over the original net name o.
The original cone is deleted.

Length. Per sub-circuit, length = m · 2ⁿ, where m = number of output ports and n = |support| ≤ max_inputs (8). The total is the sum over selected sub-circuits (Redacted.key_bits). tests/test_lut_redaction.py::test_key_length_and_correct_key checks this formula.

"Effective" bits. lut.effective_key_bits counts select patterns seen under 2¹⁴ random primary-input patterns, multiplied by the number of outputs. It is a sampling-based lower bound on the number of addressable entries.

eFPGA "key". It has two different numbers:

bitstream_bits is analytic (efpga.fabric_area × grid).
attack_key covers only the LUT bits plus 8:1 routing-mux selects in _attack_netlist, which is far smaller (for example, 310 attacked vs 1856 bitstream bits for EPFL sin).

(d) How sub-circuits are chosen

All of this is in selection.ranked_candidates / select:

Eligibility (eligible). At least 2 logic gates (NOT/BUF don't count), at least one output, and 1 ≤ |support| ≤ 8. Single-gate (gate-to-LUT) locking is therefore excluded.
Conflict graph (conflict_graph). Two sub-circuits conflict if they share a direct gate-level edge, in either direction. Shared key cones and indirect paths are ignored.
Coloring (rocgc). networkx.greedy_color with DSATUR, built over all sub-circuits.
Score (scores), the docstring's "Eq. 1".
size·w·conn/n + (1−w)·conn/n·Σᵢ nodes_connectedᵢ/sizeᵢ, with w = 0.5.
Ordering. Colour classes are visited by descending count of eligible members; inside a class, by descending score. The top k are taken.

Only the first colour class is pairwise non-adjacent. Once k exceeds that class's size, adjacent sub-circuits get picked. The ablation strategies are score (score only) and random.

(e) How security and overhead are evaluated

Correctness

Formal cut-point equivalence of the redacted region (equiv.region_equivalent), plus whole-circuit simulation.
In tests: check_key (simulation plus a budgeted miter) and test_wrong_key_corrupts (10 random wrong keys).

Security: one attack only

Exact oracle-guided SAT attack (sat_attack.sat_attack):
Only the key cone is duplicated.
Key-independent nets are turned into constants for each distinguishing input pattern (DIP).
The solver is interrupted by a threading.Timer (timeout 120 s for scaled circuits, 180 s for EPFL).
Reported per run: broken/timeout, time, DIP count, and whether the recovered key is formally equivalent to the correct one (keys_equivalent).

Overhead: area only

Back-end area with key bits as free primary inputs (area.yosys_area: Yosys synth + abc -liberty on Nangate45; key bits stay free, so synthesis cannot fold the LUTs).
Nangate X1 cell-count model (area.unit_area).
Back-end area plus one latch per key bit.
No delay or power is measured anywhere.

eFPGA baseline

Analytic fabric area and bitstream size: efpga.fabric_area and the IO-bound and logic-bound grids in build_fabric.
Total = base − region + fabric (pipeline.efpga_point).
The same SAT attack runs on the simplified fabric netlist.

Trend analysis

make_tables.growth_fit fits quadratic and exponential curves of attack time vs #LUTs and extrapolates to 24 h.

(f) Incomplete, wrong or suspicious

High severity

1. Timeouts mostly measure the attack tool, not the scheme.

The k grid starts at 5. On EPFL sin, square and log2, both iterations time out at k = 5 with only 80–120 key bits (iter1) after 18–24 DIPs (table2_epfl_*.log). EPFL multiplier breaks at k = 5 but takes 110 s for just 12 DIPs.
The reason is in sat_attack.sat_attack: each DIP re-encodes two full copies of the key cone (encode(... gates=kc, const_of=...)). Constants are only substituted at the leaves and never propagated forward, so clause count per DIP grows with the size of the key cone. On large arithmetic circuits that cone is much of the design.
So 7 of the 10 EPFL summary rows have "LUTs at first TO = 5" with no broken point at all. They say nothing about how resilience grows.
A timeout can also overshoot: per-DIP encoding is not interruptible (e.g. 181.29 s against a 180 s limit).

2. The 24 h extrapolation is not valid (make_tables.growth_fit).

The table2 fits use 4 points covering k = 5–35 and extrapolate to k ≈ 92–7998.
Timeout points are dropped (censored data), which biases the fit downward.
The quadratic is forced through the origin.
The two models disagree by more than 10× (arbiter_s sweep: 1540 vs 118 LUTs), and the exponential fit on the 9-point sweep has R² = 0.34.

3. The ablation does not support the selection heuristic, and it is confounded.

In ablation_selection.log, score (14, 20 and 9 adjacent pairs) is harder to break than rocgc (0 adjacent pairs):
multiplier_s: timeout vs 12.3 s
square_s: timeout vs 82 s
arbiter_s: 89 s vs 15 s

That points against the premise of preferring non-interfering sub-circuits, at least as this code implements it.

At the same k, the strategies use different key lengths (random: 320–464 bits; rocgc: 544–632), so the comparison is not like-for-like.
There is one run per strategy, and timing noise is large. The same locked arbiter_s with the same 253 DIPs took 15.24 s in the ablation and 21.65 s in table2. multiplier_s shows 12.3 vs 15.4 s, square_s 82 vs 95 s. That noise is likely from the 4 parallel jobs in run_all.sh.

4. Key length and LUT area are probably inflated by redundant output LUTs.

splitter.iter0 puts an absorbed NOT/PO-BUF in the same sub-circuit as its driver d. io.read_aiger creates one inverter per complemented literal, and inverters make up roughly half the gates (e.g. "+2780 NOT/BUF" for 2858 logic gates).
If both d and ¬d (or d and its PO buffer) leave the sub-circuit, define_boundaries makes both of them output ports. lut.redact then builds two LUTs over the same selects whose tables are complements of each other (or identical).
There is no output-side folding to match lut_support's input-side folding. Each such case doubles m·2ⁿ (and the MUX area) without adding independent function.
This cannot be confirmed from the logs: lut_outputs is only in the JSON, which is not inlined. It should be checked.

Medium severity

5. The eFPGA comparison favours LUTs by construction.

The summary's headline "a% LUT" leaves out key storage, while the eFPGA figure includes every config latch. A "+key storage" column exists, but the headline compares unlike quantities.
The minimum 2×2 grid is a fixed cost, which drives results like 146% vs 1.5% on EPFL sin.
The fabric is analytic and calibrated: the routing-share test says so itself (test_routing_share_of_clb_area).
The attacked fabric (_attack_netlist) has no switch boxes or channels, and uses 8:1 routing muxes where the fabric model's connection boxes are 18:1. Its key is therefore 4–15× smaller than the bitstream (e.g. 310 vs 1856 bits for EPFL sin iter1, 4720 vs 34560 for arbiter_s iter1).
bitstream_generated_and_checked only confirms that LUT fields decode back into the same key the code wrote. It is a self-consistency check, not a check of the fabric.

6. The area back-ends disagree badly, and the summary mixes them.

Yosys and the cell-count model diverge, e.g. log2_s iter1 k = 60: 581.77% vs 208.89%; arbiter_s iter1 k = 5: 42.4% vs 11.55%. ABC re-optimises the base design, but the MUX trees with free key inputs cannot be optimised, so the Yosys overhead comes out higher.
The scaled rows use Yosys and the EPFL rows use the unit model, all in one summary table.
efpga_point costs the region by synthesising it standalone and subtracts that from the whole-design base area, which ignores optimisation across the region boundary.

7. The scaled benchmarks are stand-ins, not the EPFL circuits.

They are generated in scripts/gen_scaled_benchmarks.py. The sine, for example, is x − x³/6.
Overheads in the hundreds of percent mostly reflect how small these circuits are.
The fraction of the design redacted (gates_redacted) is computed but not logged.
"LUTs at first TO" can only fall on the coarse k grid.

8. Bug in the OpenFPGA back-end path.

backends._openfpga builds an EFPGAResult with area_logic = 0.0. efpga_point then reports the logic-bound total as base − region_area + 0, which gives a negative overhead.
bitstream_logic is 0 for the same reason.

9. The security evaluation is thin.

Only exact oracle-guided SAT is tried: no approximate, removal/structural or oracle-less attacks.
There is no output-corruptibility metric in the pipeline.
effective_key_bits is a sampled lower bound, so it cannot be read as key entropy.

Low severity

10. Interpretations and claims in the splitter.

GetMinConnectCate is admittedly the author's own interpretation (min merged ports, per the splitter.py docstring). I cannot check it against the paper.
The "O(n) per iteration" claim in split_iteration is not strictly true: _merged_ports is O(|a|+|b|) per candidate.

11. Some tests largely restate the code.

test_eq1_by_hand re-derives the same formula as the docstring.
test_rocgc_prefers_non_interfering checks a property that rocgc's own assert already guarantees.
No test covers yosys_area, the command or OpenFPGA back-ends, or the scripts.

12. Housekeeping.

requirements.txt calls yowasp-yosys "optional", but yosys is the default --area in __main__ and Config, and the benchmark generator needs it.
area.ensure_liberty downloads without checking against pdk/SHA256SUMS.
unit_area counts inverters left dangling after redaction.
lut.truth_table called with support=None uses lut_support without part, which is inconsistent with redact; the pipeline never takes this path.
Only combinational circuits are supported (read_aiger rejects latches).
The .v output of redact cannot be read back by attack (there is no Verilog reader).

Checks that passed
22/22 tests pass.
Every logged row has correct_key_eq=True.
Every broken attack has a formally verified key (key_ok=True).
The table numbers match the logs.
I recomputed the arbiter_s iter1 quadratic fit by hand (0.04344·k², k₂₄ₕ ≈ 1410) and it matches.
The DIP-constraint encoding and the merge_rank acyclicity argument are logically sound as written.
