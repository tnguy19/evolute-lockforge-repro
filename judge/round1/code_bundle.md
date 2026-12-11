# Code bundle for the LLM-B judge (code + execution logs only)
Files: evolute/__init__.py, evolute/__main__.py, evolute/area.py, evolute/backends.py, evolute/cnf.py, evolute/efpga.py, evolute/equiv.py, evolute/io.py, evolute/lut.py, evolute/netlist.py, evolute/pipeline.py, evolute/sat_attack.py, evolute/selection.py, evolute/splitter.py, scripts/ablation_selection.py, scripts/gen_scaled_benchmarks.py, scripts/make_judge_bundle.py, scripts/make_tables.py, tests/conftest.py, tests/test_attack_efpga.py, tests/test_lut_redaction.py, tests/test_netlist_io.py, tests/test_pipeline.py, tests/test_selection.py, tests/test_splitter.py

## FILE: evolute/__init__.py

```python
"""EvoLUTe reproduction: LUT-based fine-grained IP redaction (Guo et al., DATE 2023)."""
__version__ = "1.0.0"
```

## FILE: evolute/__main__.py

```python
"""Command line entry point.

  python -m evolute redact  BENCH --iter 1 --k 25 --out locked.bench
  python -m evolute split   BENCH --iters 3
  python -m evolute attack  LOCKED.bench ORACLE --timeout 60
  python -m evolute table2  BENCH [BENCH ...] --timeout 120 --out results/run.json
"""
import argparse
import json
import sys
from pathlib import Path

from . import backends
from .io import write_bench, write_verilog
from .lut import redact
from .pipeline import Config, run_benchmark
from .sat_attack import check_key, oracle_from_circuit, sat_attack
from .selection import select
from .splitter import split


def main(argv=None):
    ap = argparse.ArgumentParser(prog="evolute")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("split"); s.add_argument("bench"); s.add_argument("--iters", type=int, default=3)
    r = sp.add_parser("redact"); r.add_argument("bench"); r.add_argument("--iter", type=int, default=1)
    r.add_argument("--k", type=int, default=25); r.add_argument("--w-ckt", type=float, default=0.5)
    r.add_argument("--max-inputs", type=int, default=8); r.add_argument("--strategy", default="rocgc")
    r.add_argument("--out", required=True); r.add_argument("--key-out")
    a = sp.add_parser("attack"); a.add_argument("locked"); a.add_argument("oracle")
    a.add_argument("--timeout", type=float, default=60)
    t = sp.add_parser("table2"); t.add_argument("bench", nargs="+")
    t.add_argument("--iters", type=int, nargs="+", default=[1, 2])
    t.add_argument("--ks", type=int, nargs="+", default=[5, 25, 30, 35, 60, 90, 150])
    t.add_argument("--timeout", type=float, default=60); t.add_argument("--area", default="yosys")
    t.add_argument("--efpga", default="python"); t.add_argument("--attack", default="pysat")
    t.add_argument("--strategy", default="rocgc"); t.add_argument("--max-inputs", type=int, default=8)
    t.add_argument("--w-ckt", type=float, default=0.5); t.add_argument("--no-stop", action="store_true")
    t.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    if args.cmd == "split":
        c = backends.load_benchmark(args.bench)
        for p in split(c, args.iters):
            sizes = [s.size for s in p.subs.values()]
            print(f"iter{p.iteration}: {len(p)} sub-circuits, gates/sub-circuit min={min(sizes)} max={max(sizes)}")
    elif args.cmd == "redact":
        c = backends.load_benchmark(args.bench)
        parts = split(c, args.iter)
        sel = select(c, parts[args.iter], args.k, w_ckt=args.w_ckt, max_inputs=args.max_inputs,
                     strategy=args.strategy)
        red = redact(c, parts[args.iter], sel.sids)
        (write_verilog if args.out.endswith(".v") else write_bench)(red.circuit, args.out)
        key = "".join(str(red.key[k]) for k in red.circuit.key_inputs)
        Path(args.key_out or args.out + ".key").write_text(key + "\n")
        print(f"redacted {len(sel.sids)} sub-circuits, key bits={red.key_bits}, "
              f"correct key equivalent={check_key(red.circuit, red.key, c)}")
    elif args.cmd == "attack":
        L = backends.load_benchmark(args.locked)
        O = backends.load_benchmark(args.oracle)
        res = sat_attack(L, oracle_from_circuit(O), timeout=args.timeout, verify_with=O)
        print(json.dumps(res.as_dict()))
    elif args.cmd == "table2":
        cfg = Config(iterations=args.iters, ks=args.ks, timeout=args.timeout, area=args.area, efpga=args.efpga,
                     attack=args.attack, strategy=args.strategy, max_inputs=args.max_inputs, w_ckt=args.w_ckt,
                     stop_at_timeout=not args.no_stop)
        out = []
        for b in args.bench:
            out.append(run_benchmark(Path(b).stem, backends.load_benchmark(b), cfg,
                                     log=lambda m: print(m, flush=True)))
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

## FILE: evolute/area.py

```python
"""Area back-ends (pluggable).  EvoLUTe reports area from a commercial synthesis
flow with a proprietary standard-cell library; neither is available here.

Back-ends
---------
``unit``      : pure-Python model -- every gate is costed with the area of the
                corresponding Nangate 45 nm Open Cell Library X1 cell (n-ary gates
                decomposed into 2-input cells).  No external tools.
``yosys``     : open-source synthesis -- Yosys + ABC map the netlist onto the
                Nangate 45 nm Open Cell Library (Liberty) and report the chip area.
``command``   : any external flow (e.g. Synopsys DC + your foundry PDK).  The
                command receives the Verilog file path and must print
                ``AREA=<float>`` on stdout.  Set with ``EVOLUTE_AREA_CMD``.

Key inputs are kept as primary inputs (the bitstream lives in tamper-proof
memory and is programmed after fabrication, as in the paper), so synthesis
cannot constant-fold the LUTs.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .io import write_verilog
from .netlist import Circuit

# Nangate45 OCL X1 areas in um^2 (from NangateOpenCellLibrary_typical.lib)
NANGATE45 = {"INV": 0.532, "BUF": 0.798, "NAND2": 0.798, "NOR2": 0.798, "AND2": 1.064, "OR2": 1.064,
             "XOR2": 1.596, "XNOR2": 1.596, "MUX2": 1.862, "DFF": 4.522, "LATCH": 2.660}

LIB_DIR = Path(__file__).resolve().parent.parent / "pdk"
DEFAULT_LIB = LIB_DIR / "NangateOpenCellLibrary_typical.lib"
LIB_URL = ("https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/master/"
           "flow/platforms/nangate45/lib/NangateOpenCellLibrary_typical.lib")


def unit_area(c: Circuit) -> float:
    a = 0.0
    two = {"AND": "AND2", "OR": "OR2", "NAND": "NAND2", "NOR": "NOR2", "XOR": "XOR2", "XNOR": "XNOR2"}
    for g in c.gates.values():
        k = len(g.fanins)
        if g.op in two:
            base = {"NAND": "AND2", "NOR": "OR2"}.get(g.op, two[g.op])
            a += NANGATE45[two[g.op]] + max(0, k - 2) * NANGATE45[base]
        elif g.op == "NOT":
            a += NANGATE45["INV"]
        elif g.op == "MUX":
            a += NANGATE45["MUX2"]
        elif g.op == "BUF":
            pass                        # wires
    return a


def ensure_liberty(path: Path = DEFAULT_LIB) -> Path:
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    import urllib.request
    urllib.request.urlretrieve(LIB_URL, path)
    return path


def yosys_area(c: Circuit, liberty: Path | None = None, yosys: str | None = None) -> float:
    yosys = yosys or os.environ.get("EVOLUTE_YOSYS") or shutil.which("yosys") or shutil.which("yowasp-yosys")
    if not yosys:
        raise RuntimeError("yosys not found (pip install yowasp-yosys, or set EVOLUTE_YOSYS)")
    lib = ensure_liberty(Path(liberty) if liberty else DEFAULT_LIB)
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as d:
        # yowasp-yosys (WebAssembly) can only see the working directory -> copy + relative paths
        shutil.copy(lib, Path(d) / "cells.lib")
        cc = c.copy("top")
        write_verilog(cc, Path(d) / "top.v")
        script = ("read_verilog top.v; synth -flatten -top top; abc -liberty cells.lib; opt_clean; "
                  "tee -o stat.txt stat -liberty cells.lib")
        subprocess.run([yosys, "-q", "-p", script], cwd=d, check=True, stdout=subprocess.DEVNULL)
        m = re.search(r"Chip area for (?:top )?module.*?:\s*([0-9.]+)", (Path(d) / "stat.txt").read_text())
        if not m:
            raise RuntimeError("could not parse Yosys area")
        return float(m.group(1))


def command_area(c: Circuit, cmd: str | None = None) -> float:
    cmd = cmd or os.environ["EVOLUTE_AREA_CMD"]
    with tempfile.TemporaryDirectory() as d:
        v = Path(d) / "top.v"
        write_verilog(c.copy("top"), v)
        out = subprocess.run(cmd.split() + [str(v)], capture_output=True, text=True, check=True).stdout
        return float(re.search(r"AREA=([0-9.eE+-]+)", out).group(1))


BACKENDS = {"unit": unit_area, "yosys": yosys_area, "command": command_area}


def area(c: Circuit, backend: str = "unit", **kw) -> float:
    return BACKENDS[backend](c, **kw)
```

## FILE: evolute/backends.py

```python
"""Plug-in registry: every substitute is selected by name, so the original
proprietary tool / PDK / benchmark can be dropped in without touching the core.

