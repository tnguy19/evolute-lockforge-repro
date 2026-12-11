# Bottlenecks and open-source substitution strategy

EvoLUTe (Guo, Rahman, Kamali, Rahman, Farahmandi, Tehranipoor, DATE 2023) does not publish its
code. It relies on an in-house splitter and LUT generator, a commercial synthesis flow with a
proprietary standard-cell library, an eFPGA flow (OpenFPGA plus commercial synthesis in the cited
prior work), and SAT attacks of up to 24 h on a 32-core Xeon with 64 GB RAM. The table below lists
each bottleneck, the substitute we used, and how to plug the original back in. Every substitute
sits behind a named back-end in `evolute/backends.py` or `evolute/area.py`, so you can swap one
without editing the core algorithms.

| # | Bottleneck in the paper | Why it blocks reproduction | Substitute in this repo | Plug the original back in |
|---|---|---|---|---|
| 1 | In-house "graph-based circuit splitter" (Alg. 1) | No code; `GetMinConnectCate` is not defined | `evolute/splitter.py`: Alg. 1 on the gate-level graph. We define the minimum connection category as the merge with the fewest ports, then the smallest size. Merges that could create a loop between sub-circuits are rejected | Replace `split()` or feed your own `Partition` objects |
| 2 | In-house Python parser that generates the MUX-tree universal circuit | No code | `evolute/lut.py`: a 2^n:1 MUX tree per sub-circuit output, with the truth table as the key | n/a (pure algorithm) |
| 3 | Commercial synthesis tool and proprietary standard-cell library (area a%) | License and NDA | **Yosys + ABC** (`yowasp-yosys`, pip-installable) mapped onto the **Nangate 45 nm Open Cell Library** (`pdk/`). The `unit` model is pure Python and costs every gate at its Nangate45 X1 cell area. We use it for the full-size EPFL runs because WebAssembly Yosys takes several minutes per 30k-gate netlist | `--area command` with `EVOLUTE_AREA_CMD="dc_shell_wrapper.sh"`. The script receives a Verilog file and prints `AREA=<value>` |
| 4 | eFPGA baseline (OpenFPGA fabric, commercial synthesis, bitstream) | OpenFPGA needs a VPR/Yosys/OpenFPGA toolchain and architecture XML, and the paper does not give the fabric parameters | `evolute/efpga.py`: an island-style fabric model (CLB = N=8 LUT4 plus FF, channel width W=20, Fc=0.5, Wilton switch boxes, IO tiles). It sizes the fabric for the same logic as the k LUTs and computes area from Nangate45 MUX2/latch/DFF areas (routing comes out at ~76 % of CLB area, as in Fig. 1(b)) and the bitstream size. It also emits a **functional, key-programmable netlist** (8:1 routing muxes per LUT pin plus LUT4 MUX trees) so the same SAT attack can run on it | `--efpga openfpga` with `EVOLUTE_OPENFPGA_CMD`. It receives the region `.bench` and prints a JSON line with area and bitstream size |
| 5 | SAT attacks run up to 24 h on a 32-core 2.6 GHz Xeon, 64 GB | We have a 4-core container and limited wall time | The PySAT (Glucose 4) re-implementation of Subramanyan et al. only duplicates the key cone and constant-propagates per DIP, which is exact. The **timeout is configurable** (120 s for the scaled set, 180 s for the full EPFL set) and is recorded in every result | `--timeout 86400`, or `--attack command` with `EVOLUTE_ATTACK_CMD` (e.g. the original `sld` binary) |
| 6 | Full EPFL benchmarks are too big for meaningful SAT sweeps under timeout 5 | With 5 LUTs, the full `sin` already resists a 20 s attack, so every sweep point would time out | `scripts/gen_scaled_benchmarks.py` generates **the same function families** (sine polynomial, square, multiplier, log2, round-robin arbiter) at reduced width and synthesises them with Yosys/ABC to AIGER, the EPFL format. The **original EPFL AIGER files** (from `lsils/benchmarks`) are still in `benchmarks/epfl` and are run too, with the same flow and a longer timeout | Pass any `.aig`, `.aag` or `.bench` path, or register a reader in `backends.READERS` |
| 7 | ISCAS-85 for the c17 illustration (Fig. 5) | The mirror we tried returned 404 | `c17` transcribed by hand (6 NAND gates) | Drop other `.bench` files into `benchmarks/iscas` |
| 8 | Formal equivalence on arithmetic circuits (multiplier, sin) | Monolithic SAT CEC hung for more than 5 min | Cut-point equivalence of the redacted region (`equiv.region_equivalent`) plus random simulation. A budgeted monolithic miter returns `None` (undecided) instead of hanging | Use any external CEC (ABC `cec`, Cadence Conformal) on the written netlists |

## Settings the paper does not specify (our choices)

* **LUT input limit.** Not given. We use `max_inputs = 8`, so the largest LUT has 256 bits per output. Sub-circuits with more inputs are not eligible.
* **Score weight w_ckt.** The paper leaves the sweep to future work, so we use 0.5.
* **Combining RoCGC and the score.** We visit colour classes from largest to smallest and sort by Eq. (1) score inside each class, so the first picks are pairwise non-adjacent.
* **Gate granularity.** The splitter runs on the AIG netlist, where inverters are separate gates. The paper splits RTL sub-modules, so its iter1 and iter2 sub-circuits contain more logic per input than ours. This is the main reason our area overhead does not turn negative (see `REPORT.md`).
