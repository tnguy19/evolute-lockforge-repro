# Stage 2: Implementation (LLM-A)

* **LLM-A:** Claude Opus 5.5 in Claude Code, with shell access to a 4-core Linux container
  (Python 3.13, PySAT 1.9, networkx 3.7, yowasp-yosys).
* LLM-A wrote the code itself and ran it locally after each module, as LockForge's implementation
  stage prescribes. The runtime feedback from those runs drove the refinements in `03_refinement.md`.

## Prompt 2.1 (LockForge implementation prompt, verbatim)
> Can you make a Python implementation of the logic locking and validate it using this input circuit?
> You should follow the paper's implementation exactly.

Input circuits: ISCAS-85 c17 (the paper's Fig. 5 example) and the EPFL `sin` AIGER (Table I).

### Reply (LLM-A), condensed
Plan: one module per paper stage, with the open-source substitutes behind back-ends.

1. `netlist.py`, `io.py`: a gate-level DAG with bit-parallel simulation, plus AIGER (EPFL format),
   `.bench` and Verilog I/O.
2. `splitter.py`: Alg. 1. `iter0` has one gate per sub-circuit. Iterative pairwise merging of unprocessed
   neighbours. `define_boundaries` covers lines 10 to 16 of Alg. 1. Also `reassemble` and
   `verify_structure`.
3. `selection.py`: conflict graph, DSATUR colouring (RoCGC), the Eq. (1) score, and the ranked list.
4. `lut.py`: a MUX-tree universal circuit per sub-circuit output, with its truth table as the key.
5. `sat_attack.py`: the oracle-guided DIP loop (Subramanyan et al.) on PySAT, with a timeout.
6. `area.py`, `efpga.py`: area models and the eFPGA fabric model.

### First local runs (verbatim console output)
```
$ python t1.py         # splitter on c17 and two EPFL designs
0 6 [(['G10'], ['G1', 'G3'], ['G10']), (['G11'], ['G3', 'G6'], ['G11']), ...]
1 3 [(['G11', 'G16'], ['G3', 'G6', 'G2'], ['G11', 'G16']), (['G19', 'G23'], ...), (['G10', 'G22'], ...)]
2 2 [...]
3 1 [(['G10', 'G11', 'G16', 'G19', 'G22', 'G23'], ['G1', 'G3', 'G6', 'G2', 'G7'], ['G22', 'G23'])]
sin 8985 {'AND': 5416, 'NOT': 3544, 'BUF': 25} [8985, 4575, 2659, 1464] 0.3
arbiter 23361 {'NOT': 11393, 'AND': 11839, 'BUF': 129} [23361, 11862, 6015, 3039] 0.9
```
c17 goes fine to coarse in 6 → 3 → 2 → 1 sub-circuits. The paper's Fig. 5 shows 4 → 2 → 1,
starting from its iter1. Every iteration passed `verify_structure` and the re-assembly equivalence check.

```
$ python t3.py         # sin (full EPFL), iter1, 5 LUTs
True 0.042             # correct key -> equivalent (random simulation)
{'status': 'timeout', 'seconds': 20.008, 'iterations': 15, 'key_correct': None} 44
```
Even 5 LUTs (44 key bits) on the full `sin` resist a 20 s SAT attack (the paper reports 0.41 h
for 5 LUTs). This became bottleneck #5/#6 → scaled benchmarks (see `03_refinement.md`).

```
$ python t4.py multiplier_s g4      # scaled multiplier, 30 s timeout
multiplier_s 1440 [1440, 722, 395]
 it 1 k 5 bits 40   broken   0.115 s   19 DIPs
 it 1 k 15 bits 120 broken   3.453 s   38 DIPs
 it 1 k 30 bits 188 broken   4.006 s   37 DIPs
 it 1 k 60 bits 320 timeout 30.194 s   47 DIPs
 it 2 k 5 bits 128  broken   0.33 s    23 DIPs
 it 2 k 15 bits 376 broken   2.357 s   45 DIPs
 it 2 k 30 bits 688 timeout 30.036 s   30 DIPs
```
This already shows the paper's trend: SAT time grows with #LUTs, and iter2 reaches the timeout with
fewer LUTs but more key bits.