=================  ==========================  =====================================
stage              open-source default          how to plug the original in
=================  ==========================  =====================================
benchmarks         EPFL AIGER (lsils/benchmarks) any .bench/.aig/.aag path, or register
                   + scaled EPFL-style set      a reader in ``READERS``
area / PDK         Yosys+ABC on Nangate45 OCL   ``--area command`` + EVOLUTE_AREA_CMD
                   (or pure-Python ``unit``)    (e.g. a DC script with your foundry lib)
eFPGA generator    Python fabric model          ``--efpga openfpga`` + EVOLUTE_OPENFPGA_CMD
SAT attack         built-in PySAT attack        ``--attack command`` + EVOLUTE_ATTACK_CMD
                                                (e.g. Subramanyan's ``sld`` binary)
=================  ==========================  =====================================
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict

from . import area as _area
from .efpga import EFPGAResult, FabricParams, build_fabric
from .io import read_bench, read_netlist, write_bench
from .netlist import Circuit
from .sat_attack import AttackResult, oracle_from_circuit, sat_attack

# ----------------------------------------------------------------- benchmarks
READERS: Dict[str, Callable[[str], Circuit]] = {".bench": read_netlist, ".aig": read_netlist, ".aag": read_netlist}


def load_benchmark(path: str) -> Circuit:
    ext = Path(path).suffix
    if ext not in READERS:
        raise ValueError(f"no reader for {ext}; register one in evolute.backends.READERS")
    return READERS[ext](path)


# ----------------------------------------------------------------------- area
def get_area(name: str) -> Callable[[Circuit], float]:
    return lambda c: _area.area(c, name)


# ---------------------------------------------------------------------- eFPGA
def _openfpga(circuit: Circuit, region, params: FabricParams, attack_netlist: bool = True) -> EFPGAResult:
    """Hook for OpenFPGA (or a commercial eFPGA compiler).  EVOLUTE_OPENFPGA_CMD gets the
    region netlist (.bench) and must print one JSON line with keys luts, clbs, grid, ios,
    area, routing_share, bitstream_bits.  No attack netlist is produced in this mode."""
    cmd = os.environ.get("EVOLUTE_OPENFPGA_CMD")
    if not cmd:
        raise RuntimeError("set EVOLUTE_OPENFPGA_CMD to use the OpenFPGA back-end")
    from .efpga import region_ports
    rin, rout = region_ports(circuit, region)
    sub = Circuit("region", list(rin), [], list(rout), {g: circuit.gates[g] for g in region})
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "region.bench"
        write_bench(sub, f)
        out = subprocess.run(cmd.split() + [str(f)], capture_output=True, text=True, check=True).stdout
    j = json.loads(out.strip().splitlines()[-1])
    return EFPGAResult(j["luts"], j["clbs"], int(j["grid"]), j["ios"], j["area"], j["routing_share"],
                       j["bitstream_bits"])


EFPGA = {"python": build_fabric, "openfpga": _openfpga}


# --------------------------------------------------------------------- attack
def _command_attack(locked: Circuit, oracle_circuit: Circuit, timeout: float, **_) -> AttackResult:
    """EVOLUTE_ATTACK_CMD <locked.bench> <oracle.bench> <timeout>  must print 'broken' or 'timeout'."""
    cmd = os.environ["EVOLUTE_ATTACK_CMD"]
    with tempfile.TemporaryDirectory() as d:
        lb, ob = Path(d) / "locked.bench", Path(d) / "oracle.bench"
        write_bench(locked, lb)
        write_bench(oracle_circuit, ob)
        t = time.time()
        try:
            out = subprocess.run(cmd.split() + [str(lb), str(ob), str(timeout)], capture_output=True, text=True,
                                 timeout=timeout + 30).stdout
            st = "broken" if "broken" in out.lower() else "timeout"
        except subprocess.TimeoutExpired:
            st = "timeout"
        return AttackResult(st, time.time() - t, -1)


def _pysat_attack(locked: Circuit, oracle_circuit: Circuit, timeout: float, solver: str = "g4", **_) -> AttackResult:
    return sat_attack(locked, oracle_from_circuit(oracle_circuit), timeout=timeout, solver_name=solver,
                      verify_with=oracle_circuit)


ATTACKS = {"pysat": _pysat_attack, "command": _command_attack}
```

## FILE: evolute/cnf.py

```python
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
```

## FILE: evolute/efpga.py

```python
"""Small Python eFPGA fabric model -- open-source stand-in for OpenFPGA.

EvoLUTe compares its LUT redaction against coarse-grained eFPGA redaction of the
same logic (Tab. II, row "1 eFPGA").  Prior work generated the fabric with
OpenFPGA and synthesised it with a commercial flow.  We model an island-style
fabric analytically and also emit a *functional, key-programmable netlist* of the
fabric so the same SAT attack can be run on it.

Model
-----
* Logic mapping: the redacted region is packed greedily into K-input LUTs
  (a gate absorbs a single-fanout fan-in gate while the union of inputs is <= K).
* Fabric sizing: CLBs of N LUT-K + FF on an s x s grid, IO tiles on the perimeter
  (``io_per_tile`` pins each).  s is the smallest grid fitting the LUTs and IOs.
  As in the paper, CLB and IO requirements grow independently, so one of them
  is usually under-utilised.
* Area (Nangate45 cell areas): LUT-K = (2^K - 1) MUX2 + 2^K config latches, FF,
  connection-block muxes ((Fc*W+N):1 per LUT input), Wilton switch boxes (3:1 mux per
  track end), config latches for every routing bit.  With the defaults the
  routing share of a CLB is ~75 %, matching Fig. 1(b) of the paper.
* Bitstream: LUT bits + routing select bits of the whole fabric.
* Attack netlist: every mapped LUT becomes a MUX-tree LUT whose K inputs are
  driven by ``sel_width``:1 routing muxes (key = select bits) choosing among the
  correct source and ``sel_width-1`` decoys (fabric inputs / earlier LUTs, so the
  fabric stays acyclic); fabric outputs are chosen the same way.

Plug-in point: replace :func:`build_fabric` with a wrapper that calls OpenFPGA
(see ``evolute/backends.py``) and returns the same :class:`EFPGAResult`.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Set

from .area import NANGATE45
from .lut import mux_tree
from .netlist import Circuit, eval_op, exhaustive_words


@dataclass
class FabricParams:
    K: int = 4               # LUT inputs
    N: int = 8               # LUTs per CLB
    W: int = 20              # routing channel width (tracks)
    Fc: float = 0.5          # connection-block flexibility (fraction of tracks per pin)
    io_per_tile: int = 8
    sel_width: int = 8       # routing-mux width used in the attack netlist (power of 2)
    seed: int = 0


@dataclass
class EFPGAResult:
    luts: int
    clbs: int
    grid: int
    ios: int
    area: float
    routing_share: float
    bitstream_bits: int
    attack_circuit: Circuit | None = None
    attack_key: Dict[str, int] = field(default_factory=dict)

    def as_dict(self):
        return {"luts": self.luts, "clbs": self.clbs, "grid": f"{self.grid}x{self.grid}", "ios": self.ios,
                "area": round(self.area, 2), "routing_share": round(self.routing_share, 3),
                "bitstream_bits": self.bitstream_bits, "attack_key_bits": len(self.attack_key)}


def region_ports(c: Circuit, region: Set[str]):
    fo = c.fanouts()
    outs = set(c.outputs)
    ins, seen = [], set()
    for n in c.topo_order():
        if n in region:
            for f in c.gates[n].fanins:
                if f not in region and f not in seen:
                    seen.add(f); ins.append(f)
    o = [n for n in c.topo_order() if n in region and (n in outs or any(x not in region for x in fo[n]))]
    return ins, o


def pack_luts(c: Circuit, region: Set[str], K: int):
    """Greedy cone packing into K-LUTs.  Returns list of (out_net, input_nets, gates)."""
    fo = c.fanouts()
    _, rout = region_ports(c, region)
    rout = set(rout)
    order = [n for n in c.topo_order() if n in region]
    cone: Dict[str, Set[str]] = {}
    cins: Dict[str, List[str]] = {}
    absorbed: Set[str] = set()
    for n in order:
        gates = {n}
        ins = list(dict.fromkeys(c.gates[n].fanins))
        changed = True
        while changed:
            changed = False
            for f in list(ins):
                if f in region and f not in rout and len(fo[f]) == 1 and f in cone:
                    new = list(dict.fromkeys([x for x in ins if x != f] + cins[f]))
                    if len(new) <= K:
                        ins = new
                        gates |= cone[f]
                        absorbed.add(f)
                        changed = True
        if len(ins) > K:
            raise ValueError(f"gate {n} has more than K={K} inputs")
        cone[n], cins[n] = gates, ins
    return [(n, cins[n], cone[n]) for n in order if n not in absorbed]


def _lut_tt(c: Circuit, gates: Set[str], ins: List[str], out: str) -> List[int]:
    words, nbits = exhaustive_words(ins)
    mask = (1 << nbits) - 1
    v = dict(words)
    for g in c.topo_order():
        if g in gates:
            v[g] = eval_op(c.gates[g].op, [v[f] for f in c.gates[g].fanins], mask)
    return [(v[out] >> p) & 1 for p in range(nbits)]


def fabric_area(p: FabricParams, grid: int):
    mux, latch, ff = NANGATE45["MUX2"], NANGATE45["LATCH"], NANGATE45["DFF"]
    lut = (2 ** p.K - 1) * mux + 2 ** p.K * latch
    logic = p.N * (lut + ff + mux)                       # LUT + FF + output select
    cb_in = int(p.W * p.Fc) + p.N                        # connection block mux width per LUT input
    cb_bits = math.ceil(math.log2(cb_in))
    cb = p.N * p.K * ((cb_in - 1) * mux + cb_bits * latch)
    sb = 2 * p.W * (2 * mux + 2 * latch)                 # Wilton Fs=3: 3:1 mux per track end
    out_bits = p.N * 2 * p.W // p.N                      # output pin -> track switches
    ob = out_bits * (mux + latch)
    routing = cb + sb + ob
    clb = logic + routing
    io = p.io_per_tile * (2 * mux + 3 * latch)
    bits_clb = p.N * (2 ** p.K + 1) + p.N * p.K * cb_bits + 2 * p.W * 2 + out_bits
    return clb, io, routing / clb, bits_clb


def build_fabric(c: Circuit, region: Set[str], p: FabricParams = FabricParams(),
                 attack_netlist: bool = True, key_prefix: str = "keyinput") -> EFPGAResult:
    rin, rout = region_ports(c, region)
    luts = pack_luts(c, region, p.K)
    L = len(luts)
    ios = len(rin) + len(rout)
    clbs = math.ceil(L / p.N)
    s = 1
    while s * s < clbs or 4 * s * p.io_per_tile < ios:
        s += 1
    clb_a, io_a, share, bits_clb = fabric_area(p, s)
    area = s * s * clb_a + 4 * s * io_a
    bits = s * s * bits_clb + 4 * s * p.io_per_tile * 2
    res = EFPGAResult(L, clbs, s, ios, area, share, bits)
    if attack_netlist:
        res.attack_circuit, res.attack_key = _attack_netlist(c, region, luts, rin, rout, p, key_prefix)
    return res


def _attack_netlist(c, region, luts, rin, rout, p: FabricParams, key_prefix):
    rng = random.Random(p.seed)
    sw = p.sel_width
    sb = int(math.log2(sw))
    assert 1 << sb == sw, "sel_width must be a power of two"
    out = c.copy(c.name + "_efpga")
    for g in region:
        del out.gates[g]
    key: Dict[str, int] = {}
    cnt = [0]

    def newkey(bit):
        k = f"{key_prefix}{cnt[0]}"
        cnt[0] += 1
        out.add_key(k)
        key[k] = bit
        return k

    def route(dst: str, true_src: str, pool: List[str]):
        """sel_width:1 routing mux; the correct source sits at a random position."""
        decoys = [x for x in pool if x != true_src]
        rng.shuffle(decoys)
        cand = decoys[: sw - 1]
        while len(cand) < sw - 1:
            cand.append(true_src if not decoys else rng.choice(decoys))
        pos = rng.randrange(sw)
        cand.insert(pos, true_src)
        sels = [newkey((pos >> b) & 1) for b in range(sb)]
        mux_tree(out, dst, sels, cand, prefix=dst + "_r")

    # nets outside the region that depend on a region output ("tainted").  Using them
    # (or LUTs fed by them) as decoys could close a combinational loop, so decoys are
    # drawn only from untainted fabric inputs and untainted LUT outputs.
    fo = c.fanouts()
    tfo, stack = set(), list(rout)
    while stack:
        n = stack.pop()
        for x in fo.get(n, []):
            if x not in region and x not in tfo:
                tfo.add(x); stack.append(x)
    lut_net = {}
    tainted = set(x for x in rin if x in tfo)
    pool = [x for x in rin if x not in tfo]
    for i, (o, ins, gates) in enumerate(luts):
        tt = _lut_tt(c, gates, ins, o)
        pins = []
        for j in range(p.K):
            pin = f"fab_l{i}_in{j}"
            src = ins[j] if j < len(ins) else ins[0] if ins else None
            if src is None:
                out.add_gate(pin, "CONST0", [])
            else:
                route(pin, lut_net.get(src, src), pool)
            pins.append(pin)
        # LUT-K truth table extended over unused pins (don't care -> replicate)
        full = []
        for idx in range(1 << p.K):
            full.append(tt[idx & ((1 << len(ins)) - 1)] if ins else tt[0])
        ln = f"fab_l{i}_o"
        mux_tree(out, ln, pins, [newkey(b) for b in full], prefix=ln)
        lut_net[o] = ln
        if any(x in tainted for x in ins):
            tainted.add(o)
        else:
            pool.append(ln)
    # region outputs: the original net names are now driven through output routing muxes
    lut_outs = [lut_net[o] for o, _, _ in luts if o not in tainted]
    for o in rout:
        route(o, lut_net[o], lut_outs)
    out.check()
    return out, key
```

## FILE: evolute/equiv.py

```python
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
    equal as functions of the region inputs, which are treated as free variables.
    This is sufficient for whole-circuit equivalence when only that region differs,
    and is fast even when the surrounding logic is arithmetic."""
    def cut(c):
        cc = c.copy()
        for n in region_inputs:
            cc.gates.pop(n, None)
        cc.inputs = list(region_inputs)
        cc.outputs = list(region_outputs)
        cc.remove_dangling()
        return cc
    ca, cb = cut(a), cut(b)
    return sim_equivalent(ca, cb, 2048) and sat_equivalent(ca, cb, solver)
```

## FILE: evolute/io.py

```python
"""Readers / writers for open netlist formats.

* ISCAS ``.bench`` (read + write, key inputs written as ``INPUT(keyinput*)``)
* AIGER binary ``.aig`` and ASCII ``.aag`` (read) -- the format of the EPFL suite
* structural Verilog (write, for synthesis with Yosys or a commercial tool)
"""
from __future__ import annotations

import re
from pathlib import Path

from .netlist import Circuit

_BENCH_GATE = re.compile(r"^\s*([^=\s]+)\s*=\s*([A-Za-z0-9_]+)\s*\((.*)\)\s*$")


def read_bench(path, key_prefix: str = "keyinput") -> Circuit:
    path = Path(path)
    c = Circuit(path.stem)
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"^INPUT\((.+)\)$", line)
        if m:
            n = m.group(1).strip()
            (c.add_key if n.startswith(key_prefix) else c.add_input)(n)
            continue
        m = re.match(r"^OUTPUT\((.+)\)$", line)
        if m:
            c.outputs.append(m.group(1).strip())
            continue
        m = _BENCH_GATE.match(line)
        if not m:
            raise ValueError(f"cannot parse bench line: {line}")
        out, op, args = m.group(1), m.group(2).upper(), m.group(3)
        fan = [a.strip() for a in args.split(",") if a.strip()]
        op = {"BUFF": "BUF", "INV": "NOT", "VDD": "CONST1", "GND": "CONST0"}.get(op, op)
        c.add_gate(out, op, fan)
    c.check()
    return c


