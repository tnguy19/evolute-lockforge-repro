"""Oracle-guided SAT attack (Subramanyan, Ray, Malik -- HOST 2015).

Threat model of EvoLUTe Sec. II-A: the attacker owns the redacted netlist and
a functional (unlocked) chip used as an input/output oracle.

Implementation notes
--------------------
* Only the transitive fan-out of the key inputs ("key cone") is duplicated in
  the miter; the key-independent logic is shared.
* For each distinguishing input pattern (DIP) the key-independent nets are
  constants (simulation) and these constants are propagated *forward* through the
  key cone (``cnf.encode_simplified``): LUT MUX trees whose selects are decided
  collapse to the addressed key bit, decided gates vanish.  Each DIP therefore
  adds only the part of the two key-cone copies that still depends on the key.
  Both optimisations are exact: they do not change the set of surviving keys.
* The solver is interrupted after ``timeout`` seconds (EvoLUTe used 24 h on a
  32-core Xeon; this is configurable and recorded in every result).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from pysat.solvers import Solver

from .cnf import CNF, encode, encode_simplified
from .netlist import Circuit


@dataclass
class AttackResult:
    status: str                      # "broken" | "timeout"
    seconds: float
    iterations: int
    key: Optional[Dict[str, int]] = None
    key_correct: Optional[bool] = None
    notes: List[str] = field(default_factory=list)

    def as_dict(self):
        """``key_correct``: True = recovered key formally equivalent, False = wrong,
        None = equal on 4096 random patterns but formal check undecided in budget."""
        return {"status": self.status, "seconds": round(self.seconds, 3), "iterations": self.iterations,
                "key_correct": self.key_correct, "notes": self.notes}


def key_cone(c: Circuit) -> set:
    fo = c.fanouts()
    seen = set()
    stack = list(c.key_inputs)
    while stack:
        n = stack.pop()
        for s in fo.get(n, []):
            if s not in seen:
                seen.add(s)
                stack.append(s)
    return seen


def oracle_from_circuit(orig: Circuit) -> Callable[[Dict[str, int]], List[int]]:
    order = orig.topo_order()

    def q(x: Dict[str, int]) -> List[int]:
        return [v & 1 for v in orig.eval_outputs(x, 1, order)]
    return q


def sat_attack(locked: Circuit, oracle: Callable[[Dict[str, int]], List[int]], timeout: float = 60.0,
               solver_name: str = "g4", verify_with: Circuit | None = None, seed: int = 0,
               correct_key: Dict[str, int] | None = None) -> AttackResult:
    """Run the attack.  If ``correct_key`` is given (the defender's evaluation), the
    recovered key is checked formally against it with :func:`equiv.keys_equivalent`;
    otherwise it is checked against ``verify_with`` (simulation + budgeted miter)."""
    t0 = time.time()
    order = locked.topo_order()
    kc = key_cone(locked)
    kc_order = [n for n in order if n in kc]
    out_idx = [i for i, o in enumerate(locked.outputs) if o in kc]
    if not locked.key_inputs or not out_idx:
        return AttackResult("broken", time.time() - t0, 0, {k: 0 for k in locked.key_inputs}, None,
                            ["no key-dependent outputs"])
    # shared (key-independent) logic feeding the key cone
    need = set()
    stack = [f for n in kc_order for f in locked.gates[n].fanins if f not in kc]
    while stack:
        n = stack.pop()
        if n in need or n not in locked.gates:
            continue
        need.add(n)
        stack.extend(f for f in locked.gates[n].fanins)
    cnf = CNF()
    X = {n: cnf.new() for n in locked.inputs}
    K1 = {k: cnf.new() for k in locked.key_inputs}
    K2 = {k: cnf.new() for k in locked.key_inputs}
    shared = dict(X)
    encode(locked, cnf, shared, order, gates=need)
    m1 = dict(shared); m1.update(K1)
    m2 = dict(shared); m2.update(K2)
    encode(locked, cnf, m1, kc_order, gates=kc)
    encode(locked, cnf, m2, kc_order, gates=kc)
    diffs = []
    for i in out_idx:
        o = locked.outputs[i]
        d = cnf.new()
        a, b = m1[o], m2[o]
        cnf.add([-d, a, b]); cnf.add([-d, -a, -b]); cnf.add([d, -a, b]); cnf.add([d, a, -b])
        diffs.append(d)
    act = cnf.new()
    cnf.add([-act] + diffs)

    s = Solver(name=solver_name, bootstrap_with=cnf.clauses)
    cnf.clauses = []
    timed_out = {"v": False}

    def _stop():
        timed_out["v"] = True
        s.interrupt()

    timer = threading.Timer(max(0.0, timeout - (time.time() - t0)), _stop)
    timer.start()
    it = 0
    status = "broken"
    try:
        while True:
            r = s.solve_limited(assumptions=[act], expect_interrupt=True)
            if r is False:          # no DIP left: attack succeeded (even if the timer fired meanwhile)
                break
            if r is None or timed_out["v"]:
                status = "timeout"
                break
            model = s.get_model()
            mv = set(l for l in model if l > 0)
            x = {n: int(X[n] in mv) for n in locked.inputs}
            y = oracle(x)
            it += 1
            # constant-propagate this DIP: key-independent nets are constants, and the
            # constants are propagated forward through the key cone (encode_simplified)
            vals = locked.simulate({**x, **{k: 0 for k in locked.key_inputs}}, 1, order)
            base_const = {n: v & 1 for n, v in vals.items() if n not in kc and n not in K1}
            for K in (K1, K2):
                lits, const = encode_simplified(locked, cnf, dict(K), dict(base_const), kc_order, kc)
                for i in out_idx:
                    o = locked.outputs[i]
                    if o in const:
                        if const[o] != y[i]:
                            raise AssertionError("constant propagation contradicts the oracle")
                        continue
                    cnf.add([lits[o] if y[i] else -lits[o]])
            # new clauses only (cnf.top keeps growing; pysat accepts new vars)
            for cl in cnf.clauses:
                s.add_clause(cl)
            cnf.clauses = []
            if time.time() - t0 > timeout:
                status = "timeout"
                break
    finally:
        timer.cancel()
    res = AttackResult(status, time.time() - t0, it)
    if status == "broken":
        # key extraction: any key consistent with all DIP constraints (bounded)
        s.conf_budget(2_000_000)
        r = s.solve_limited()
        if r:
            model = set(l for l in s.get_model() if l > 0)
            res.key = {k: int(K1[k] in model) for k in locked.key_inputs}
            if correct_key is not None:
                from .equiv import keys_equivalent, sim_equivalent
                ok = True
                if verify_with is not None:
                    ok = sim_equivalent(apply_key(locked, res.key), verify_with, 4096, seed)
                res.key_correct = False if not ok else keys_equivalent(locked, res.key, correct_key)
            elif verify_with is not None:
                res.key_correct = check_key(locked, res.key, verify_with, seed=seed)
        else:
            res.notes.append("key extraction did not finish within its conflict budget")
    s.delete()
    return res


def apply_key(locked: Circuit, key: Dict[str, int]) -> Circuit:
    """Return a key-free circuit with the key bits tied to constants."""
    c = locked.copy(locked.name + "_unlocked")
    for k in c.key_inputs:
        c.add_gate(k, "CONST1" if key[k] else "CONST0", [])
    c.key_inputs = []
    return c


def check_key(locked: Circuit, key: Dict[str, int], orig: Circuit, nbits: int = 4096,
              formal: bool = True, seed: int = 0, conflicts: int | None = 50000):
    """Random simulation followed by a budgeted SAT miter.  None = equal on all simulated
    patterns but formally undecided within the conflict budget."""
    from .equiv import equivalent
    return equivalent(apply_key(locked, key), orig, nbits=nbits, formal=formal, seed=seed, conflicts=conflicts)
