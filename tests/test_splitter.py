from evolute.splitter import split, verify_structure, reassemble, iter0, split_iteration
from evolute.equiv import equivalent, sim_equivalent


def test_c17_iterations(c17):
    parts = split(c17)
    assert len(parts[0]) == len(c17.gates)          # iter0: one gate per sub-circuit (c17 has no inverters)
    assert len(parts[-1]) == 1                       # iterN: whole IP
    sizes = [len(p) for p in parts]
    assert sizes == sorted(sizes, reverse=True)      # fine -> coarse
    for p in parts:
        verify_structure(c17, p)
        assert equivalent(reassemble(c17, p), c17)


def test_each_subcircuit_processed_once(log2s):
    p0 = iter0(log2s)
    p1 = split_iteration(log2s, p0)
    # iter0 = one logic gate (+ the inverters it drives) per sub-circuit
    assert all(sum(log2s.gates[g].op not in ("NOT", "BUF") for g in s.gates) <= 1 for s in p0.subs.values())
    # pairwise merging: every new sub-circuit is made of at most 2 old ones
    old = {g: sid for sid, s in p0.subs.items() for g in s.gates}
    assert all(len({old[g] for g in s.gates}) <= 2 for s in p1.subs.values())
    assert len(p1) >= len(p0) / 2


def test_boundaries_and_function(log2s):
    parts = split(log2s, 3)
    for p in parts[1:]:
        verify_structure(log2s, p)
        assert sim_equivalent(reassemble(log2s, p), log2s, 2048)
        for s in p.subs.values():
            fo = log2s.fanouts()
            for o in s.outputs:   # boundary out-node: drives another sub-circuit or a PO
                assert o in log2s.outputs or any(p.owner[x] != s.sid for x in fo[o])
            for i in s.inputs:    # boundary in-node: driven outside
                assert p.owner.get(i) != s.sid


def test_reassembly_formally_identical_all_levels(log2s, mults):
    """Every level iter1..iterN of two benchmarks: the reassembled top-level netlist is
    gate-for-gate the original (formal, no SAT budget); a single changed gate is caught."""
    from evolute.splitter import reassembly_isomorphic
    from evolute.netlist import Gate
    for c in (log2s, mults):
        parts = split(c)
        for p in parts[1:]:
            assert reassembly_isomorphic(c, p)
        p = parts[1]
        top = reassemble(c, p)
        n = next(n for n, g in top.gates.items() if g.op == "AND" and "__" in n)
        g = top.gates[n]
        top.gates[n] = Gate("OR", g.fanins)
        assert not reassembly_isomorphic(c, p, top)