def write_bench(c: Circuit, path=None) -> str:
    lines = [f"# {c.name}  inputs={len(c.inputs)} keys={len(c.key_inputs)} outputs={len(c.outputs)}"]
    lines += [f"INPUT({n})" for n in c.inputs]
    lines += [f"INPUT({n})" for n in c.key_inputs]
    lines += [f"OUTPUT({n})" for n in c.outputs]
    for n in c.topo_order():
        g = c.gates[n]
        op = {"BUF": "BUFF"}.get(g.op, g.op)
        if g.op in ("CONST0", "CONST1"):
            lines.append(f"{n} = {'gnd' if g.op == 'CONST0' else 'vdd'}()")
        else:
            lines.append(f"{n} = {op}({', '.join(g.fanins)})")
    txt = "\n".join(lines) + "\n"
    if path:
        Path(path).write_text(txt)
    return txt


# --------------------------------------------------------------------- AIGER
def _decode(data: bytes, pos: int):
    x = 0
    i = 0
    while True:
        ch = data[pos]
        pos += 1
        x |= (ch & 0x7F) << (7 * i)
        if not ch & 0x80:
            return x, pos
        i += 1


def read_aiger(path) -> Circuit:
    """Read a combinational AIGER file (binary ``aig`` or ASCII ``aag``)."""
    path = Path(path)
    data = path.read_bytes()
    nl = data.index(b"\n")
    hdr = data[:nl].decode().split()
    fmt, M, I, L, O, A = hdr[0], *map(int, hdr[1:6])
    if L:
        raise ValueError("sequential AIGER not supported (EvoLUTe benchmarks are combinational)")
    pos = nl + 1
    c = Circuit(path.stem)

    def lines(n):
        nonlocal pos
        out = []
        for _ in range(n):
            e = data.index(b"\n", pos)
            out.append(data[pos:e].decode().strip())
            pos = e + 1
        return out

    ands = []
    if fmt == "aag":
        in_lits = [int(x) for x in lines(I)]
        out_lits = [int(x) for x in lines(O)]
        for ln in lines(A):
            lhs, r0, r1 = map(int, ln.split())
            ands.append((lhs, r0, r1))
    elif fmt == "aig":
        in_lits = [2 * (i + 1) for i in range(I)]
        out_lits = [int(x) for x in lines(O)]
        for i in range(A):
            lhs = 2 * (I + L + i + 1)
            d0, pos = _decode(data, pos)
            d1, pos = _decode(data, pos)
            r0 = lhs - d0
            r1 = r0 - d1
            ands.append((lhs, r0, r1))
    else:
        raise ValueError(fmt)

    # symbol table (optional)
    names = {}
    rest = data[pos:].decode(errors="ignore").splitlines()
    for ln in rest:
        if ln.startswith("c"):
            break
        m = re.match(r"^([io])(\d+)\s+(.+)$", ln)
        if m:
            names[(m.group(1), int(m.group(2)))] = re.sub(r"[^A-Za-z0-9_]", "_", m.group(3))

    var_net = {}
    for i, lit in enumerate(in_lits):
        n = names.get(("i", i), f"pi{i}")
        var_net[lit >> 1] = n
        c.add_input(n)
    for lhs, _, _ in ands:
        var_net[lhs >> 1] = f"n{lhs >> 1}"

    def net(lit):
        if lit == 0 or lit == 1:
            cn = "const0" if lit == 0 else "const1"
            if cn not in c.gates:
                c.add_gate(cn, "CONST0" if lit == 0 else "CONST1", [])
            return cn
        base = var_net[lit >> 1]
        if lit & 1:
            inv = base + "_n"
            if inv not in c.gates:
                c.add_gate(inv, "NOT", [base])
            return inv
        return base

    for lhs, r0, r1 in ands:
        c.add_gate(var_net[lhs >> 1], "AND", [net(r0), net(r1)])
    for i, lit in enumerate(out_lits):
        oname = names.get(("o", i), f"po{i}")
        src = net(lit)
        # give every primary output its own driver so outputs have unique names
        c.add_gate(oname, "BUF", [src])
        c.outputs.append(oname)
    collapse_buffers(c)
    c.check()
    return c


