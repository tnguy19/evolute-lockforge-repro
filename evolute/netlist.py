"""Gate-level combinational netlist used by every EvoLUTe stage.

A :class:`Circuit` is a DAG of named nets.  Every non-input net is driven by
exactly one gate ``(op, fanins)``.  Supported ops::

    AND OR NAND NOR XOR XNOR   (n-ary, n >= 1)
    NOT BUF                    (unary)
    MUX                        (s, a, b) -> b if s else a
    CONST0 CONST1              (no fanins)

Simulation is bit-parallel: every net value is a Python ``int`` whose bit *j*
is the value of the net under input pattern *j*.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Sequence, Tuple

OPS = {"AND", "OR", "NAND", "NOR", "XOR", "XNOR", "NOT", "BUF", "MUX", "CONST0", "CONST1"}


@dataclass
class Gate:
    op: str
    fanins: Tuple[str, ...]

    def __post_init__(self):
        if self.op not in OPS:
            raise ValueError(f"unknown op {self.op}")
        self.fanins = tuple(self.fanins)


def eval_op(op: str, vals: Sequence[int], mask: int) -> int:
    """Evaluate one gate on bit-parallel words."""
    if op == "AND" or op == "NAND":
        r = mask
        for v in vals:
            r &= v
        return r if op == "AND" else (~r) & mask
    if op == "OR" or op == "NOR":
        r = 0
        for v in vals:
            r |= v
        return r if op == "OR" else (~r) & mask
    if op == "XOR" or op == "XNOR":
        r = 0
        for v in vals:
            r ^= v
        return r if op == "XOR" else (~r) & mask
    if op == "NOT":
        return (~vals[0]) & mask
    if op == "BUF":
        return vals[0]
    if op == "MUX":
        s, a, b = vals
        return ((~s) & a | s & b) & mask
    if op == "CONST0":
        return 0
    if op == "CONST1":
        return mask
    raise ValueError(op)


@dataclass
class Circuit:
    name: str = "top"
    inputs: List[str] = field(default_factory=list)
    key_inputs: List[str] = field(default_factory=list)
    outputs: List[str] = field(default_factory=list)
    gates: Dict[str, Gate] = field(default_factory=dict)

    # ------------------------------------------------------------------ build
    def add_input(self, n: str):
        self.inputs.append(n)

    def add_key(self, n: str):
        self.key_inputs.append(n)

    def add_gate(self, out: str, op: str, fanins: Iterable[str]):
        if out in self.gates:
            raise ValueError(f"net {out} driven twice")
        self.gates[out] = Gate(op, tuple(fanins))

    def copy(self, name: str | None = None) -> "Circuit":
        c = Circuit(name or self.name, list(self.inputs), list(self.key_inputs), list(self.outputs))
        c.gates = {n: Gate(g.op, g.fanins) for n, g in self.gates.items()}
        return c

    # -------------------------------------------------------------- queries
    @property
    def all_inputs(self) -> List[str]:
        return self.inputs + self.key_inputs

    def topo_order(self) -> List[str]:
        """Gates in topological order (iterative DFS, raises on cycles)."""
        order: List[str] = []
        state: Dict[str, int] = {}
        srcs = set(self.all_inputs)
        for root in self.gates:
            if root in state:
                continue
            stack = [(root, 0)]
            while stack:
                n, i = stack.pop()
                if i == 0:
                    if state.get(n) == 2:
                        continue
                    state[n] = 1
                fan = self.gates[n].fanins
                if i < len(fan):
                    stack.append((n, i + 1))
                    f = fan[i]
                    if f in srcs:
                        continue
                    if f not in self.gates:
                        raise ValueError(f"net {f} (fanin of {n}) has no driver")
                    st = state.get(f)
                    if st == 1:
                        raise ValueError(f"combinational cycle through {f}")
                    if st is None:
                        stack.append((f, 0))
                else:
                    state[n] = 2
                    order.append(n)
        return order

    def fanouts(self) -> Dict[str, List[str]]:
        fo: Dict[str, List[str]] = {n: [] for n in self.all_inputs}
        for n in self.gates:
            fo.setdefault(n, [])
        for n, g in self.gates.items():
            for f in g.fanins:
                fo.setdefault(f, []).append(n)
        return fo

    def check(self):
        for o in self.outputs:
            if o not in self.gates and o not in self.all_inputs:
                raise ValueError(f"output {o} undriven")
        self.topo_order()

    def stats(self) -> Dict[str, int]:
        d: Dict[str, int] = {}
        for g in self.gates.values():
            d[g.op] = d.get(g.op, 0) + 1
        return d

    # ------------------------------------------------------------ simulate
    def simulate(self, assign: Dict[str, int], nbits: int, order: List[str] | None = None) -> Dict[str, int]:
        """Bit-parallel simulation.  ``assign`` maps every (key) input to a word."""
        mask = (1 << nbits) - 1
        v = dict(assign)
        for n in order or self.topo_order():
            g = self.gates[n]
            v[n] = eval_op(g.op, [v[f] for f in g.fanins], mask)
        return v

    def eval_outputs(self, assign: Dict[str, int], nbits: int, order=None) -> List[int]:
        v = self.simulate(assign, nbits, order)
        return [v[o] for o in self.outputs]

    def remove_dangling(self):
        """Delete gates that do not reach an output."""
        live = set()
        stack = list(self.outputs)
        while stack:
            n = stack.pop()
            if n in live:
                continue
            live.add(n)
            g = self.gates.get(n)
            if g:
                stack.extend(g.fanins)
        for n in [n for n in self.gates if n not in live]:
            del self.gates[n]


def random_words(names: Sequence[str], nbits: int, rng: random.Random) -> Dict[str, int]:
    return {n: rng.getrandbits(nbits) for n in names}


def exhaustive_words(names: Sequence[str]) -> Tuple[Dict[str, int], int]:
    """Assign input *i* the pattern so that all 2^n combinations appear once.

    Pattern index p has input names[i] = bit i of p (LSB = names[0])."""
    n = len(names)
    nbits = 1 << n
    words = {}
    for i, name in enumerate(names):
        w = 0
        for p in range(nbits):
            if (p >> i) & 1:
                w |= 1 << p
        words[name] = w
    return words, nbits
