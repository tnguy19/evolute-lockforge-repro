"""Combinational equivalence checking (random simulation + SAT miter)."""
from __future__ import annotations

import random

from pysat.solvers import Solver

from .cnf import CNF, encode
from .netlist import Circuit, random_words


def sim_equivalent(a: Circuit, b: Circuit, nbits: int = 4096, seed: int = 0) -> bool:
    if a.inputs != b.inputs and sorted(a.inputs) != sorted(b.inputs):
        raise ValueError("input sets differ")
    if len(a.outputs) != len(b.outputs):
        return False
    rng = random.Random(seed)
    w = random_words(a.inputs, nbits, rng)
    return a.eval_outputs(w, nbits) == b.eval_outputs(w, nbits)


def sat_equivalent(a: Circuit, b: Circuit, solver: str = "g4", conflicts: int | None = None):
    """Formal miter: UNSAT(OR_i a_i xor b_i)  <=>  equivalent.  No key inputs allowed.

    Returns True / False, or None if the conflict budget is exhausted (arithmetic
    circuits such as multipliers are notoriously hard for SAT-based CEC)."""
    assert not a.key_inputs and not b.key_inputs
    cnf = CNF()
    X = {n: cnf.new() for n in a.inputs}
    ma = encode(a, cnf, dict(X))
    mb = encode(b, cnf, dict(X))
    diffs = []
    for oa, ob in zip(a.outputs, b.outputs):
        d = cnf.new()
        x, y = ma[oa], mb[ob]
        cnf.add([-d, x, y]); cnf.add([-d, -x, -y]); cnf.add([d, -x, y]); cnf.add([d, x, -y])
        diffs.append(d)
    cnf.add(diffs)
    with Solver(name=solver, bootstrap_with=cnf.clauses) as s:
        if conflicts is None:
            return not s.solve()
        s.conf_budget(conflicts)
        r = s.solve_limited()
        return None if r is None else (not r)


def equivalent(a: Circuit, b: Circuit, nbits: int = 4096, formal: bool = True, seed: int = 0,
               conflicts: int | None = 200000):
    """Random simulation, then a budgeted SAT miter.  True/False, or None = sim-equal but
    formally undecided within the budget."""
    if not sim_equivalent(a, b, nbits, seed):
        return False
    return sat_equivalent(a, b, conflicts=conflicts) if formal else True


def region_equivalent(a: Circuit, b: Circuit, region_inputs, region_outputs, solver: str = "g4") -> bool:
    """Cut-point equivalence: the region outputs of ``a`` and ``b`` (both key-free) are
    equal as functions of the region's free variables, which are treated as
    unconstrained.  Sufficient for whole-circuit equivalence when only the region differs,
    and fast even when the surrounding logic is arithmetic.

    Free variables are the region inputs traced back through NOT/BUF chains (the LUT
    generator folds such inversions into the truth table, see ``lut.lut_support``); the
    chains themselves are kept in both cuts."""
    roots, chain = [], set()
    for n in region_inputs:
        r = n
        while r in b.gates and b.gates[r].op in ("NOT", "BUF"):
            chain.add(r)
            r = b.gates[r].fanins[0]
        if r not in roots:
            roots.append(r)

    def cut(c):
        cc = c.copy()
        for n in roots:
            cc.gates.pop(n, None)
        cc.inputs = list(roots)
        cc.key_inputs = []
        cc.outputs = list(region_outputs)
        cc.remove_dangling()
        return cc
    ca, cb = cut(a), cut(b)
    return sim_equivalent(ca, cb, 2048) and sat_equivalent(ca, cb, solver)


def keys_equivalent(locked: Circuit, k1, k2, solver: str = "g4", conflicts: int | None = 2_000_000):
    """Is ``locked`` under key ``k1`` equivalent to ``locked`` under key ``k2``?

    Only the transitive fan-out of the key bits on which k1 and k2 differ is duplicated in
    the miter; everything else is shared (and key bits are constants).  Because the two
    sides are structurally identical outside that cone, this is far easier for SAT than
    a miter against an independently synthesised original (arithmetic CEC).
    Returns True / False, or None if the conflict budget is exhausted."""
    diff = [k for k in locked.key_inputs if k1[k] != k2[k]]
    if not diff:
        return True
    fo = locked.fanouts()
    cone, stack = set(), list(diff)
    while stack:
        n = stack.pop()
        for x in fo.get(n, []):
            if x not in cone:
                cone.add(x); stack.append(x)
    outs = [o for o in locked.outputs if o in cone]
    if not outs:
        return True
    order = locked.topo_order()
    need, stack = set(), [f for n in cone for f in locked.gates[n].fanins if f not in cone]
    while stack:
        n = stack.pop()
        if n in need or n not in locked.gates:
            continue
        need.add(n)
        stack.extend(locked.gates[n].fanins)
    cnf = CNF()
    X = {n: cnf.new() for n in locked.inputs}
    shared = dict(X)
    kc = lambda K: (lambda n: K.get(n))
    encode(locked, cnf, shared, order, gates=need, const_of=kc(k1))
    sides = []
    for K in (k1, k2):
        m = dict(shared)
        encode(locked, cnf, m, order, gates=cone, const_of=kc(K))
        sides.append(m)
    diffs = []
    for o in outs:
        d = cnf.new(); a, b = sides[0][o], sides[1][o]
        cnf.add([-d, a, b]); cnf.add([-d, -a, -b]); cnf.add([d, -a, b]); cnf.add([d, a, -b])
        diffs.append(d)
    cnf.add(diffs)
    with Solver(name=solver, bootstrap_with=cnf.clauses) as sv:
        if conflicts:
            sv.conf_budget(conflicts)
            r = sv.solve_limited()
        else:
            r = sv.solve()
        return None if r is None else (not r)