def collapse_buffers(c: Circuit):
    """Remove BUF gates that are not primary outputs."""
    outs = set(c.outputs)
    alias = {n: g.fanins[0] for n, g in c.gates.items() if g.op == "BUF" and n not in outs}

    def res(n):
        while n in alias:
            n = alias[n]
        return n

    for n in alias:
        del c.gates[n]
    for g in c.gates.values():
        g.fanins = tuple(res(f) for f in g.fanins)


def read_netlist(path) -> Circuit:
    p = str(path)
    if p.endswith(".bench"):
        return read_bench(p)
    if p.endswith(".aig") or p.endswith(".aag"):
        return read_aiger(p)
    raise ValueError(f"unsupported netlist format: {p} (use .bench/.aig/.aag, or add a reader)")


# -------------------------------------------------------------------- Verilog
def _v(n: str) -> str:
    return n if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", n) else "\\" + n + " "


def write_verilog(c: Circuit, path=None) -> str:
    ports = c.inputs + c.key_inputs + c.outputs
    L = [f"module {c.name}({', '.join(_v(p) for p in ports)});"]
    L += [f"  input {_v(n)};" for n in c.inputs + c.key_inputs]
    L += [f"  output {_v(n)};" for n in c.outputs]
    io = set(ports)
    L += [f"  wire {_v(n)};" for n in c.gates if n not in io]
    sym = {"AND": "&", "OR": "|", "XOR": "^", "NAND": "&", "NOR": "|", "XNOR": "^"}
    for n in c.topo_order():
        g = c.gates[n]
        f = [_v(x) for x in g.fanins]
        if g.op in ("AND", "OR", "XOR"):
            e = f" {sym[g.op]} ".join(f)
        elif g.op in ("NAND", "NOR", "XNOR"):
            e = "~(" + f" {sym[g.op]} ".join(f) + ")"
        elif g.op == "NOT":
            e = f"~{f[0]}"
        elif g.op == "BUF":
            e = f[0]
        elif g.op == "MUX":
            e = f"{f[0]} ? {f[2]} : {f[1]}"
        else:
            e = "1'b0" if g.op == "CONST0" else "1'b1"
        L.append(f"  assign {_v(n)} = {e};")
    L.append("endmodule")
    txt = "\n".join(L) + "\n"
    if path:
        Path(path).write_text(txt)
    return txt
```

## FILE: evolute/lut.py

```python
"""MUX-tree universal circuit (LUT) generation and cone-to-LUT redaction (Fig. 2)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from .netlist import Circuit, exhaustive_words
from .splitter import Partition, SubCircuit


def mux_tree(c: Circuit, out: str, selects: List[str], keys: List[str], prefix: str):
    """Add a 2^n:1 MUX tree to ``c``: leaves = ``keys`` (truth-table order, LSB select =
    selects[0]), select lines = ``selects``; the root drives net ``out``.

    Uses 2^n - 1 MUX2 cells, i.e. exactly the universal circuit of Fig. 2(c)."""
    n = len(selects)
    assert len(keys) == 1 << n
    if n == 0:
        c.add_gate(out, "BUF", [keys[0]])
        return
    level = list(keys)
    for j, s in enumerate(selects):
        nxt = []
        for p in range(0, len(level), 2):
            name = out if (j == n - 1) else f"{prefix}_m{j}_{p // 2}"
            c.add_gate(name, "MUX", [s, level[p], level[p + 1]])
            nxt.append(name)
        level = nxt


def truth_table(circuit: Circuit, sub: SubCircuit, out: str) -> List[int]:
    """Truth table of output ``out`` of ``sub`` over its input ports (index = sum in_i 2^i)."""
    words, nbits = exhaustive_words(sub.inputs)
    order = [g for g in circuit.topo_order() if g in sub.gates]
    v = dict(words)
    from .netlist import eval_op
    mask = (1 << nbits) - 1
    for g in order:
        gt = circuit.gates[g]
        v[g] = eval_op(gt.op, [v[f] for f in gt.fanins], mask)
    w = v[out]
    return [(w >> p) & 1 for p in range(nbits)]


@dataclass
class Redacted:
    circuit: Circuit                     # netlist with key inputs
    key: Dict[str, int]                  # correct key (bitstream)
    luts: List[dict] = field(default_factory=list)

    @property
    def key_bits(self) -> int:
        return len(self.key)


def redact(circuit: Circuit, part: Partition, sids: List[int], key_prefix: str = "keyinput") -> Redacted:
    """Replace every selected sub-circuit by one MUX-tree LUT per output port.

    key length for a sub-circuit with n inputs and m outputs = m * 2^n."""
    c = circuit.copy(circuit.name + f"_evolute_it{part.iteration}_k{len(sids)}")
    key: Dict[str, int] = {}
    luts = []
    kid = 0
    for sid in sids:
        sub = part.subs[sid]
        tts = {o: truth_table(circuit, sub, o) for o in sub.outputs}
        for g in sub.gates:                  # remove the original cone
            del c.gates[g]
        for o in sub.outputs:
            knames = []
            for bit in tts[o]:
                kn = f"{key_prefix}{kid}"
                kid += 1
                c.add_key(kn)
                key[kn] = bit
                knames.append(kn)
            mux_tree(c, o, list(sub.inputs), knames, prefix=f"lut{sid}_{o}")
        luts.append({"sid": sid, "inputs": len(sub.inputs), "outputs": len(sub.outputs),
                     "gates_removed": sub.size, "key_bits": len(sub.outputs) << len(sub.inputs)})
    c.check()
    return Redacted(c, key, luts)
```

## FILE: evolute/netlist.py

```python
"""Gate-level combinational netlist used by every EvoLUTe stage.

