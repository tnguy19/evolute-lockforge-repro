# EvoLUTe reproduction with the LockForge multi-agent workflow

Demo Link: https://drive.google.com/file/d/10aUrrwELfl0B7N0jeGXZw-4ycX3jtHV-/view?usp=sharing

This repository reproduces **"EvoLUTe: Evaluation of Look-Up-Table-based Fine-Grained IP Redaction"**
(R. Guo, M. S. Rahman, H. M. Kamali, F. Rahman, F. Farahmandi, M. Tehranipoor, *DATE 2023*). The
paper has no public code. We built the implementation with the paper-to-code workflow of
**LockForge** (Saha et al., arXiv:2511.18531): a coder LLM with the paper (LLM-A) and an independent
judge LLM that sees only the code (LLM-B).

* Results: [`results/RESULTS.md`](results/RESULTS.md) (Table II and Fig. 6 analogues, selection ablation)
* Report: [`docs/REPORT.md`](docs/REPORT.md) (what matches the paper, what doesn't, and why)
* Bottlenecks and substitutes: [`docs/BOTTLENECKS.md`](docs/BOTTLENECKS.md)
* Agent interaction logs (every prompt and reply, errors, refinements): [`docs/agent_logs/`](docs/agent_logs)
* Judge material: [`judge/`](judge) (prompts, B/C/S/R/P checklist, T/F questions, code bundle)

## What EvoLUTe does, and where each step lives in the code

| Paper step | Code |
|---|---|
| Netlist I/O: EPFL AIGER, ISCAS `.bench`, Verilog writer | `evolute/io.py`, `evolute/netlist.py` |
| **Graph-based circuit splitter** (Alg. 1). `iter0` has one gate per sub-circuit. Each iteration merges every unprocessed sub-circuit with its minimum-connection-category neighbour, touching each sub-circuit at most once. Boundary nodes become ports. Merges that would create a loop are rejected. | `evolute/splitter.py` (`split`, `split_iteration`, `define_boundaries`) |
| Top-level re-instantiation of the sub-circuits, with structural and functional verification | `splitter.reassemble`, `splitter.verify_structure`, `equiv.py` |
| **Conflict graph** (sub-circuits that are directly connected) and **RoCGC** colouring | `evolute/selection.py` (`conflict_graph`, `rocgc`) |
| **Score, Eq. (1)** with `w_ckt` | `selection.scores` |
| Sorted candidate list and top-k selection | `selection.ranked_candidates`, `selection.select` |
| **Cone-to-LUT redaction.** Each output gets a 2^n:1 MUX tree with the sub-circuit inputs as selects and the key bits as leaves, so ‖k‖ = Σ m·2^n | `evolute/lut.py` (`mux_tree`, `redact`) |
| Oracle-guided **SAT attack** with timeout | `evolute/sat_attack.py` |
| Area overhead a% | `evolute/area.py` (Yosys + ABC + Nangate45, or a unit model) |
| **eFPGA baseline** for the same logic: area, bitstream, and SAT on a programmable netlist | `evolute/efpga.py` |
| Table II and Fig. 6 experiment driver | `evolute/pipeline.py`, `python -m evolute table2` |
| Plug-in back-ends for the proprietary tools | `evolute/backends.py` |

## Demo (about 10 seconds)

```bash
git clone https://github.com/tnguy19/evolute-lockforge-repro
cd evolute-lockforge-repro
python -m pip install python-sat networkx   # all the demo needs
bash demo.sh                                # press Enter to step through
```

It splits ISCAS c17 into sub-circuits, redacts 2 of them into LUTs (16-bit key), breaks the key with the
SAT attack and verifies the recovered key, then repeats the attack on `arbiter_s` with 5 and 25 LUTs to
show attack time growing with the number of LUTs (about 0.4 s vs 4 s).

## Install

```bash
python -m pip install -r requirements.txt     # python-sat, networkx, pytest, matplotlib, yowasp-yosys (default area back-end)
```

Python 3.10 or newer. `yowasp-yosys` is a pip-packaged WebAssembly build of Yosys and ABC. It's only
needed for `--area yosys` and for regenerating the scaled benchmarks.

## Run

```bash
# 1. tests (32 tests, about 1.5 min)
python -m pytest -q tests

# 2. inspect the splitter on c17 (paper Fig. 5)
python -m evolute split benchmarks/iscas/c17.bench

# 3. redact one design and attack it
python -m evolute redact benchmarks/scaled/multiplier_s.aig --iter 1 --k 25 --out /tmp/m_locked.bench
python -m evolute attack /tmp/m_locked.bench benchmarks/scaled/multiplier_s.aig --timeout 60

# 4. Table II on the scaled EPFL-style set (Yosys/Nangate45 area, 120 s SAT timeout)
python -m evolute table2 benchmarks/scaled/{sin_s,square_s,log2_s,multiplier_s,arbiter_s}.aig \
       --timeout 120 --area yosys --out results/table2_scaled.json

# 5. Table II on the original EPFL benchmarks (unit-area model, 180 s timeout)
python -m evolute table2 benchmarks/epfl/{sin,square,log2,arbiter,multiplier}.aig \
       --ks 5 25 60 150 --timeout 180 --area unit --out results/table2_epfl.json

# 6. Fig. 6 sweep (arbiter) and markdown tables and plot
python -m evolute table2 benchmarks/scaled/arbiter_s.aig --ks 5 10 15 20 25 30 35 40 50 60 75 90 \
       --timeout 120 --area unit --no-stop --out results/fig6_arbiter_s.json
python scripts/make_tables.py results/table2_scaled.json results/table2_epfl_*.json --md results/tables.md \
       --fig6 results/fig6_arbiter_s.json --png results/fig6_arbiter_s.png

# or simply run everything (4 parallel jobs, then the ablation alone, ~2 h): scripts/run_all.sh

# 7. regenerate the scaled benchmarks, or the judge's code bundle
python scripts/gen_scaled_benchmarks.py
python scripts/make_judge_bundle.py
```

Useful flags for `table2`: `--iters 1 2`, `--ks …`, `--strategy rocgc|score|random` (ablation),
`--max-inputs 8` (largest LUT), `--w-ckt 0.5`, `--no-stop` (don't stop at the first timeout),
`--fold-outputs` (outputs with the same or complemented truth table become BUF/NOT instead of a second LUT).

Selection ablation at an equal key budget: `python scripts/ablation_selection.py BENCH... --budget 512 --timeout 120 --out results/ablation_selection.json`.

## Plugging in the original tools, PDK or benchmarks

Each substitute is a named back-end, so the core flow doesn't change when you swap one
(details in [`docs/BOTTLENECKS.md`](docs/BOTTLENECKS.md)):

```bash
# commercial synthesis + your foundry PDK: the script gets a Verilog file and prints AREA=<float>
EVOLUTE_AREA_CMD="./my_dc_area.sh"  python -m evolute table2 ... --area command
# OpenFPGA (or a commercial eFPGA compiler): gets region.bench, prints JSON {luts,clbs,grid,ios,area,routing_share,bitstream_bits}
# (optional grid_logic/area_logic/bitstream_logic; they default to the implemented fabric)
EVOLUTE_OPENFPGA_CMD="./run_openfpga.sh" python -m evolute table2 ... --efpga openfpga
# the original SAT-attack binary: gets locked.bench oracle.bench timeout, prints broken|timeout
EVOLUTE_ATTACK_CMD="./sld_wrapper.sh" python -m evolute table2 ... --attack command --timeout 86400
# private benchmarks: any .bench/.aig/.aag path; other formats via evolute.backends.READERS
```

## How the LockForge workflow was applied

| LockForge stage | What we did | Log |
|---|---|---|
| Forethought (LLM-A + PDF) | Overview, 12 core concepts, and the gaps the paper leaves open | `docs/agent_logs/llm_a/01_forethought.md` |
| Implementation (LLM-A) | Python code generated and run locally on c17, the scaled set and EPFL | `docs/agent_logs/llm_a/02_implementation.md` |
| Refinement loop (LLM-A) | B/C/S/R/P YAML, a concept-to-code check, local runs, and every error and fix; two more rounds driven by the judge | `docs/agent_logs/llm_a/03_refinement.md`, `04_refinement_round2.md`, `05_refinement_round3.md`, `judge/bcsrp_checklist.yaml` |
| Validation (LLM-B, code only) | Claude Opus in a fresh, isolated chat per round (no paper, no shared context): explanation, T/F exam, explanation comparison, B/C/S/R/P score | `judge/JUDGE_PROMPTS.md`, `docs/agent_logs/llm_b/` |

* **LLM-A:** Claude Opus 5.5 (`claude-opus-5-5`), running as a Claude Code agent with both PDFs.
* **LLM-B:** Claude Opus in a fresh chat per round that never sees the paper (see `docs/agent_logs/llm_b/`).
  Deviation from LockForge: the paper recommends a *different* model as judge (cross-model judging). Here the judge was the same model family as the coder (Claude Opus), so isolation comes only from separate chats with no shared context and no paper, not from a different model. Shared model biases between coder and judge cannot be ruled out.
* Targets: judge Score ≥ 8, T/F ≥ 8/10, and all local runs passing.
* **Round 1: Score 8/10 (B 0.8, C 1.0, S 1.0, R 0.5, P 0), T/F 10/10, SIMILAR. Round 2 (fresh chat):
  Score 9/10 (B 0.8, C 1.0, S 1.0, R 1.0, P 0), T/F 10/10, SIMILAR. Round 3 (fresh chat): Score 10/10
  (all 1.0, P 0), T/F 10/10, PARTIALLY SIMILAR.** Both targets were met in every round.
  The judge's findings drove refinement rounds 2 and 3 (`docs/agent_logs/llm_a/04_refinement_round2.md`,
  `05_refinement_round3.md`). Bundles for each round are in `judge/round*/`.

## Repository layout

```
evolute/            core library (splitter, selection, lut, sat_attack, efpga, area, backends, pipeline, CLI)
benchmarks/epfl     original EPFL AIGER files used by the paper (sin, square, multiplier, log2, arbiter)
benchmarks/scaled   open-source, reduced-width stand-ins (+ their Verilog sources)
benchmarks/iscas    c17
pdk/                Nangate 45nm Open Cell Library (Liberty) for the Yosys area back-end
scripts/            benchmark generator, table/plot maker, judge bundle maker
tests/              pytest suite
results/            JSON results, logs, tables, plots
docs/               report, bottlenecks, agent logs
judge/              LLM-B prompts, checklist, T/F questions, code bundle
```

## Licence and credits

The code is MIT-licensed. The EPFL benchmarks are © EPFL/LSI and redistributed under their licence
(https://github.com/lsils/benchmarks). The Nangate 45 nm Open Cell Library is © Nangate/Si2,
redistributed under its open licence through the OpenROAD-flow-scripts project. The scientific
method belongs to the EvoLUTe authors. This repository is an independent re-implementation.
