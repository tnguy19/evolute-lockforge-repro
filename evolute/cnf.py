"""Tseitin encoding of :class:`~evolute.netlist.Circuit` gates into CNF."""
from __future__ import annotations

from typing import Callable, Dict, List

from .netlist import Circuit


class CNF:
    """Tiny clause sink with a variable counter (works with any pysat solver)."""

    def __init__(self, start: int = 0):
        self.top = start
        self.clauses: List[List[int]] = []
        self._true = None

    def new(self) -> int:
        self.top += 1
        return self.top

    def add(self, cl):
        self.clauses.append(list(cl))

    def true(self) -> int:
        if self._true is None:
            self._true = self.new()
            self.add([self._true])
        return self._true

    def const(self, b: bool) -> int:
        return self.true() if b else -self.true()


def gate_clauses(cnf: CNF, op: str, o: int, ins: List[int]):
    if op == "BUF":
        cnf.add([-o, ins[0]]); cnf.add([o, -ins[0]])
    elif op == "NOT":
        cnf.add([-o, -ins[0]]); cnf.add([o, ins[0]])
    elif op in ("AND", "NAND"):
        y = o if op == "AND" else -o
        for a in ins:
            cnf.add([-y, a])
        cnf.add([y] + [-a for a in ins])
    elif op in ("OR", "NOR"):
        y = o if op == "OR" else -o
        for a in ins:
            cnf.add([y, -a])
        cnf.add([-y] + list(ins))
    elif op in ("XOR", "XNOR"):
        acc = ins[0]
        for b in ins[1:-1] if len(ins) > 2 else []:
            t = cnf.new()
            _xor2(cnf, t, acc, b)
            acc = t
        y = o if op == "XOR" else -o
        if len(ins) == 1:
            cnf.add([-y, acc]); cnf.add([y, -acc])
        else:
            _xor2(cnf, y, acc, ins[-1])
    elif op == "MUX":
        s, a, b = ins
        cnf.add([s, -a, o]); cnf.add([s, a, -o])
        cnf.add([-s, -b, o]); cnf.add([-s, b, -o])
        cnf.add([-a, -b, o]); cnf.add([a, b, -o])
    elif op == "CONST0":
        cnf.add([-o])
    elif op == "CONST1":
        cnf.add([o])
    else:
        raise ValueError(op)


def _xor2(cnf: CNF, y: int, a: int, b: int):
    cnf.add([-y, a, b]); cnf.add([-y, -a, -b]); cnf.add([y, -a, b]); cnf.add([y, a, -b])


def encode(c: Circuit, cnf: CNF, varmap: Dict[str, int], order=None,
           gates: set | None = None, const_of: Callable[[str], int | None] | None = None) -> Dict[str, int]:
    """Encode the gates of ``c`` (optionally only ``gates``) and return net->var.

    ``varmap`` must already hold variables for the circuit inputs that are used.
    ``const_of(net)`` may return 0/1 for nets whose value is known (constant
    propagation for the SAT attack); those nets are not encoded.
    """
    v = varmap
    for n in order or c.topo_order():
        if gates is not None and n not in gates:
            continue
        if n in v:
            continue
        g = c.gates[n]
        ins = []
        for f in g.fanins:
            if f not in v:
                k = const_of(f) if const_of else None
                if k is None:
                    raise KeyError(f"net {f} not encoded")
                v[f] = cnf.const(bool(k))
            ins.append(v[f])
        o = cnf.new()
        gate_clauses(cnf, g.op, o, ins)
        v[n] = o
    return v