A :class:`Circuit` is a DAG of named nets.  Every non-input net is driven by
exactly one gate ``(op, fanins)``.  Supported ops::

    AND OR NAND NOR XOR XNOR   (n-ary, n >= 1)
    NOT BUF                    (unary)
    MUX                        (s, a, b) -> b if s else a
    CONST0 CONST1              (no fanins)

Simulation is bit-parallel: every net value is a Python ``int`` whose bit *j*
is the value of the net under input pattern *j*.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Sequence, Tuple

OPS = {"AND", "OR", "NAND", "NOR", "XOR", "XNOR", "NOT", "BUF", "MUX", "CONST0", "CONST1"}


@dataclass
class Gate:
    op: str
    fanins: Tuple[str, ...]

    def __post_init__(self):
        if self.op not in OPS:
            raise ValueError(f"unknown op {self.op}")
        self.fanins = tuple(self.fanins)


def eval_op(op: str, vals: Sequence[int], mask: int) -> int:
    """Evaluate one gate on bit-parallel words."""
    if op == "AND" or op == "NAND":
        r = mask
        for v in vals:
            r &= v
        return r if op == "AND" else (~r) & mask
    if op == "OR" or op == "NOR":
        r = 0
        for v in vals:
            r |= v
        return r if op == "OR" else (~r) & mask
    if op == "XOR" or op == "XNOR":
        r = 0
        for v in vals:
            r ^= v
        return r if op == "XOR" else (~r) & mask
    if op == "NOT":
        return (~vals[0]) & mask
    if op == "BUF":
        return vals[0]
    if op == "MUX":
        s, a, b = vals
        return ((~s) & a | s & b) & mask
    if op == "CONST0":
        return 0
    if op == "CONST1":
        return mask
    raise ValueError(op)


@dataclass
class Circuit:
    name: str = "top"
    inputs: List[str] = field(default_factory=list)
    key_inputs: List[str] = field(default_factory=list)
    outputs: List[str] = field(default_factory=list)
    gates: Dict[str, Gate] = field(default_factory=dict)

    # ------------------------------------------------------------------ build
    def add_input(self, n: str):
        self.inputs.append(n)

    def add_key(self, n: str):
        self.key_inputs.append(n)

    def add_gate(self, out: str, op: str, fanins: Iterable[str]):
        if out in self.gates:
            raise ValueError(f"net {out} driven twice")
        self.gates[out] = Gate(op, tuple(fanins))

    def copy(self, name: str | None = None) -> "Circuit":
        c = Circuit(name or self.name, list(self.inputs), list(self.key_inputs), list(self.outputs))
        c.gates = {n: Gate(g.op, g.fanins) for n, g in self.gates.items()}
        return c

    # -------------------------------------------------------------- queries
    @property
    def all_inputs(self) -> List[str]:
        return self.inputs + self.key_inputs

    def topo_order(self) -> List[str]:
        """Gates in topological order (iterative DFS, raises on cycles)."""
        order: List[str] = []
        state: Dict[str, int] = {}
        srcs = set(self.all_inputs)
        for root in self.gates:
            if root in state:
                continue
            stack = [(root, 0)]
            while stack:
                n, i = stack.pop()
                if i == 0:
                    if state.get(n) == 2:
                        continue
                    state[n] = 1
                fan = self.gates[n].fanins
                if i < len(fan):
                    stack.append((n, i + 1))
                    f = fan[i]
                    if f in srcs:
                        continue
                    if f not in self.gates:
                        raise ValueError(f"net {f} (fanin of {n}) has no driver")
                    st = state.get(f)
                    if st == 1:
                        raise ValueError(f"combinational cycle through {f}")
                    if st is None:
                        stack.append((f, 0))
                else:
                    state[n] = 2
                    order.append(n)
        return order

    def fanouts(self) -> Dict[str, List[str]]:
        fo: Dict[str, List[str]] = {n: [] for n in self.all_inputs}
        for n in self.gates:
            fo.setdefault(n, [])
        for n, g in self.gates.items():
            for f in g.fanins:
                fo.setdefault(f, []).append(n)
        return fo

    def check(self):
        for o in self.outputs:
            if o not in self.gates and o not in self.all_inputs:
                raise ValueError(f"output {o} undriven")
        self.topo_order()

    def stats(self) -> Dict[str, int]:
        d: Dict[str, int] = {}
        for g in self.gates.values():
            d[g.op] = d.get(g.op, 0) + 1
        return d

    # ------------------------------------------------------------ simulate
    def simulate(self, assign: Dict[str, int], nbits: int, order: List[str] | None = None) -> Dict[str, int]:
        """Bit-parallel simulation.  ``assign`` maps every (key) input to a word."""
        mask = (1 << nbits) - 1
        v = dict(assign)
        for n in order or self.topo_order():
            g = self.gates[n]
            v[n] = eval_op(g.op, [v[f] for f in g.fanins], mask)
        return v

    def eval_outputs(self, assign: Dict[str, int], nbits: int, order=None) -> List[int]:
        v = self.simulate(assign, nbits, order)
        return [v[o] for o in self.outputs]

    def remove_dangling(self):
        """Delete gates that do not reach an output."""
        live = set()
        stack = list(self.outputs)
        while stack:
            n = stack.pop()
            if n in live:
                continue
            live.add(n)
            g = self.gates.get(n)
            if g:
                stack.extend(g.fanins)
        for n in [n for n in self.gates if n not in live]:
            del self.gates[n]


def random_words(names: Sequence[str], nbits: int, rng: random.Random) -> Dict[str, int]:
    return {n: rng.getrandbits(nbits) for n in names}


def exhaustive_words(names: Sequence[str]) -> Tuple[Dict[str, int], int]:
    """Assign input *i* the pattern so that all 2^n combinations appear once.

    Pattern index p has input names[i] = bit i of p (LSB = names[0])."""
    n = len(names)
    nbits = 1 << n
    words = {}
    for i, name in enumerate(names):
        w = 0
        for p in range(nbits):
            if (p >> i) & 1:
                w |= 1 << p
        words[name] = w
    return words, nbits
```

## FILE: evolute/pipeline.py

```python
"""End-to-end EvoLUTe flow (Fig. 3) and the Table-II experiment driver."""
from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

from . import backends
from .efpga import FabricParams, region_ports
from .equiv import region_equivalent, sim_equivalent
from .lut import redact
from .netlist import Circuit
from .sat_attack import apply_key
from .selection import select
from .splitter import Partition, split, verify_structure, reassemble


@dataclass
class Config:
    iterations: List[int] = field(default_factory=lambda: [1, 2])
    ks: List[int] = field(default_factory=lambda: [5, 25, 30, 35, 60, 90, 150])
    w_ckt: float = 0.5
    max_inputs: int = 8           # largest LUT accepted for a sub-circuit (key = m * 2^n)
    strategy: str = "rocgc"       # rocgc | score | random
    timeout: float = 60.0         # SAT-attack timeout in seconds (paper: 24 h)
    area: str = "yosys"           # unit | yosys | command
    efpga: str = "python"         # python | openfpga
    attack: str = "pysat"         # pysat | command
    stop_at_timeout: bool = True  # like the paper: stop increasing k once a TO is met
    fabric: FabricParams = field(default_factory=FabricParams)
    seed: int = 0


def prepare(circuit: Circuit, cfg: Config) -> List[Partition]:
    """Split + verify every iteration that will be used (structural + functional)."""
    parts = split(circuit, max(cfg.iterations))
    for p in parts[1:]:
        verify_structure(circuit, p)
        assert sim_equivalent(reassemble(circuit, p), circuit, 1024), "split/merge changed the function"
    return parts


