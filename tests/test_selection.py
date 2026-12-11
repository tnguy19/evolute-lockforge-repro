import pytest

from evolute.netlist import Circuit
from evolute.splitter import Partition, SubCircuit, define_boundaries, split
from evolute.selection import conflict_graph, rocgc, scores, select, ranked_candidates


def _toy():
    # a -> g1 -> g2 ; g2 -> g3 ; g2 -> g4 ; sub-circuits: {g1}, {g2}, {g3, g4}
    c = Circuit("toy", ["a", "b"], [], ["g3", "g4"])
    c.add_gate("g1", "AND", ["a", "b"])
    c.add_gate("g2", "NOT", ["g1"])
    c.add_gate("g3", "OR", ["g2", "a"])
    c.add_gate("g4", "AND", ["g2", "b"])
    subs = {0: SubCircuit(0, {"g1"}), 1: SubCircuit(1, {"g2"}), 2: SubCircuit(2, {"g3", "g4"})}
    owner = {"g1": 0, "g2": 1, "g3": 2, "g4": 2}
    define_boundaries(c, subs, owner)
    return c, Partition(1, subs, owner)


def test_eq1_by_hand():
    c, p = _toy()
    w = 0.3
    s = scores(c, p, w)
    n = 3
    # sub 1 ({g2}): connected to sub0 (1 node g1) and sub2 (2 nodes g3,g4)
    exp1 = 1 * w * 2 / n + (1 - w) * 2 / n * (1 / 1 + 2 / 2)
    assert s[1] == pytest.approx(exp1)
    # sub 2 ({g3,g4}): connected to sub1 only, 1 node of 1
    exp2 = 2 * w * 1 / n + (1 - w) * 1 / n * (1 / 1)
    assert s[2] == pytest.approx(exp2)


def test_conflict_is_direct_connection():
    c, p = _toy()
    g = conflict_graph(c, p)
    assert set(map(frozenset, g.edges)) == {frozenset({0, 1}), frozenset({1, 2})}
    col = rocgc(g)
    assert col[0] != col[1] and col[1] != col[2]


def test_rocgc_prefers_non_interfering(log2s):
    parts = split(log2s, 1)
    sel = ranked_candidates(log2s, parts[1], max_inputs=8)
    edges = set(parts[1].edges(log2s))
    first_class = [k for k in sel.ranked if sel.colors[k] == sel.colors[sel.ranked[0]]]
    for i, a in enumerate(first_class):
        for b in first_class[i + 1:]:
            assert (a, b) not in edges and (b, a) not in edges
    # within a colour class the order follows the Eq. (1) score
    sc = [sel.scores[k] for k in first_class]
    assert sc == sorted(sc, reverse=True)


def test_random_strategy_differs(log2s):
    parts = split(log2s, 1)
    a = select(log2s, parts[1], 20, strategy="rocgc").sids
    b = select(log2s, parts[1], 20, strategy="random", seed=3).sids
    assert a != b
