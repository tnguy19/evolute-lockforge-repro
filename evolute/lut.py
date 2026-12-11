"""MUX-tree universal circuit (LUT) generation and cone-to-LUT redaction (Fig. 2)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from .netlist import Circuit, exhaustive_words
from .splitter import Partition, SubCircuit


def mux_tree(c: Circuit, out: str, selects: List[str], keys: List[str], prefix: str):
    """Add a 2^n:1 MUX tree to ``c``: leaves = ``keys`` (truth-table order, LSB select =
    selects[0]), select lines = ``selects``; the root drives net ``out``.

    Uses 2^n - 1 MUX2 cells, i.e. exactly the universal circuit of Fig. 2(c)."""
    n = len(selects)
    assert len(keys) == 1 << n
    if n == 0:
        c.add_gate(out, "BUF", [keys[0]])
        return
    level = list(keys)
    for j, s in enumerate(selects):
        nxt = []
        for p in range(0, len(level), 2):
            name = out if (j == n - 1) else f"{prefix}_m{j}_{p // 2}"
            c.add_gate(name, "MUX", [s, level[p], level[p + 1]])
            nxt.append(name)
        level = nxt


def lut_support(circuit: Circuit, sub: SubCircuit, part: Partition | None = None):
    """LUT select signals for ``sub``.

    An input port driven (outside the sub-circuit) by a NOT/BUF chain is traced back
    to the chain's root, so a sub-circuit that reads both ``x`` and ``NOT x`` gets a
    single select line ``x`` (the inversion is folded into the truth table).  This
    removes LUT entries that could never be addressed.  Only inverters that form a
    sub-circuit of their own (no logic gate, so never redacted) are traced through:
    an inverter inside another sub-circuit may be replaced by that sub-circuit's LUT,
    and its fan-in may then no longer exist.
    Returns (support, {port: (root, inverted)})."""
    def traceable(r):
        if r not in circuit.gates or circuit.gates[r].op not in ("NOT", "BUF") or r in sub.gates:
            return False
        if part is None:
            return True
        other = part.subs[part.owner[r]]
        return all(circuit.gates[g].op in ("NOT", "BUF") for g in other.gates)

    trace = {}
    support: List[str] = []
    for i in sub.inputs:
        r, inv = i, 0
        while traceable(r):
            inv ^= circuit.gates[r].op == "NOT"
            r = circuit.gates[r].fanins[0]
        trace[i] = (r, inv)
        if r not in support:
            support.append(r)
    return support, trace


def truth_table(circuit: Circuit, sub: SubCircuit, out: str, support=None, part=None) -> List[int]:
    """Truth table of output ``out`` of ``sub`` over its LUT support (index = sum s_i 2^i).
    Pass ``part`` (or a precomputed ``support``) so the support is traced exactly as
    ``redact`` traces it."""
    support, trace = lut_support(circuit, sub, part) if support is None else support
    words, nbits = exhaustive_words(support)
    order = [g for g in circuit.topo_order() if g in sub.gates]
    mask0 = (1 << nbits) - 1
    v = {i: (words[r] ^ (mask0 if inv else 0)) for i, (r, inv) in trace.items()}
    from .netlist import eval_op
    mask = (1 << nbits) - 1
    for g in order:
        gt = circuit.gates[g]
        v[g] = eval_op(gt.op, [v[f] for f in gt.fanins], mask)
    w = v[out]
    return [(w >> p) & 1 for p in range(nbits)]


@dataclass
class Redacted:
    circuit: Circuit                     # netlist with key inputs
    key: Dict[str, int]                  # correct key (bitstream)
    luts: List[dict] = field(default_factory=list)

    @property
    def key_bits(self) -> int:
        return len(self.key)


def redact(circuit: Circuit, part: Partition, sids: List[int], key_prefix: str = "keyinput",
           fold_outputs: bool = False) -> Redacted:
    """Replace every selected sub-circuit by one MUX-tree LUT per output port.

    key length for a sub-circuit with n (support) inputs and m outputs = m * 2^n
    (the paper's formula, default).  An output whose truth table equals another output's
    table, or its complement, is *redundant* (e.g. a sub-circuit exporting both d and NOT d).
    Redundant outputs are always counted in ``luts[i]['redundant_outputs']``; with
    ``fold_outputs=True`` they are rebuilt as BUF/NOT of the first LUT instead of
    getting their own LUT, which shortens the key but exposes that relation in the netlist."""
    c = circuit.copy(circuit.name + f"_evolute_it{part.iteration}_k{len(sids)}")
    key: Dict[str, int] = {}
    luts = []
    kid = 0
    for sid in sids:
        sub = part.subs[sid]
        sup = lut_support(circuit, sub, part)
        tts = {o: truth_table(circuit, sub, o, sup) for o in sub.outputs}
        for g in sub.gates:                  # remove the original cone
            del c.gates[g]
        seen: Dict[tuple, tuple] = {}        # truth table -> (output that owns the LUT, inverted?)
        redundant, folded, owned = 0, 0, []
        for o in sub.outputs:
            t = tuple(tts[o])
            if t in seen:
                redundant += 1
                if fold_outputs:
                    src, inv = seen[t]
                    c.add_gate(o, "NOT" if inv else "BUF", [src])
                    folded += 1
                    continue
            else:
                seen[t] = (o, 0)
                seen.setdefault(tuple(1 - b for b in t), (o, 1))
            knames = []
            for bit in tts[o]:
                kn = f"{key_prefix}{kid}"
                kid += 1
                c.add_key(kn)
                key[kn] = bit
                knames.append(kn)
            mux_tree(c, o, list(sup[0]), knames, prefix=f"lut{sid}_{o}")
            owned.append(o)
        m = len(sub.outputs) - folded
        luts.append({"sid": sid, "inputs": len(sup[0]), "ports_in": len(sub.inputs), "outputs": m,
                     "outputs_total": len(sub.outputs), "redundant_outputs": redundant,
                     "gates_removed": sub.size, "key_bits": m << len(sup[0]),
                     "selects": list(sup[0]),
                     "outs": owned})
    c.check()
    return Redacted(c, key, luts)


def effective_key_bits(red: "Redacted", circuit: Circuit, nbits: int = 1 << 14, seed: int = 0) -> int:
    """Lower bound on the number of key bits that are *addressable*: for every LUT,
    count the distinct select patterns observed under ``nbits`` random primary-input
    patterns (times the number of outputs).  Entries never addressed are don't-cares
    for the attacker and the oracle alike, so ``key_bits`` overstates entropy."""
    import random as _r
    rng = _r.Random(seed)
    words = {n: rng.getrandbits(nbits) for n in circuit.inputs}
    v = circuit.simulate(words, nbits)
    tot = 0
    for l in red.luts:
        sel = [v[x] for x in l["selects"]]
        seen = set()
        for p in range(nbits):
            seen.add(tuple((w >> p) & 1 for w in sel))
            if len(seen) == 1 << len(sel):
                break
        tot += len(seen) * l["outputs"]
    return tot