def redaction_point(circuit: Circuit, part: Partition, k: int, cfg: Config, base_area: float) -> Dict:
    t0 = time.time()
    sel = select(circuit, part, k, w_ckt=cfg.w_ckt, max_inputs=cfg.max_inputs, strategy=cfg.strategy, seed=cfg.seed)
    red = redact(circuit, part, sel.sids)
    region = set().union(*[part.subs[s].gates for s in sel.sids]) if sel.sids else set()
    rin, rout = region_ports(circuit, region)
    unlocked = apply_key(red.circuit, red.key)
    ok = region_equivalent(unlocked, circuit, rin, rout) and sim_equivalent(unlocked, circuit, 2048)
    a = backends.get_area(cfg.area)(red.circuit)
    att = backends.ATTACKS[cfg.attack](red.circuit, circuit, cfg.timeout)
    adj = sum(1 for i, x in enumerate(sel.sids) for y in sel.sids[i + 1:]
              if (x, y) in _adj(circuit, part) or (y, x) in _adj(circuit, part))
    return {"iteration": part.iteration, "k": len(sel.sids), "requested_k": k, "key_bits": red.key_bits,
            "area": round(a, 3), "area_overhead_pct": round(100 * (a - base_area) / base_area, 2),
            "correct_key_equivalent": bool(ok), "attack": att.as_dict(), "adjacent_pairs_selected": adj,
            "lut_inputs": [l["inputs"] for l in red.luts], "lut_outputs": [l["outputs"] for l in red.luts],
            "gates_redacted": len(region), "seconds": round(time.time() - t0, 2), "sids": sel.sids}


_ADJ_CACHE: Dict[int, set] = {}


def _adj(circuit, part):
    key = id(part)
    if key not in _ADJ_CACHE:
        _ADJ_CACHE[key] = set(part.edges(circuit))
    return _ADJ_CACHE[key]


def efpga_point(circuit: Circuit, part: Partition, sids: List[int], cfg: Config, base_area: float,
                run_attack: bool = True) -> Dict:
    """Coarse-grained eFPGA redaction of exactly the same logic as ``sids``."""
    region = set().union(*[part.subs[s].gates for s in sids])
    rin, rout = region_ports(circuit, region)
    res = backends.EFPGA[cfg.efpga](circuit, region, cfg.fabric, attack_netlist=run_attack)
    area_fn = backends.get_area(cfg.area)
    reg_c = Circuit("region", list(rin), [], list(rout), {g: circuit.gates[g] for g in region})
    region_area = area_fn(reg_c)
    total = base_area - region_area + res.area
    out = {"iteration": part.iteration, "k": len(sids), "fabric": res.as_dict(), "region_area": round(region_area, 3),
           "area": round(total, 3), "area_overhead_pct": round(100 * (total - base_area) / base_area, 2),
           "key_bits": res.bitstream_bits}
    if run_attack and res.attack_circuit is not None:
        ok = region_equivalent(apply_key(res.attack_circuit, res.attack_key), circuit, rin, rout)
        out["correct_key_equivalent"] = bool(ok)
        out["attack"] = backends.ATTACKS[cfg.attack](res.attack_circuit, circuit, cfg.timeout).as_dict()
    return out


def run_benchmark(name: str, circuit: Circuit, cfg: Config, log=print) -> Dict:
    t0 = time.time()
    parts = prepare(circuit, cfg)
    base = backends.get_area(cfg.area)(circuit)
    rec = {"benchmark": name, "inputs": len(circuit.inputs), "outputs": len(circuit.outputs),
           "gates": len(circuit.gates), "base_area": round(base, 3),
           "subcircuits_per_iter": [len(p) for p in parts], "config": _cfg_dict(cfg), "points": [], "efpga": []}
    log(f"[{name}] gates={len(circuit.gates)} area={base:.1f} sub-circuits/iter={rec['subcircuits_per_iter']}")
    for it in cfg.iterations:
        if it >= len(parts):
            log(f"[{name}] iter{it} not reached (circuit fully merged earlier)")
            continue
        last = None
        n_elig = None
        for k in cfg.ks:
            if n_elig is not None and k > n_elig:
                break  # ran out of eligible sub-circuits
            r = redaction_point(circuit, parts[it], k, cfg, base)
            rec["points"].append(r)
            last = r
            log(f"[{name}] iter{it} k={r['k']:>3} |k|={r['key_bits']:>6} a%={r['area_overhead_pct']:>7} "
                f"t={r['attack']['seconds']:>8}s {r['attack']['status']} eq={r['correct_key_equivalent']}")
            if r["k"] < k:
                n_elig = r["k"]
            if cfg.stop_at_timeout and r["attack"]["status"] == "timeout":
                break
        if last is not None:
            e = efpga_point(circuit, parts[it], last["sids"], cfg, base)
            rec["efpga"].append(e)
            log(f"[{name}] iter{it} eFPGA(k={e['k']}) a%={e['area_overhead_pct']} bits={e['key_bits']} "
                f"attack={e.get('attack', {}).get('status')}")
    rec["seconds"] = round(time.time() - t0, 1)
    return rec


def _cfg_dict(cfg: Config) -> Dict:
    d = asdict(cfg)
    return d
```

## FILE: evolute/sat_attack.py

```python
"""Oracle-guided SAT attack (Subramanyan, Ray, Malik -- HOST 2015).

Threat model of EvoLUTe Sec. II-A: the attacker owns the redacted netlist and
a functional (unlocked) chip used as an input/output oracle.

Implementation notes
--------------------
* Only the transitive fan-out of the key inputs ("key cone") is duplicated in
  the miter; the key-independent logic is shared.  For each distinguishing
  input pattern (DIP) the key-independent nets are constant-propagated by
  simulation, so each DIP adds only two copies of the key cone.  This is an
  exact optimisation: it does not change the set of keys that survive.
* The solver is interrupted after ``timeout`` seconds (EvoLUTe used 24 h on a
  32-core Xeon; this is configurable and recorded in every result).
"""
from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from pysat.solvers import Solver

from .cnf import CNF, encode
from .netlist import Circuit, random_words


@dataclass
class AttackResult:
    status: str                      # "broken" | "timeout"
    seconds: float
    iterations: int
    key: Optional[Dict[str, int]] = None
    key_correct: Optional[bool] = None
    notes: List[str] = field(default_factory=list)

    def as_dict(self):
        return {"status": self.status, "seconds": round(self.seconds, 3), "iterations": self.iterations,
                "key_correct": self.key_correct}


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
               solver_name: str = "g4", verify_with: Circuit | None = None, seed: int = 0) -> AttackResult:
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
            if r is None or timed_out["v"]:
                status = "timeout"
                break
            if r is False:
                break
            model = s.get_model()
            mv = set(l for l in model if l > 0)
            x = {n: int(X[n] in mv) for n in locked.inputs}
            y = oracle(x)
            it += 1
            # constant-propagate key-independent logic for this DIP
            vals = locked.simulate({**x, **{k: 0 for k in locked.key_inputs}}, 1, order)
            const_of = (lambda n: vals[n] if n not in kc and n in vals else None)
            for K in (K1, K2):
                vm = dict(K)
                encode(locked, cnf, vm, kc_order, gates=kc, const_of=const_of)
                for i in out_idx:
                    o = locked.outputs[i]
                    cnf.add([vm[o] if y[i] else -vm[o]])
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
        r = s.solve()
        model = set(l for l in s.get_model() if l > 0) if r else set()
        res.key = {k: int(K1[k] in model) for k in locked.key_inputs}
        if verify_with is not None:
            res.key_correct = check_key(locked, res.key, verify_with, seed=seed)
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
```

## FILE: evolute/selection.py

```python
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


def eligible(part: Partition, max_inputs: int, min_gates: int = 2) -> List[int]:
    """Sub-circuits that can be realised by LUTs of at most ``max_inputs`` inputs.
    Single-gate cones (iter0 style gate-to-LUT) are excluded unless min_gates=1."""
    return [k for k, s in part.subs.items()
            if 1 <= len(s.inputs) <= max_inputs and s.size >= min_gates and s.outputs]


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
    elig = eligible(part, max_inputs, min_gates)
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
```

## FILE: evolute/splitter.py

```python
"""Graph-based circuit splitter (EvoLUTe Sec. III-B, Alg. 1).

``iter0``  : every gate is its own sub-circuit (finest granularity, = gate-to-LUT locking)
``iter j`` : every sub-circuit of ``iter j-1`` that is not yet processed is merged
             with the adjacent, still unprocessed sub-circuit of *minimum connection
             category* (``GetMinConnectCate``); both are then marked processed, so each
             sub-circuit is touched at most once per iteration -> O(n) per iteration.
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


def iter0(circuit: Circuit) -> Partition:
    subs, owner = {}, {}
    for i, n in enumerate(circuit.topo_order()):
        subs[i] = SubCircuit(i, {n})
        owner[n] = i
    define_boundaries(circuit, subs, owner)
    return Partition(0, subs, owner)


def _merged_ports(circuit, fo, outs, owner, a: SubCircuit, b: SubCircuit) -> int:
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
    O(degree) and an iteration stays O(n) as stated in the paper.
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
            key = (_merged_ports(circuit, fo, outs, owner, subs[sid], subs[nb]),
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


def split(circuit: Circuit, iterations: int | None = None) -> List[Partition]:
    """Run Alg. 1 from iter0 until ``iterations`` or until no further merge (iterN)."""
    parts = [iter0(circuit)]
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
```

## FILE: scripts/ablation_selection.py

```python
"""Ablation of the selection step (RoCGC + Eq. 1 vs score-only vs random), iter1.

