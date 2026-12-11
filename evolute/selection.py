"""Redaction-oriented Conflict Graph Coloring (RoCGC) and scoring (Sec. III-C, Eq. 1)."""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Dict, List, Set

import networkx as nx

from .netlist import Circuit
from .splitter import Partition


def conflict_graph(circuit: Circuit, part: Partition) -> nx.Graph:
    """Two sub-circuits conflict iff they are directly connected (either direction)."""
    g = nx.Graph()
    g.add_nodes_from(part.subs)
    for (a, b), w in part.edges(circuit).items():
        if g.has_edge(a, b):
            g[a][b]["w"] += w
        else:
            g.add_edge(a, b, w=w)
    return g


def rocgc(cg: nx.Graph, strategy: str = "DSATUR") -> Dict[int, int]:
    """Proper coloring: sub-circuits in conflict receive different colors."""
    col = nx.greedy_color(cg, strategy=strategy)
    for a, b in cg.edges:
        assert col[a] != col[b]
    return col


def node_connections(circuit: Circuit, part: Partition) -> Dict[int, Dict[int, int]]:
    """conn[k][i] = number of nodes (gates) in sub-circuit i connected with sub-circuit k."""
    fo = circuit.fanouts()
    nodes: Dict[int, Dict[int, Set[str]]] = {k: {} for k in part.subs}
    for k, s in part.subs.items():
        for g in s.gates:
            neigh = list(circuit.gates[g].fanins) + fo.get(g, [])
            for x in neigh:
                i = part.owner.get(x)
                if i is not None and i != k:
                    nodes[k].setdefault(i, set()).add(x)
    return {k: {i: len(v) for i, v in d.items()} for k, d in nodes.items()}


def scores(circuit: Circuit, part: Partition, w_ckt: float = 0.5) -> Dict[int, float]:
    """Eq. (1):

        score_k|j = nodes_total * w_ckt * subckt_connected / n
                    + (1 - w_ckt) * subckt_connected / n * sum_i nodes_connected_i / nodes_ckt_i

    nodes_total      : nodes (gates) of sub-circuit k
    subckt_connected : number of sub-circuits connected to k
    nodes_connected_i: nodes of sub-circuit i connected with k
    nodes_ckt_i      : nodes of sub-circuit i
    n                : number of sub-circuits in iteration j
    """
    n = len(part.subs)
    conn = node_connections(circuit, part)
    out = {}
    for k, s in part.subs.items():
        sc = len(conn[k])
        term1 = s.size * w_ckt * sc / n
        term2 = (1 - w_ckt) * sc / n * sum(c / part.subs[i].size for i, c in conn[k].items())
        out[k] = term1 + term2
    return out


@dataclass
class Selection:
    sids: List[int]
    colors: Dict[int, int]
    scores: Dict[int, float]
    ranked: List[int]


def eligible(circuit: Circuit, part: Partition, max_inputs: int, min_gates: int = 2) -> List[int]:
    """Sub-circuits that can be realised by LUTs of at most ``max_inputs`` select lines.
    Cones with fewer than ``min_gates`` logic gates (NOT/BUF not counted), i.e.
    iter0-style gate-to-LUT locking, are excluded unless min_gates=1."""
    from .lut import lut_support
    out = []
    for k, s in part.subs.items():
        logic = sum(1 for g in s.gates if circuit.gates[g].op not in ("NOT", "BUF"))
        if logic >= min_gates and s.outputs and 1 <= len(lut_support(circuit, s, part)[0]) <= max_inputs:
            out.append(k)
    return out


def ranked_candidates(circuit: Circuit, part: Partition, w_ckt: float = 0.5, max_inputs: int = 8,
                      min_gates: int = 2, strategy: str = "rocgc", seed: int = 0) -> Selection:
    """Sorted list of sub-circuits for redaction (Sec. III-D).

    ``rocgc``  : colour classes are visited from the largest (most non-interfering
                 sub-circuits) to the smallest; inside a class, by descending score.
                 Hence the first |class| picks are pairwise non-adjacent.
    ``score``  : score only (ablation)
    ``random`` : random order (ablation baseline)
    """
    cg = conflict_graph(circuit, part)
    col = rocgc(cg)
    sc = scores(circuit, part, w_ckt)
    elig = eligible(circuit, part, max_inputs, min_gates)
    if strategy == "random":
        rng = random.Random(seed)
        ranked = list(elig)
        rng.shuffle(ranked)
    elif strategy == "score":
        ranked = sorted(elig, key=lambda k: (-sc[k], k))
    elif strategy == "rocgc":
        classes: Dict[int, List[int]] = {}
        for k in elig:
            classes.setdefault(col[k], []).append(k)
        order = sorted(classes, key=lambda c: (-len(classes[c]), c))
        ranked = []
        for c in order:
            ranked += sorted(classes[c], key=lambda k: (-sc[k], k))
    else:
        raise ValueError(strategy)
    return Selection([], col, sc, ranked)


def select(circuit: Circuit, part: Partition, k: int, **kw) -> Selection:
    sel = ranked_candidates(circuit, part, **kw)
    sel.sids = sel.ranked[:k]
    return sel
