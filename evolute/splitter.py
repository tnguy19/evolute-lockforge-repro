"""Graph-based circuit splitter (EvoLUTe Sec. III-B, Alg. 1).

``iter0``  : every gate is its own sub-circuit (finest granularity, = gate-to-LUT locking)
``iter j`` : every sub-circuit of ``iter j-1`` that is not yet processed is merged
             with the adjacent, still unprocessed sub-circuit of *minimum connection
             category* (``GetMinConnectCate``); both are then marked processed, so each
             sub-circuit is touched at most once per iteration (the paper's O(n) counts
             these visits).  Each visit also scores its candidate partners with
             ``_merged_ports`` (O(|a|+|b|) ports), so the real cost per iteration is
             O(sum over sub-circuits of degree x size), near-linear on these netlists.
``iterN``  : the whole IP is one sub-circuit (= eFPGA-style coarse redaction).

After every iteration the boundary nodes are (re)defined (Alg. 1 l.10-16): a
net driven inside sub-circuit *s* that fans out to another sub-circuit (or is a
primary output) becomes an output port of *s*; a fan-in net driven outside *s*
becomes an input port.

``GetMinConnectCate`` is not formally defined in the paper.  We pick, among the
adjacent unprocessed sub-circuits whose merge keeps the sub-circuit graph acyclic
(required so that a sub-circuit can later be replaced by a LUT), the one that
minimises the merged sub-circuit's number of *ports* (inputs + outputs); ties are
broken by the smaller gate count and then by id, which keeps granularity
balanced and the result deterministic.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple

from .netlist import Circuit


@dataclass
class SubCircuit:
    sid: int
    gates: Set[str]
    inputs: List[str] = field(default_factory=list)    # boundary in-nodes (nets)
    outputs: List[str] = field(default_factory=list)   # boundary out-nodes (nets)

    @property
    def size(self) -> int:
        return len(self.gates)


@dataclass
class Partition:
    """One splitter iteration: a set of sub-circuits that covers every gate once."""
    iteration: int
    subs: Dict[int, SubCircuit]
    owner: Dict[str, int]                     # gate -> sid

    def __len__(self):
        return len(self.subs)

    def edges(self, circuit: Circuit) -> Dict[Tuple[int, int], int]:
        """Directed sub-circuit graph: (src_sid, dst_sid) -> number of gate-level edges."""
        e: Dict[Tuple[int, int], int] = {}
        for n, g in circuit.gates.items():
            d = self.owner[n]
            for f in set(g.fanins):
                s = self.owner.get(f)
                if s is not None and s != d:
                    e[(s, d)] = e.get((s, d), 0) + 1
        return e


# --------------------------------------------------------------------------- utils
def define_boundaries(circuit: Circuit, subs: Dict[int, SubCircuit], owner: Dict[str, int]):
    """Alg. 1 lines 10-16: NewInNode / DefOutNode for every category."""
    outs = set(circuit.outputs)
    fo = circuit.fanouts()
    for s in subs.values():
        ins, seen = [], set()
        o = []
        for n in sorted(s.gates):
            for f in circuit.gates[n].fanins:
                if owner.get(f) != s.sid and f not in seen:       # fan-in from another category
                    seen.add(f)
                    ins.append(f)
            if n in outs or any(owner.get(x) != s.sid for x in fo.get(n, [])):
                o.append(n)                                       # fan-out to another category
        s.inputs, s.outputs = ins, o


def iter0(circuit: Circuit, absorb_inverters: bool = True) -> Partition:
    """One logic gate per sub-circuit.

    With ``absorb_inverters`` (default) a NOT gate is not a gate of its own: as in an
    AIG, where complemented edges are free, it is grouped with the gate that drives
    it (or, for an inverted primary input, with its single consumer).  BUF gates
    are grouped with their driver as well.  This keeps iter0 a true gate-level
    split (``iter0`` = gate-to-LUT locking) instead of counting inverters as gates.
    """
    order = circuit.topo_order()
    fo = circuit.fanouts()
    home: Dict[str, str] = {}
    if absorb_inverters:
        for n in order:
            g = circuit.gates[n]
            if g.op in ("NOT", "BUF"):
                src = g.fanins[0]
                if src in circuit.gates:
                    home[n] = home.get(src, src)
                elif len(fo.get(n, [])) == 1 and fo[n][0] in circuit.gates and \
                        circuit.gates[fo[n][0]].op not in ("NOT", "BUF"):
                    home[n] = fo[n][0]
    subs, owner = {}, {}
    for n in order:
        if n in home:
            continue
        sid = len(subs)
        subs[sid] = SubCircuit(sid, {n})
        owner[n] = sid
    for n, h in home.items():
        sid = owner[h]
        subs[sid].gates.add(n)
        owner[n] = sid
    define_boundaries(circuit, subs, owner)
    return Partition(0, subs, owner)


def _merged_ports(circuit, fo, outs, a: SubCircuit, b: SubCircuit) -> int:
    gates = a.gates | b.gates
    ins = set()
    for n in gates:
        for f in circuit.gates[n].fanins:
            if f not in gates:
                ins.add(f)
    o = 0
    for n in gates:
        if n in outs or any(x not in gates for x in fo.get(n, [])):
            o += 1
    return len(ins) + o


def _quotient_rank(subs, succ, pred, lo) -> Dict[int, int]:
    """Topological rank of the sub-circuit graph (Kahn, ties broken by gate order)."""
    import heapq
    indeg = {s: len(pred[s]) for s in subs}
    h = [(lo[s], s) for s, d in indeg.items() if d == 0]
    heapq.heapify(h)
    rank, r = {}, 0
    while h:
        _, a = heapq.heappop(h)
        rank[a] = r
        r += 1
        for b in succ[a]:
            indeg[b] -= 1
            if indeg[b] == 0:
                heapq.heappush(h, (lo[b], b))
    if len(rank) != len(subs):
        raise ValueError("sub-circuit graph is cyclic")
    return rank


def split_iteration(circuit: Circuit, prev: Partition) -> Partition:
    """One iteration of Alg. 1 (pairwise merge of unprocessed neighbours).

    Acyclicity is guaranteed without any path search: we keep a valid
    topological rank of the sub-circuit graph and merge an edge ``a -> b`` only if
    every other predecessor of ``b`` ranks before ``a`` (merged node takes
    ``rank[a]``) or every other successor of ``a`` ranks after ``b`` (merged node
    takes ``rank[b]``).  Either condition implies there is no second path
    ``a -> x -> ... -> b`` and keeps the ranking valid, so each candidate costs
    O(degree) for the loop check; port counting adds O(|a|+|b|) per candidate (see
    the module docstring: O(n) visits, not O(n) work).
    """
    topo = {n: i for i, n in enumerate(circuit.topo_order())}
    fo = circuit.fanouts()
    outs = set(circuit.outputs)
    owner = dict(prev.owner)
    subs = {sid: SubCircuit(sid, set(s.gates)) for sid, s in prev.subs.items()}
    succ: Dict[int, Set[int]] = {s: set() for s in subs}
    pred: Dict[int, Set[int]] = {s: set() for s in subs}
    for (a, b) in prev.edges(circuit):
        succ[a].add(b)
        pred[b].add(a)
    lo = {sid: min(topo[g] for g in s.gates) for sid, s in subs.items()}
    rank = _quotient_rank(subs, succ, pred, lo)

    def merge_rank(a: int, b: int):
        """Rank for merged a->b, or None if the merge could create a cycle."""
        if all(rank[p] < rank[a] for p in pred[b] if p != a):
            return rank[a]
        if all(rank[x] > rank[b] for x in succ[a] if x != b):
            return rank[b]
        return None

    processed: Set[int] = set()
    for sid in sorted(subs, key=lambda s: rank[s]):     # each sub-circuit at most once
        if sid in processed or sid not in subs:
            continue
        processed.add(sid)
        best, best_key, best_rank = None, None, None
        for nb in succ[sid] | pred[sid]:                # adjacent categories
            if nb in processed:
                continue
            a, b = (sid, nb) if nb in succ[sid] else (nb, sid)
            r = merge_rank(a, b)
            if r is None:
                continue
            key = (_merged_ports(circuit, fo, outs, subs[sid], subs[nb]),
                   subs[sid].size + subs[nb].size, nb)
            if best_key is None or key < best_key:
                best, best_key, best_rank = nb, key, r
        if best is None:
            continue
        processed.add(best)
        s, t = subs[sid], subs.pop(best)                # merge best into sid
        s.gates |= t.gates
        for g in t.gates:
            owner[g] = sid
        for x in succ.pop(best):
            pred[x].discard(best)
            if x != sid:
                succ[sid].add(x); pred[x].add(sid)
        for x in pred.pop(best):
            succ[x].discard(best)
            if x != sid:
                pred[sid].add(x); succ[x].add(sid)
        succ[sid].discard(sid); pred[sid].discard(sid)
        lo[sid] = min(lo[sid], lo.pop(best))
        rank[sid] = best_rank
        rank.pop(best)
    new_subs, new_owner = {}, {}
    for i, sid in enumerate(sorted(subs, key=lambda s: rank[s])):   # renumber deterministically
        new_subs[i] = SubCircuit(i, subs[sid].gates)
        for g in subs[sid].gates:
            new_owner[g] = i
    define_boundaries(circuit, new_subs, new_owner)
    return Partition(prev.iteration + 1, new_subs, new_owner)


def split(circuit: Circuit, iterations: int | None = None, absorb_inverters: bool = True) -> List[Partition]:
    """Run Alg. 1 from iter0 until ``iterations`` or until no further merge (iterN)."""
    parts = [iter0(circuit, absorb_inverters)]
    while iterations is None or len(parts) <= iterations:
        nxt = split_iteration(circuit, parts[-1])
        if len(nxt) == len(parts[-1]):
            break
        parts.append(nxt)
        if len(nxt) == 1:
            break
    return parts


# ------------------------------------------------------------------- verification
def verify_structure(circuit: Circuit, part: Partition):
    """Every gate in exactly one sub-circuit, ports consistent, sub-circuit DAG acyclic."""
    seen = set()
    for s in part.subs.values():
        assert s.gates, "empty sub-circuit"
        assert not (s.gates & seen), "gate in two sub-circuits"
        seen |= s.gates
        for i in s.inputs:
            assert part.owner.get(i) != s.sid
        for o in s.outputs:
            assert o in s.gates
    assert seen == set(circuit.gates), "partition does not cover the circuit"
    # acyclicity of the quotient graph (Kahn)
    e = part.edges(circuit)
    indeg = {s: 0 for s in part.subs}
    adj: Dict[int, List[int]] = {s: [] for s in part.subs}
    for (a, b) in e:
        adj[a].append(b)
        indeg[b] += 1
    q = [s for s, d in indeg.items() if d == 0]
    cnt = 0
    while q:
        a = q.pop()
        cnt += 1
        for b in adj[a]:
            indeg[b] -= 1
            if indeg[b] == 0:
                q.append(b)
    assert cnt == len(part.subs), "cycle between sub-circuits"
    return True


def reassemble(circuit: Circuit, part: Partition) -> Circuit:
    """Build the top-level netlist that instantiates every sub-circuit as a
    separate module instance (internal nets renamed ``sc<id>__<net>``) and wires
    the instances through their boundary ports only."""
    top = Circuit(circuit.name + f"_iter{part.iteration}_top", list(circuit.inputs), list(circuit.key_inputs),
                  list(circuit.outputs))
    port_net = {}                 # out-port net name -> top-level wire
    for s in part.subs.values():
        for o in s.outputs:
            port_net[o] = o       # keep port names at top level
    for s in part.subs.values():
        local = {}
        for i in s.inputs:
            local[i] = i          # input pins connected to top-level wire of the same name
        for g in s.gates:
            local[g] = f"sc{s.sid}__{g}"
        for g in s.gates:
            gt = circuit.gates[g]
            top.add_gate(local[g], gt.op, [local[f] for f in gt.fanins])
        for o in s.outputs:
            top.add_gate(o, "BUF", [local[o]])
    top.check()
    return top


def reassembly_isomorphic(circuit: Circuit, part: Partition, top: Circuit | None = None) -> bool:
    """Formal (structural) proof that ``reassemble`` preserves the design: after removing
    the port buffers and mapping every instance net ``sc<id>__g`` back to ``g``, the
    top-level netlist must contain exactly the original gates with the same op and the
    same fan-ins.  Identical netlists are trivially equivalent, so this holds for every
    level of every benchmark, with no SAT budget (a miter on a multiplier may not finish)."""
    top = top or reassemble(circuit, part)
    alias = {}
    for n, g in top.gates.items():
        if n.startswith("sc") and "__" in n:
            alias[n] = n.split("__", 1)[1]
    seen = set()
    for n, g in top.gates.items():
        if n in alias:
            orig = alias[n]
            og = circuit.gates.get(orig)
            if og is None or og.op != g.op or tuple(alias.get(f, f) for f in g.fanins) != tuple(og.fanins):
                return False
            if part.owner[orig] != int(n[2:].split("__", 1)[0]):
                return False
            seen.add(orig)
        else:                                   # port buffer: out-port wire -> instance net
            if g.op != "BUF" or len(g.fanins) != 1 or alias.get(g.fanins[0]) != n:
                return False
    return seen == set(circuit.gates)