usage: python scripts/ablation_selection.py --k 25 --timeout 60 --out results/ablation_selection.json BENCH...
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evolute import backends  # noqa: E402
from evolute.pipeline import Config, redaction_point  # noqa: E402
from evolute.splitter import split  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("bench", nargs="+")
ap.add_argument("--k", type=int, default=25)
ap.add_argument("--iter", type=int, default=1)
ap.add_argument("--timeout", type=float, default=60)
ap.add_argument("--out", required=True)
a = ap.parse_args()
rows = []
for b in a.bench:
    c = backends.load_benchmark(b)
    part = split(c, a.iter)[a.iter]
    base = backends.get_area("unit")(c)
    for strat, seed in (("rocgc", 0), ("score", 0), ("random", 1), ("random", 2), ("random", 3)):
        cfg = Config(timeout=a.timeout, area="unit", strategy=strat, seed=seed)
        r = redaction_point(c, part, a.k, cfg, base)
        row = {"benchmark": Path(b).stem, "strategy": strat, "seed": seed, "k": r["k"], "key_bits": r["key_bits"],
               "adjacent_pairs_selected": r["adjacent_pairs_selected"], "attack": r["attack"],
               "area_overhead_pct": r["area_overhead_pct"]}
        rows.append(row)
        print(json.dumps(row), flush=True)
Path(a.out).write_text(json.dumps(rows, indent=1))
```

## FILE: scripts/gen_scaled_benchmarks.py

```python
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
```

## FILE: scripts/make_tables.py

```python
"""Turn results/*.json into Table-II-style markdown and the Fig.-6-style plot.

usage: python scripts/make_tables.py results/table2_scaled.json [more.json ...] --md out.md [--fig6 fig6.json --png out.png]
"""
import argparse
import json
from pathlib import Path


def fmt_t(a):
    return "TO" if a["status"] == "timeout" else f"{a['seconds']:.2f}"


def table(recs):
    lines = []
    for rec in recs:
        cfg = rec["config"]
        lines.append(f"\n### {rec['benchmark']}  (inputs {rec['inputs']}, outputs {rec['outputs']}, gates {rec['gates']}, "
                     f"base area {rec['base_area']} um^2 [{cfg['area']}], SAT timeout {cfg['timeout']} s)\n")
        lines.append(f"sub-circuits per iteration: {rec['subcircuits_per_iter']}\n")
        lines.append("| iter | redact | a% | ‖k‖ | t (s) | attack iters | key verified | correct-key equiv |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for p in rec["points"]:
            a = p["attack"]
            lines.append(f"| {p['iteration']} | {p['k']} LUTs | {p['area_overhead_pct']} | {p['key_bits']} | {fmt_t(a)} | "
                         f"{a['iterations']} | {a['key_correct']} | {p['correct_key_equivalent']} |")
        for e in rec["efpga"]:
            a = e.get("attack", {"status": "n/a", "seconds": 0, "iterations": "-", "key_correct": "-"})
            f = e["fabric"]
            lines.append(f"| {e['iteration']} | 1 eFPGA (same logic as {e['k']} LUTs; {f['grid']} CLBs, {f['luts']} LUT4) | "
                         f"{e['area_overhead_pct']} | {e['key_bits']} | {fmt_t(a) if a['status'] != 'n/a' else 'n/a'} | "
                         f"{a['iterations']} | {a['key_correct']} | {e.get('correct_key_equivalent')} |")
    return "\n".join(lines) + "\n"


def summary(recs):
    """One row per benchmark & iteration: LUTs needed to reach timeout, a% there, vs eFPGA."""
    rows = ["| benchmark | iter | LUTs at first TO | a% (LUT) | ‖k‖ (LUT) | a% (eFPGA, same logic) | bitstream (eFPGA) |",
            "|---|---|---|---|---|---|---|"]
    for rec in recs:
        for it in sorted({p["iteration"] for p in rec["points"]}):
            pts = [p for p in rec["points"] if p["iteration"] == it]
            to = next((p for p in pts if p["attack"]["status"] == "timeout"), None)
            last = to or pts[-1]
            e = next((e for e in rec["efpga"] if e["iteration"] == it), None)
            rows.append(f"| {rec['benchmark']} | {it} | {last['k'] if to else '>' + str(last['k'])} | "
                        f"{last['area_overhead_pct']} | {last['key_bits']} | {e['area_overhead_pct'] if e else '-'} | "
                        f"{e['key_bits'] if e else '-'} |")
    return "\n".join(rows) + "\n"


def fig6(rec, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 3.6))
    ax2 = ax.twinx()
    for it, mk in ((1, "o"), (2, "s")):
        pts = [p for p in rec["points"] if p["iteration"] == it]
        if not pts:
            continue
        ks = [p["k"] for p in pts]
        ts = [p["attack"]["seconds"] for p in pts]
        ax.plot(ks, ts, marker=mk, label=f"SAT time, iter{it}")
        ax2.plot(ks, [p["key_bits"] for p in pts], marker=mk, linestyle="--", alpha=0.6, label=f"key bits, iter{it}")
    ax.axhline(rec["config"]["timeout"], color="grey", linewidth=0.8, linestyle=":")
    ax.set_xlabel("# redacted sub-circuits (LUTs)")
    ax.set_ylabel("SAT attack time (s), TO line dotted")
    ax2.set_ylabel("key length (bits)")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, fontsize=7, loc="upper left")
    ax.set_title(f"{rec['benchmark']}: #redactions vs SAT time vs key length")
    fig.tight_layout()
    fig.savefig(png, dpi=150)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("json", nargs="*")
    ap.add_argument("--md")
    ap.add_argument("--fig6")
    ap.add_argument("--png")
    a = ap.parse_args()
    recs = [r for j in a.json for r in json.loads(Path(j).read_text())]
    if a.md:
        Path(a.md).write_text("## Summary\n\n" + summary(recs) + "\n## Detailed results\n" + table(recs))
    if a.fig6:
        fig6(json.loads(Path(a.fig6).read_text())[0], a.png)
```

## FILE: tests/conftest.py

```python
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evolute.io import read_aiger, read_bench  # noqa: E402


@pytest.fixture(scope="session")
def c17():
    return read_bench(ROOT / "benchmarks/iscas/c17.bench")


@pytest.fixture(scope="session")
def log2s():
    return read_aiger(ROOT / "benchmarks/scaled/log2_s.aig")


@pytest.fixture(scope="session")
def mults():
    return read_aiger(ROOT / "benchmarks/scaled/multiplier_s.aig")
```

## FILE: tests/test_attack_efpga.py

```python
from evolute.efpga import build_fabric, region_ports, FabricParams, fabric_area
from evolute.equiv import region_equivalent
from evolute.lut import redact
from evolute.sat_attack import sat_attack, oracle_from_circuit, apply_key
from evolute.selection import select
from evolute.splitter import split


def test_sat_attack_breaks_small_redaction(c17, log2s):
    for c, k in ((c17, 2), (log2s, 5)):
        parts = split(c, 1)
        red = redact(c, parts[1], select(c, parts[1], k).sids)
        res = sat_attack(red.circuit, oracle_from_circuit(c), timeout=60, verify_with=c)
        assert res.status == "broken" and res.key_correct is not False


def test_sat_attack_timeout_reported(mults):
    parts = split(mults, 2)
    red = redact(mults, parts[2], select(mults, parts[2], 60).sids)
    res = sat_attack(red.circuit, oracle_from_circuit(mults), timeout=2)
    assert res.status == "timeout" and 1.5 < res.seconds < 10


def test_efpga_fabric_programmed_equivalent(log2s):
    parts = split(log2s, 1)
    sids = select(log2s, parts[1], 20).sids
    region = set().union(*[parts[1].subs[s].gates for s in sids])
    r = build_fabric(log2s, region)
    rin, rout = region_ports(log2s, region)
    assert region_equivalent(apply_key(r.attack_circuit, r.attack_key), log2s, rin, rout)
    assert r.grid * r.grid * FabricParams().N >= r.luts
    assert r.bitstream_bits > sum(1 for _ in r.attack_key) // 4


def test_routing_dominates_clb_area():
    _, _, share, _ = fabric_area(FabricParams(), 2)
    assert 0.7 <= share <= 0.8          # Fig. 1(b): ~75 % of a CLB is routing
```

## FILE: tests/test_lut_redaction.py

```python
import random

from evolute.lut import redact, mux_tree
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
        exp = sum(len(parts[it].subs[s].outputs) << len(parts[it].subs[s].inputs) for s in sel.sids)
        assert red.key_bits == exp == len(red.circuit.key_inputs)
        assert check_key(red.circuit, red.key, log2s) is True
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
```

## FILE: tests/test_netlist_io.py

```python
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
```

## FILE: tests/test_pipeline.py

```python
from evolute.pipeline import Config, run_benchmark


