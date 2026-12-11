# Stage 1 — Forethought (LLM-A, paper access)

* **LLM-A:** Claude Opus 5.5 (`claude-opus-5-5`) running as a Claude Code agent, with both PDFs.
* **Date:** 2026-12-11
* **Inputs:** `EvoLUTe_Evaluation_of_Look-Up-Table-based_Fine-Grained_IP_Redaction.pdf` (DATE 2023) and
  `2511.18531v2.pdf` (LockForge), uploaded by the user.

The LockForge forethought prompts (Fig. 2 / "Representative prompts") were issued verbatim to LLM-A.

---

## Prompt 1.1
> Read the paper and explain the logic locking scheme in it briefly.

### Reply (LLM-A)
EvoLUTe is a **fine-grained IP-redaction** scheme. Instead of moving a whole module into an embedded
FPGA (eFPGA, coarse-grained redaction, very large area because ~75 % of a CLB is programmable routing),
EvoLUTe cuts the netlist into small **sub-circuits (logic cones)** and replaces a selected number of
them with **MUX-tree look-up tables** (universal circuits). The LUT configuration bits form the secret key
(stored in tamper-proof memory) and are programmed after fabrication.

The flow (Fig. 3) has three parts:

1. **Graph-based circuit splitter (Alg. 1).** Starting from `iter0` (every gate is its own sub-circuit),
   each iteration merges each sub-circuit with an adjacent one that has the minimum connection
   category; every sub-circuit is processed at most once per iteration (O(n)). Boundary nodes whose fan-in /
   fan-out lies in another category become the new sub-circuit's input / output ports. Iterations go
   from fine (`iter1`) to coarse (`iterN` = whole IP). A top-level netlist instantiates the sub-circuits,
   and the split is structurally and functionally verified.
2. **Redaction-oriented conflict graph coloring (RoCGC) and scoring.** Two sub-circuits conflict if they
   are directly connected; the conflict graph is colored so adjacent sub-circuits get different
   colors, and non-interfering sub-circuits are preferred so an attacker meets each LUT independently.
   Each sub-circuit `k` at iteration `j` is scored with Eq. (1), mixing a circuit-level connection term
   (weight `w_ckt`) and a node-level connection term (weight `1-w_ckt`).
3. **Reconfigurability generation.** A Python generator emits a MUX-tree universal circuit sized by the
   sub-circuit's I/O bandwidth (n inputs, m outputs -> m LUT-n, m·2^n key bits) and its bitstream.
   The top-level RTL is re-assembled and goes through the normal ASIC flow.

Evaluation: oracle-guided SAT attack (Subramanyan et al., HOST'15) with a 24 h timeout on EPFL
benchmarks (sin, square, multiplier, log2, arbiter), sweeping the number of redacted LUTs
(5…150) at `iter1` and `iter2`; reporting area overhead a%, key size ||k|| and attack time t(h);
then an eFPGA redaction of the same redacted area is built for comparison (area, bitstream, SAT).
Main claims: fine granularity can give *negative* area overhead for few LUTs, SAT time grows between
quadratic and exponential with #redactions, `iter2` reaches timeout with fewer LUTs but more area,
and eFPGA redaction costs 100–350 % area (≈2 orders of magnitude more than EvoLUTe).

## Prompt 1.2
> Can you list the crucial concepts of the logic locking scheme in this paper?

### Reply (LLM-A) — the N = 12 concepts (F_req)
| ID | Concept | Paper anchor |
|----|---------|--------------|
| C1 | Iterative graph-based splitter `iter0 → iterN`, fine → coarse, each sub-circuit processed at most once per iteration (O(n)), merge with the adjacent sub-circuit of minimum connection category | Sec. III-B, Alg. 1, Fig. 4/5 |
| C2 | Boundary-node processing: nodes with fan-in (fan-out) in another category become sub-circuit inputs (outputs) | Alg. 1 l.10-16 |
| C3 | Sub-circuits re-instantiated in a top-level netlist that reconstructs the IP; structural + functional verification of split/merge | Sec. III-A/B |
| C4 | Conflict graph: two sub-circuits conflict iff directly connected | Sec. III-C |
| C5 | RoCGC: proper coloring of the conflict graph; prefer non-interfering (same-color / independent) sub-circuits for redaction | Sec. III-C, Fig. 5 |
| C6 | Score Eq. (1) with `w_ckt`, `subckt_connected`, `nodes_connected`, `nodes_ckt_i`, `nodes_total`, `n` | Eq. 1 |
| C7 | Sorted (score) list; pick top-k sub-circuits; sweep k (5…150) | Sec. III-D, Tab. II |
| C8 | Cone-to-LUT replacement by a MUX-tree universal circuit sized by I/O bandwidth; one LUT per output, select lines = sub-circuit inputs, leaves = key bits; ||k|| = Σ m·2^n | Fig. 2, Sec. III-A |
| C9 | Correct bitstream (truth table) restores the function; wrong keys corrupt outputs; key stored in tamper-proof memory | Sec. II-A, III |
| C10 | Oracle-guided SAT attack with timeout as resilience metric; report t, ||k||, a% per sweep point | Sec. IV, V |
| C11 | Area overhead a% of redacted vs. original design (may be negative) | Tab. II |
| C12 | eFPGA coarse-grained baseline: fabric (CLBs of LUTs + FFs, switch/connection-box routing ≈ 75 % CLB area, I/O blocks) sized to the same redacted logic, reporting area, bitstream and SAT time | Sec. II-B/C, Tab. II |

## Prompt 1.3 (LLM-A self-prompt) — what is not specified in the paper
* `GetMinConnectCate` is not formally defined → interpreted as "adjacent sub-circuit with the fewest
  shared connections / smallest merged size"; merges that would create a combinational loop between
  sub-circuits are rejected (otherwise a LUT replacement would not be acyclic).
* LUT input limit is not stated → configurable `max_inputs` (default 8 for iter1, 10 for iter2).
* How RoCGC color class and score are combined is not formal → we greedily take the highest-score
  sub-circuits from the largest color class first, then (if k is larger than that class) continue with
  the next class.
* Synthesis tool / standard-cell library are not named (commercial) → open-source area model
  (Nangate 45 nm Open Cell Library NAND2-equivalent areas) with an optional Yosys/ABC + Liberty hook.
* eFPGA generator (OpenFPGA in prior work [20,21]) → small Python fabric model.
* SAT attack runs 24 h on a 32-core Xeon → scaled timeout (configurable) on a cloud container.
