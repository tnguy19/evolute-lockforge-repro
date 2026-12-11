import random

from evolute.io import read_bench, write_bench, write_verilog, read_aiger
from evolute.netlist import random_words
from evolute.equiv import sim_equivalent
from conftest import ROOT


def test_c17_truth(c17):
    # G22 = NAND(NAND(G1,G3), NAND(G2, NAND(G3,G6)))
    for p in range(32):
        x = {n: (p >> i) & 1 for i, n in enumerate(c17.inputs)}
        out = c17.eval_outputs(x, 1)
        g1, g2, g3, g6, g7 = (x[n] for n in ["G1", "G2", "G3", "G6", "G7"])
        g10 = 1 - (g1 & g3); g11 = 1 - (g3 & g6); g16 = 1 - (g2 & g11); g19 = 1 - (g11 & g7)
        assert out == [1 - (g10 & g16), 1 - (g16 & g19)]


def test_bench_roundtrip(tmp_path, log2s):
    p = tmp_path / "x.bench"
    write_bench(log2s, p)
    assert sim_equivalent(read_bench(p), log2s)


def test_epfl_aiger_headers():
    # sizes of the original EPFL benchmarks used in the paper (Tab. I)
    exp = {"sin": (24, 25), "square": (64, 128), "multiplier": (128, 128), "log2": (32, 32), "arbiter": (256, 129)}
    for name, (i, o) in exp.items():
        c = read_aiger(ROOT / f"benchmarks/epfl/{name}.aig")
        assert (len(c.inputs), len(c.outputs)) == (i, o)


def test_verilog_writer(log2s):
    v = write_verilog(log2s)
    assert v.startswith("module") and "endmodule" in v
