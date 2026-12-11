# True/False examination (questions only — the answer key is NOT given to the judge)
Answer each with only T or F, judging from the code.

1. A selected sub-circuit is replaced by a MUX tree whose select lines are the sub-circuit's input signals and whose data leaves are key bits.
2. Two sub-circuits are considered to be in conflict only if they share a primary input.
3. For a redacted sub-circuit with n inputs and m outputs, the number of key bits is m·2^n.
4. Increasing the splitting iteration index makes sub-circuits smaller (finer granularity).
5. The selection score combines a sub-circuit-level connection term and a node-level connection term, weighted by w_ckt and (1 − w_ckt).
6. Redaction is done by replacing individual logic gates one-to-one with LUTs.
7. Security is evaluated with an oracle-guided SAT attack that is bounded by a timeout.
8. In the eFPGA baseline, the programmable routing accounts for most of the CLB area.
9. With the correct key, the redacted circuit is functionally equivalent to the original circuit.
10. Sub-circuits to redact are chosen at random, without considering their connectivity.
