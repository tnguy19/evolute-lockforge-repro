import random

from evolute.lut import redact, mux_tree, lut_support, effective_key_bits
from evolute.netlist import Circuit, random_words
from evolute.selection import select
from evolute.splitter import split
from evolute.sat_attack import check_key, apply_key
from evolute.equiv import sim_equivalent


def test_mux_tree_is_universal():
    for n in range(1, 4):
        for f in range(1 << (1 << n)):
            c = Circuit("m", [f"s{i}" for i in range(n)], [f"k{j}" for j in range(1 << n)], ["y"])
            mux_tree(c, "y", c.inputs, c.key_inputs, "t")
            assert sum(1 for g in c.gates.values() if g.op == "MUX") == (1 << n) - 1
            for x in range(1 << n):
                a = {f"s{i}": (x >> i) & 1 for i in range(n)}
                a.update({f"k{j}": (f >> j) & 1 for j in range(1 << n)})
                assert c.eval_outputs(a, 1)[0] == (f >> x) & 1


def test_key_length_and_correct_key(log2s):
    parts = split(log2s, 2)
    for it in (1, 2):
        sel = select(log2s, parts[it], 15)
        red = redact(log2s, parts[it], sel.sids)
        exp = sum(len(parts[it].subs[s].outputs) << len(lut_support(log2s, parts[it].subs[s], parts[it])[0])
                  for s in sel.sids)
        assert red.key_bits == exp == len(red.circuit.key_inputs)
        assert check_key(red.circuit, red.key, log2s) is True
        assert 0 < effective_key_bits(red, log2s) <= red.key_bits
        for sid in sel.sids:                               # original cone removed
            assert not any(g in red.circuit.gates and red.circuit.gates[g].op != "MUX"
                           for g in parts[it].subs[sid].gates)


def test_wrong_key_corrupts(log2s):
    parts = split(log2s, 1)
    red = redact(log2s, parts[1], select(log2s, parts[1], 20).sids)
    rng = random.Random(1)
    corrupt = 0
    for _ in range(10):
        wk = {k: rng.getrandbits(1) for k in red.key}
        if wk == red.key:
            continue
        corrupt += not sim_equivalent(apply_key(red.circuit, wk), log2s, 1024)
    assert corrupt >= 9


def test_support_folds_inverters(log2s):
    """A sub-circuit reading x and NOT x gets one select line, not two."""
    parts = split(log2s, 2)
    for p in parts[1:]:
        for s in p.subs.values():
            sup, trace = lut_support(log2s, s, p)
            assert len(sup) == len(set(r for r, _ in trace.values()))
            assert len(sup) <= len(s.inputs)


def test_single_bit_flip_on_addressed_entry_corrupts(log2s):
    """Flipping one key bit whose LUT entry is addressed by a real input pattern
    changes the circuit output for that pattern (unless the LUT output is masked)."""
    parts = split(log2s, 1)
    red = redact(log2s, parts[1], select(log2s, parts[1], 10).sids)
    rng = random.Random(0)
    x = {n: rng.getrandbits(1) for n in log2s.inputs}
    v = log2s.simulate(x, 1)
    good = log2s.eval_outputs(x, 1)
    corrupted, tried = 0, 0
    kid = 0
    names = red.circuit.key_inputs
    for l in red.luts:
        idx = sum(v[s] << i for i, s in enumerate(l["selects"]))
        for o in range(l["outputs"]):
            k = names[kid + o * (1 << l["inputs"]) + idx]
            wk = dict(red.key); wk[k] ^= 1
            tried += 1
            corrupted += apply_key(red.circuit, wk).eval_outputs(x, 1) != good
        kid += l["outputs"] << l["inputs"]
    assert tried == sum(l["outputs"] for l in red.luts)
    assert corrupted >= tried // 2      # most LUT outputs are observable at the primary outputs


def test_all_subcircuits_redactable_together(log2s):
    """Redacting every eligible sub-circuit at once (neighbours included) must keep the
    netlist well-formed and the correct key functional (regression: inverter tracing)."""
    from evolute.selection import eligible
    parts = split(log2s, 2)
    for it in (1, 2):
        sids = eligible(log2s, parts[it], 8)
        red = redact(log2s, parts[it], sids)
        assert check_key(red.circuit, red.key, log2s) is True


def test_fold_outputs_keeps_function_and_shrinks_key(log2s):
    """Outputs with an identical or complemented truth table (e.g. d and NOT d) are
    counted; folding them into BUF/NOT keeps the correct key functional and removes
    exactly those LUTs from the key."""
    parts = split(log2s, 1)
    sids = select(log2s, parts[1], 60).sids
    plain = redact(log2s, parts[1], sids)
    folded = redact(log2s, parts[1], sids, fold_outputs=True)
    red = sum(l["redundant_outputs"] for l in plain.luts)
    assert red > 0
    assert folded.key_bits == sum((l["outputs_total"] - l["redundant_outputs"]) << l["inputs"] for l in plain.luts)
    assert folded.key_bits < plain.key_bits
    assert check_key(folded.circuit, folded.key, log2s)
    assert sim_equivalent(apply_key(folded.circuit, folded.key), log2s, 2048)