def test_end_to_end_unit_area(log2s):
    cfg = Config(iterations=[1, 2], ks=[5, 15], timeout=30, area="unit")
    rec = run_benchmark("log2_s", log2s, cfg, log=lambda m: None)
    assert rec["points"] and rec["efpga"]
    assert all(p["correct_key_equivalent"] for p in rec["points"])
    assert all(e["correct_key_equivalent"] for e in rec["efpga"])
    it1 = [p for p in rec["points"] if p["iteration"] == 1]
    it2 = [p for p in rec["points"] if p["iteration"] == 2]
    # coarser iteration -> more key bits for the same number of LUTs (Sec. IV (iii))
    assert it2[0]["key_bits"] > it1[0]["key_bits"]
    # eFPGA redaction of the same logic costs far more area
    assert all(e["area_overhead_pct"] > max(p["area_overhead_pct"] for p in rec["points"]) for e in rec["efpga"])
```

## FILE: tests/test_selection.py

```python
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
```

## FILE: tests/test_splitter.py

```python
from evolute.splitter import split, verify_structure, reassemble, iter0, split_iteration
from evolute.equiv import equivalent, sim_equivalent


def test_c17_iterations(c17):
    parts = split(c17)
    assert len(parts[0]) == len(c17.gates)          # iter0: one gate per sub-circuit
    assert len(parts[-1]) == 1                       # iterN: whole IP
    sizes = [len(p) for p in parts]
    assert sizes == sorted(sizes, reverse=True)      # fine -> coarse
    for p in parts:
        verify_structure(c17, p)
        assert equivalent(reassemble(c17, p), c17)


def test_each_subcircuit_processed_once(log2s):
    p0 = iter0(log2s)
    p1 = split_iteration(log2s, p0)
    # pairwise merging: every new sub-circuit is made of at most 2 old ones
    assert all(len(s.gates) <= 2 for s in p1.subs.values())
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
```

## EXECUTION LOG: results/logs/pytest.log

```text
============================= test session starts ==============================
platform linux -- Python 3.13.18, pytest-9.1.1, pluggy-1.6.0 -- /usr/local/bin/python3
cachedir: .pytest_cache
rootdir: /home/user/evolute-repro
plugins: anyio-4.15.1, platformdirs-4.14.10
collecting ... collected 19 items

tests/test_attack_efpga.py::test_sat_attack_breaks_small_redaction PASSED [  5%]
tests/test_attack_efpga.py::test_sat_attack_timeout_reported PASSED      [ 10%]
tests/test_attack_efpga.py::test_efpga_fabric_programmed_equivalent PASSED [ 15%]
tests/test_attack_efpga.py::test_routing_dominates_clb_area PASSED       [ 21%]
tests/test_lut_redaction.py::test_mux_tree_is_universal PASSED           [ 26%]
tests/test_lut_redaction.py::test_key_length_and_correct_key PASSED      [ 31%]
tests/test_lut_redaction.py::test_wrong_key_corrupts PASSED              [ 36%]
tests/test_netlist_io.py::test_c17_truth PASSED                          [ 42%]
tests/test_netlist_io.py::test_bench_roundtrip PASSED                    [ 47%]
tests/test_netlist_io.py::test_epfl_aiger_headers PASSED                 [ 52%]
tests/test_netlist_io.py::test_verilog_writer PASSED                     [ 57%]
tests/test_pipeline.py::test_end_to_end_unit_area PASSED                 [ 63%]
tests/test_selection.py::test_eq1_by_hand PASSED                         [ 68%]
tests/test_selection.py::test_conflict_is_direct_connection PASSED       [ 73%]
tests/test_selection.py::test_rocgc_prefers_non_interfering PASSED       [ 78%]
tests/test_selection.py::test_random_strategy_differs PASSED             [ 84%]
tests/test_splitter.py::test_c17_iterations PASSED                       [ 89%]
tests/test_splitter.py::test_each_subcircuit_processed_once PASSED       [ 94%]
tests/test_splitter.py::test_boundaries_and_function PASSED              [100%]

======================== 19 passed in 65.89s (0:01:05) =========================
```

## EXECUTION LOG: results/logs/run_summary.md

```text
# Experiment console output (excerpt, see results/logs/*.log for the full logs)

$ python -m evolute table2 ...   # table2_epfl_a.log
[sin] gates=8985 area=7648.0 sub-circuits/iter=[8985, 4575, 2659]
[sin] iter1 k=  5 |k|=    44 a%=   0.74 t= 180.554s timeout eq=True
[sin] iter1 eFPGA(k=5) a%=145.46 bits=1792 attack=timeout
[sin] iter2 k=  5 |k|=   216 a%=   4.66 t= 180.032s timeout eq=True
[sin] iter2 eFPGA(k=5) a%=145.35 bits=1792 attack=timeout
[square] gates=35693 area=28753.5 sub-circuits/iter=[35693, 18196, 10018]

$ python -m evolute table2 ...   # table2_epfl_b.log
[arbiter] gates=23361 area=18657.8 sub-circuits/iter=[23361, 11862, 6015]
[arbiter] iter1 k=  5 |k|=    80 a%=   0.64 t=   9.095s broken eq=True
[arbiter] iter1 k= 25 |k|=   400 a%=   3.21 t= 180.094s timeout eq=True
[arbiter] iter1 eFPGA(k=25) a%=230.38 bits=6912 attack=timeout
[arbiter] iter2 k=  5 |k|=   240 a%=   2.15 t=  65.108s broken eq=True

$ python -m evolute table2 ...   # table2_scaled.log
[sin_s] gates=5638 area=2356.5 sub-circuits/iter=[5638, 2834, 1557]
[sin_s] iter1 k=  5 |k|=    60 a%=   0.26 t=   8.868s broken eq=True
[sin_s] iter1 k= 25 |k|=   212 a%=  12.16 t= 120.015s timeout eq=True
[sin_s] iter1 eFPGA(k=25) a%=1037.5 bits=3936 attack=timeout
[sin_s] iter2 k=  5 |k|=   144 a%=   9.29 t=  13.365s broken eq=True
[sin_s] iter2 k= 25 |k|=   616 a%=  23.46 t= 120.044s timeout eq=True
[sin_s] iter2 eFPGA(k=25) a%=2831.14 bits=10720 attack=timeout
[square_s] gates=3098 area=1242.0 sub-circuits/iter=[3098, 1563, 882]
[square_s] iter1 k=  5 |k|=    40 a%=   2.85 t=  44.529s broken eq=True
[square_s] iter1 k= 25 |k|=   200 a%=  26.07 t=  69.275s broken eq=True
[square_s] iter1 k= 30 |k|=   236 a%=  26.58 t=  87.641s broken eq=True

$ python -m evolute table2 ...   # fig6_arbiter_s.log
[arbiter_s] gates=1461 area=1234.8 sub-circuits/iter=[1461, 764, 408]
[arbiter_s] iter1 k=  5 |k|=    52 a%=   5.75 t=   0.855s broken eq=True
[arbiter_s] iter1 k= 10 |k|=   116 a%=  13.12 t=   5.582s broken eq=True
[arbiter_s] iter1 k= 15 |k|=   172 a%=  19.32 t=   7.945s broken eq=True
[arbiter_s] iter1 k= 20 |k|=   236 a%=  26.69 t=  11.827s broken eq=True
[arbiter_s] iter1 k= 25 |k|=   280 a%=  31.28 t=   18.16s broken eq=True
[arbiter_s] iter1 k= 30 |k|=   336 a%=  37.48 t=  22.486s broken eq=True
[arbiter_s] iter1 k= 35 |k|=   384 a%=  42.52 t=  33.132s broken eq=True
[arbiter_s] iter1 k= 40 |k|=   432 a%=  47.67 t=  45.708s broken eq=True
[arbiter_s] iter1 k= 50 |k|=   536 a%=  59.24 t=  49.422s broken eq=True
[arbiter_s] iter1 k= 60 |k|=   612 a%=  66.91 t=   65.21s broken eq=True
[arbiter_s] iter1 k= 75 |k|=   788 a%=  87.01 t= 120.212s timeout eq=True
[arbiter_s] iter1 k= 90 |k|=   892 a%=  97.48 t= 120.013s timeout eq=True
[arbiter_s] iter1 eFPGA(k=90) a%=25761.05 bits=51040 attack=timeout
[arbiter_s] iter2 k=  5 |k|=   232 a%=  30.85 t=  14.352s broken eq=True
[arbiter_s] iter2 k= 10 |k|=   496 a%=  66.98 t=  51.734s broken eq=True
[arbiter_s] iter2 k= 15 |k|=   696 a%=   93.6 t= 103.316s broken eq=True
[arbiter_s] iter2 k= 20 |k|=   944 a%= 127.49 t= 120.156s timeout eq=True
```
