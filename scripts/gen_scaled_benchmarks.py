"""Generate scaled-down, open-source stand-ins for the EPFL benchmarks used by EvoLUTe.

Why: the paper runs SAT attacks for up to 24 h on a 32-core Xeon on the full EPFL
circuits (5k-32k AND nodes).  In our container a single SAT attack on the full
`sin` already exceeds minutes for 5 LUTs, so the k-sweep would never finish.
These generators keep the *same function families* (sine, square, multiplier,
log2, round-robin arbiter) at reduced bit-widths and are synthesised with the
open-source Yosys/ABC flow into AIGER, exactly the format of the EPFL suite.

The full EPFL AIGER files are in benchmarks/epfl and are used for the split /
area / key-size part of the experiments (and for SAT if you raise the timeout).

usage: python scripts/gen_scaled_benchmarks.py [outdir]
"""
import subprocess
import sys
import tempfile
from pathlib import Path


def sine(n=12):
    # fixed-point sin(x) ~ x - x^3/6 for x in [0,1): same arithmetic family as EPFL `sin`
    return f"""module sin_s(input [{n-1}:0] x, output [{n}:0] y);
  wire [{2*n-1}:0] x2 = x * x;
  wire [{3*n-1}:0] x3 = x2 * x;
  wire [{n-1}:0] c = x3[{3*n-1}:{2*n}] / 6;
  assign y = {{1'b0, x}} - c;
endmodule
"""


def log2v(n=24, nfrac=10):
    # integer part = index of the leading one, fraction = the next nfrac bits (mantissa)
    ni = (n - 1).bit_length()
    return f"""module log2_s(input [{n-1}:0] x, output reg [{ni + nfrac - 1}:0] y);
  integer i; reg [{ni-1}:0] e; reg [{n-1}:0] m;
  always @(*) begin
    e = 0;
    for (i = 0; i < {n}; i = i + 1) if (x[i]) e = i;
    m = x << ({n-1} - e);
    y = {{e, m[{n-2}:{n-1-nfrac}]}};
  end
endmodule
"""


def square(n=16):
    return f"module square_s(input [{n-1}:0] a, output [{2*n-1}:0] y); assign y = a*a; endmodule\n"


def multiplier(n=10):
    return f"module multiplier_s(input [{n-1}:0] a, input [{n-1}:0] b, output [{2*n-1}:0] y); assign y = a*b; endmodule\n"


def arbiter(n=32):
    # round-robin arbiter: grant the first request at or after the one-hot priority pointer
    return f"""module arbiter_s(input [{n-1}:0] req, input [{n-1}:0] ptr, output reg [{n-1}:0] gnt, output any);
  integer i, j; reg done;
  assign any = |req;
  always @(*) begin
    gnt = 0; done = 0;
    for (i = 0; i < {n}; i = i + 1)
      if (ptr[i])
        for (j = 0; j < {n}; j = j + 1)
          if (!done && req[(i + j) % {n}]) begin gnt[(i + j) % {n}] = 1; done = 1; end
  end
endmodule
"""


GENS = {"sin_s": sine, "square_s": square, "multiplier_s": multiplier, "log2_s": log2v, "arbiter_s": arbiter}


def synth_to_aiger(verilog: str, top: str, out: Path, yosys="yowasp-yosys"):
    with tempfile.TemporaryDirectory() as d:
        v = Path(d) / f"{top}.v"
        v.write_text(verilog)
        # yowasp-yosys (WebAssembly) only sees the working directory -> use relative paths
        subprocess.run([yosys, "-q", "-p", f"read_verilog {v.name}; synth -flatten -top {top}; abc -g AND; "
                        f"aigmap; opt_clean; write_aiger -symbols out.aig"], check=True, cwd=d)
        out.write_bytes((Path(d) / "out.aig").read_bytes())


if __name__ == "__main__":
    outdir = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "benchmarks" / "scaled")
    outdir.mkdir(parents=True, exist_ok=True)
    for top, g in GENS.items():
        src = g()
        (outdir / f"{top}.v").write_text(src)
        synth_to_aiger(src, top, outdir / f"{top}.aig")
        print("wrote", outdir / f"{top}.aig")
