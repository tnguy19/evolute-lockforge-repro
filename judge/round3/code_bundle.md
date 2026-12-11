# Code bundle for the LLM-B judge (code + complete execution logs only)
Files included: evolute/__init__.py, evolute/__main__.py, evolute/area.py, evolute/backends.py, evolute/cnf.py, evolute/efpga.py, evolute/equiv.py, evolute/io.py, evolute/lut.py, evolute/netlist.py, evolute/pipeline.py, evolute/sat_attack.py, evolute/selection.py, evolute/splitter.py, scripts/ablation_selection.py, scripts/gen_scaled_benchmarks.py, scripts/make_judge_bundle.py, scripts/make_tables.py, scripts/run_all.sh, requirements.txt, tests/conftest.py, tests/test_attack_efpga.py, tests/test_backends.py, tests/test_lut_redaction.py, tests/test_netlist_io.py, tests/test_pipeline.py, tests/test_selection.py, tests/test_splitter.py
Data files in the repository but not inlined (binary/large): benchmarks/epfl/*.aig (EPFL suite, lsils/benchmarks); benchmarks/scaled/*.aig + .v (generated); benchmarks/iscas/c17.bench; pdk/NangateOpenCellLibrary_typical.lib (+ SHA256SUMS); results/*.json (raw results); results/fig6_arbiter_s.png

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
    r.add_argument("--fold-outputs", action="store_true", help="BUF/NOT for outputs with a duplicate table")
    a = sp.add_parser("attack"); a.add_argument("locked"); a.add_argument("oracle")
    a.add_argument("--timeout", type=float, default=60)
    t = sp.add_parser("table2"); t.add_argument("bench", nargs="+")
    t.add_argument("--iters", type=int, nargs="+", default=[1, 2])
    t.add_argument("--ks", type=int, nargs="+", default=[5, 25, 30, 35, 60, 90, 150])
    t.add_argument("--timeout", type=float, default=60); t.add_argument("--area", default="yosys")
    t.add_argument("--efpga", default="python"); t.add_argument("--attack", default="pysat")
    t.add_argument("--strategy", default="rocgc"); t.add_argument("--max-inputs", type=int, default=8)
    t.add_argument("--w-ckt", type=float, default=0.5); t.add_argument("--no-stop", action="store_true")
    t.add_argument("--fold-outputs", action="store_true")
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
        if args.iter >= len(parts):
            ap.error(f"--iter {args.iter}: the splitter stops at iter{len(parts) - 1} for this circuit")
        sel = select(c, parts[args.iter], args.k, w_ckt=args.w_ckt, max_inputs=args.max_inputs,
                     strategy=args.strategy)
        red = redact(c, parts[args.iter], sel.sids, fold_outputs=args.fold_outputs)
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
        cfg = Config(fold_outputs=args.fold_outputs, iterations=args.iters, ks=args.ks, timeout=args.timeout, area=args.area, efpga=args.efpga,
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
# The Liberty file is shipped in pdk/ (sha256 in pdk/SHA256SUMS); the URL is only a fallback.
LIB_URL = ("https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/master/"
           "flow/platforms/nangate45/lib/NangateOpenCellLibrary_typical.lib")


def unit_area(c: Circuit) -> float:
    """Sum of Nangate45 X1 cell areas.  Gates that reach no output are removed first
    (synthesis would delete them too)."""
    c = c.copy()
    c.remove_dangling()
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


def _sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _expected_sha(path: Path) -> str | None:
    sums = path.parent / "SHA256SUMS"
    if not sums.exists():
        return None
    for line in sums.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == path.name:
            return parts[0]
    return None


def ensure_liberty(path: Path = DEFAULT_LIB) -> Path:
    """Return the Liberty file, downloading it if missing, and check it against
    pdk/SHA256SUMS when that file lists it (a mismatch raises, so area numbers are
    always computed with the recorded library)."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        import urllib.request
        urllib.request.urlretrieve(LIB_URL, path)
    want = _expected_sha(path)
    if want and _sha256(path) != want:
        raise RuntimeError(f"{path} does not match pdk/SHA256SUMS (expected {want})")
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
    grid = int(j["grid"])
    # An external compiler reports one implemented fabric; it is both the IO-bound and the
    # logic-bound figure (the pipeline's headline overhead reads the *_logic fields).
    return EFPGAResult(j["luts"], j["clbs"], grid, j["ios"], j["area"], j["routing_share"],
                       j["bitstream_bits"], grid_logic=int(j.get("grid_logic", grid)),
                       area_logic=float(j.get("area_logic", j["area"])),
                       bitstream_logic=int(j.get("bitstream_logic", j["bitstream_bits"])))


EFPGA = {"python": build_fabric, "openfpga": _openfpga}


# --------------------------------------------------------------------- attack
def _command_attack(locked: Circuit, oracle_circuit: Circuit, timeout: float, correct_key=None, **_) -> AttackResult:
    """EVOLUTE_ATTACK_CMD <locked.bench> <oracle.bench> <timeout>; its last stdout line must be
    exactly 'broken' or 'timeout'.  External tools report no DIP count (iterations=-1) and the
    key is not re-verified here."""
    cmd = os.environ["EVOLUTE_ATTACK_CMD"]
    with tempfile.TemporaryDirectory() as d:
        lb, ob = Path(d) / "locked.bench", Path(d) / "oracle.bench"
        write_bench(locked, lb)
        write_bench(oracle_circuit, ob)
        t = time.time()
        try:
            out = subprocess.run(cmd.split() + [str(lb), str(ob), str(timeout)], capture_output=True, text=True,
                                 timeout=timeout + 30).stdout
            last = out.strip().splitlines()[-1].strip().lower() if out.strip() else ""
            st = "broken" if last == "broken" else "timeout"   # exact last-line match
        except subprocess.TimeoutExpired:
            st = "timeout"
        return AttackResult(st, time.time() - t, -1)


def _pysat_attack(locked: Circuit, oracle_circuit: Circuit, timeout: float, solver: str = "g4",
                  correct_key=None, **_) -> AttackResult:
    return sat_attack(locked, oracle_from_circuit(oracle_circuit), timeout=timeout, solver_name=solver,
                      verify_with=oracle_circuit, correct_key=correct_key)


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


def encode_simplified(c: Circuit, cnf: CNF, lits: Dict[str, int], const: Dict[str, int], order, gates: set):
    """Encode ``gates`` with forward constant propagation.

    ``lits`` maps already-encoded nets to CNF literals (negative literals allowed),
    ``const`` maps nets with a known 0/1 value.  Gates whose output is decided by
    constants are not encoded at all (stored in ``const``), and gates that reduce
    to a single input (AND(1, x), MUX with a constant select, NOT, BUF, ...) become
    aliases (possibly negated) of that input instead of new variables.  Used by the
    SAT attack for each DIP, where every key-independent net is a constant: the LUT
    MUX trees driven by primary-input selects collapse to the addressed key bit.
    """
    for n in order:
        if n not in gates or n in lits or n in const:
            continue
        g = c.gates[n]
        op = g.op
        ins = [(const[f], None) if f in const else (None, lits[f]) for f in g.fanins]
        cv = [v for v, _ in ins if v is not None]
        lv = [l for v, l in ins if v is None]
        if op == "CONST0" or op == "CONST1":
            const[n] = int(op == "CONST1"); continue
        if op in ("BUF", "NOT"):
            inv = op == "NOT"
            if cv:
                const[n] = cv[0] ^ inv
            else:
                lits[n] = -lv[0] if inv else lv[0]
            continue
        if op in ("AND", "NAND", "OR", "NOR"):
            dom = 0 if op in ("AND", "NAND") else 1          # dominating constant
            neg = op in ("NAND", "NOR")
            if dom in cv:
                const[n] = dom ^ neg; continue
            lv = list(dict.fromkeys(lv))
            if not lv:
                const[n] = (1 - dom) ^ neg; continue
            if len(lv) == 1:
                lits[n] = -lv[0] if neg else lv[0]; continue
            if any(-l in lv for l in lv):                   # x & ~x
                const[n] = dom ^ neg; continue
            o = cnf.new()
            gate_clauses(cnf, "AND" if dom == 0 else "OR", o, lv)
            lits[n] = -o if neg else o
            continue
        if op in ("XOR", "XNOR"):
            p = (sum(cv) & 1) ^ (op == "XNOR")
            if not lv:
                const[n] = p; continue
            if len(lv) == 1:
                lits[n] = -lv[0] if p else lv[0]; continue
            o = cnf.new()
            gate_clauses(cnf, "XOR", o, lv)
            lits[n] = -o if p else o
            continue
        if op == "MUX":
            (sc, sl), (ac, al), (bc, bl) = ins
            if sc is not None:
                v, l = (bc, bl) if sc else (ac, al)
                if v is not None:
                    const[n] = v
                else:
                    lits[n] = l
                continue
            if ac is not None and bc is not None:
                if ac == bc:
                    const[n] = ac
                else:
                    lits[n] = sl if bc else -sl
                continue
            if ac is None and bc is None and al == bl:
                lits[n] = al; continue
            a = al if ac is None else cnf.const(bool(ac))
            b = bl if bc is None else cnf.const(bool(bc))
            o = cnf.new()
            gate_clauses(cnf, "MUX", o, [sl, a, b])
            lits[n] = o
            continue
        raise ValueError(op)
    return lits, const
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
    grid: int                 # IO-and-logic-bound grid side (what a real fabric must provide)
    ios: int
    area: float               # area of the IO-and-logic-bound fabric
    routing_share: float
    bitstream_bits: int
    grid_logic: int = 0       # grid side if IO were not a constraint (lower bound)
    area_logic: float = 0.0   # fabric area for that logic-bound grid
    bitstream_logic: int = 0
    attack_circuit: Circuit | None = None
    attack_key: Dict[str, int] = field(default_factory=dict)
    layout: Dict = field(default_factory=dict)
    bitstream: List[int] = field(default_factory=list)

    def as_dict(self):
        return {"luts": self.luts, "clbs": self.clbs, "grid": f"{self.grid}x{self.grid}", "ios": self.ios,
                "area": round(self.area, 2), "routing_share": round(self.routing_share, 3),
                "bitstream_bits": self.bitstream_bits, "grid_logic_bound": f"{self.grid_logic}x{self.grid_logic}",
                "area_logic_bound": round(self.area_logic, 2), "bitstream_logic_bound": self.bitstream_logic,
                "attack_key_bits": len(self.attack_key)}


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


def fabric_area(p: FabricParams):
    """Per-tile area (um^2) and configuration bits.  Returns (clb_area, io_area,
    routing_share, bits_per_clb, bits_per_io_tile).  Every configuration bit is a latch,
    both in the CLB and in the IO tile."""
    mux, latch, ff = NANGATE45["MUX2"], NANGATE45["LATCH"], NANGATE45["DFF"]
    lut = (2 ** p.K - 1) * mux + 2 ** p.K * latch
    logic = p.N * (lut + ff + mux + latch)               # LUT + FF + registered/comb. select (1 bit)
    cb_in = int(p.W * p.Fc) + p.N                        # connection block mux width per LUT input
    cb_bits = math.ceil(math.log2(cb_in))
    cb = p.N * p.K * ((cb_in - 1) * mux + cb_bits * latch)
    sb = 2 * p.W * (2 * mux + 2 * latch)                 # Wilton Fs=3: 3:1 mux (2 bits) per track end
    out_bits = 2 * p.W                                   # CLB output pins -> track switches
    ob = out_bits * (mux + latch)
    routing = cb + sb + ob
    clb = logic + routing
    io_bits_per_pin = 3                                  # direction + 2 track-select bits
    io = p.io_per_tile * (2 * mux + io_bits_per_pin * latch)
    bits_clb = p.N * (2 ** p.K + 1) + p.N * p.K * cb_bits + 2 * p.W * 2 + out_bits
    return clb, io, routing / clb, bits_clb, p.io_per_tile * io_bits_per_pin


def build_fabric(c: Circuit, region: Set[str], p: FabricParams = FabricParams(),
                 attack_netlist: bool = True, key_prefix: str = "keyinput") -> EFPGAResult:
    """Size a fabric for ``region``.  Two numbers are reported: the grid a real fabric
    needs (enough CLBs *and* enough perimeter IO; the paper notes that whichever
    requirement dominates leaves the other under-used) and a logic-bound lower bound
    that ignores the IO requirement."""
    rin, rout = region_ports(c, region)
    luts = pack_luts(c, region, p.K)
    L = len(luts)
    ios = len(rin) + len(rout)
    clbs = math.ceil(L / p.N)
    clb_a, io_a, share, bits_clb, bits_io = fabric_area(p)

    def grid(io_bound: bool):
        s = 1
        while s * s < clbs or (io_bound and 4 * s * p.io_per_tile < ios):
            s += 1
        return s

    def cost(s):
        return s * s * clb_a + 4 * s * io_a, s * s * bits_clb + 4 * s * bits_io

    s_io, s_lg = grid(True), grid(False)
    a_io, b_io = cost(s_io)
    a_lg, b_lg = cost(s_lg)
    res = EFPGAResult(L, clbs, s_io, ios, a_io, share, b_io, s_lg, a_lg, b_lg)
    if attack_netlist:
        res.attack_circuit, res.attack_key, res.layout = _attack_netlist(c, region, luts, rin, rout, p, key_prefix)
        res.bitstream = generate_bitstream(res, p)
    return res


def generate_bitstream(res: "EFPGAResult", p: FabricParams) -> List[int]:
    """Emit the full configuration bitstream of the IO-and-logic-bound fabric.

    Per-CLB frame (in this order): N x (2^K LUT bits + 1 FF-bypass bit), N*K connection-box
    select fields of ceil(log2(Fc*W+N)) bits, 4W switch-box bits, 2W output-switch bits;
    then 4*s IO tiles of io_per_tile*3 bits.  Mapped LUT i is placed in CLB i // N, slot
    i % N; its truth table and the routing selects of the programmed netlist are written
    into the frame, unused resources are 0 (bypassed).  ``decode_lut_bits`` reads the LUT
    fields back, so the stream can be checked against the programmed (attacked) netlist."""
    clb_a, io_a, share, bits_clb, bits_io = fabric_area(p)
    cb_bits = math.ceil(math.log2(int(p.W * p.Fc) + p.N))
    key = res.attack_key
    frames = []
    for c in range(res.grid * res.grid):
        f = []
        for slot in range(p.N):
            i = c * p.N + slot
            if i < len(res.layout["luts"]):
                f += [key[k] for k in res.layout["luts"][i]["lut_bits"]] + [1]
            else:
                f += [0] * (2 ** p.K + 1)
        for slot in range(p.N):
            i = c * p.N + slot
            sels = res.layout["luts"][i]["pin_selects"] if i < len(res.layout["luts"]) else []
            for j in range(p.K):
                v = [key[k] for k in sels[j]] if j < len(sels) else []
                f += (v + [0] * cb_bits)[:cb_bits]
        f += [0] * (4 * p.W + 2 * p.W)
        assert len(f) == bits_clb
        frames += f
    io = [0] * (4 * res.grid * bits_io)
    flat_out = [key[k] for sels in res.layout["outputs"] for k in sels]
    io[:len(flat_out)] = flat_out
    return frames + io


def decode_lut_bits(bitstream: List[int], n_luts: int, p: FabricParams) -> List[List[int]]:
    _, _, _, bits_clb, _ = fabric_area(p)
    out = []
    for i in range(n_luts):
        base = (i // p.N) * bits_clb + (i % p.N) * (2 ** p.K + 1)
        out.append(bitstream[base: base + 2 ** p.K])
    return out


def program_from_bitstream(res: "EFPGAResult", p: FabricParams, bitstream: List[int] | None = None) -> Dict[str, int]:
    """Decode a configuration bitstream into the key of the attack netlist, i.e. program
    the fabric from the stream alone (no access to ``res.attack_key``).

    Field mapping (see ``generate_bitstream``): LUT bits -> the LUT's MUX-tree keys; each
    connection-box field holds the source index in its low ``log2(sel_width)`` bits (the
    netlist models the CB as a sel_width:1 mux, the physical field is
    ceil(log2(Fc*W+N)) bits wide, so the upper bits must be 0); output-switch selects sit
    at the start of the IO frames.  Unused fields must be 0.  Raises ValueError on a stream
    that violates this layout."""
    bs = res.bitstream if bitstream is None else bitstream
    _, _, _, bits_clb, bits_io = fabric_area(p)
    if len(bs) != res.grid * res.grid * bits_clb + 4 * res.grid * bits_io:
        raise ValueError("bitstream length does not match the fabric")
    cb_bits = math.ceil(math.log2(int(p.W * p.Fc) + p.N))
    sb = int(math.log2(p.sel_width))
    key: Dict[str, int] = {}
    luts = res.layout["luts"]
    for i, l in enumerate(luts):
        clb, slot = divmod(i, p.N)
        base = clb * bits_clb + slot * (2 ** p.K + 1)
        for k, b in zip(l["lut_bits"], bs[base: base + 2 ** p.K]):
            key[k] = b
        cb0 = clb * bits_clb + p.N * (2 ** p.K + 1) + slot * p.K * cb_bits
        for j, sels in enumerate(l["pin_selects"]):
            field_ = bs[cb0 + j * cb_bits: cb0 + (j + 1) * cb_bits]
            if any(field_[sb:]):
                raise ValueError(f"CB field of LUT {i} pin {j} selects a track the model does not have")
            for k, b in zip(sels, field_[:sb]):
                key[k] = b
    io0 = res.grid * res.grid * bits_clb
    pos = io0
    for sels in res.layout["outputs"]:
        for k in sels:
            key[k] = bs[pos]
            pos += 1
    if set(key) != set(res.attack_key):
        raise ValueError("bitstream does not cover every configuration bit of the netlist")
    return key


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
        return sels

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
    layout = {"luts": [], "outputs": []}
    lut_net = {}
    tainted = set(x for x in rin if x in tfo)
    pool = [x for x in rin if x not in tfo]
    for i, (o, ins, gates) in enumerate(luts):
        tt = _lut_tt(c, gates, ins, o)
        pins, pin_sels = [], []
        for j in range(p.K):
            pin = f"fab_l{i}_in{j}"
            src = ins[j] if j < len(ins) else ins[0] if ins else None
            if src is None:
                out.add_gate(pin, "CONST0", [])
            else:
                pin_sels.append(route(pin, lut_net.get(src, src), pool))
            pins.append(pin)
        # LUT-K truth table extended over unused pins (don't care -> replicate)
        full = []
        for idx in range(1 << p.K):
            full.append(tt[idx & ((1 << len(ins)) - 1)] if ins else tt[0])
        ln = f"fab_l{i}_o"
        lkeys = [newkey(b) for b in full]
        mux_tree(out, ln, pins, lkeys, prefix=ln)
        layout["luts"].append({"lut_bits": lkeys, "pin_selects": pin_sels})
        lut_net[o] = ln
        if any(x in tainted for x in ins):
            tainted.add(o)
        else:
            pool.append(ln)
    # region outputs: the original net names are now driven through output routing muxes
    lut_outs = [lut_net[o] for o, _, _ in luts if o not in tainted]
    for o in rout:
        layout["outputs"].append(route(o, lut_net[o], lut_outs))
    out.check()
    return out, key, layout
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
    """Read ISCAS .bench.  Primary inputs whose name starts with ``key_prefix`` are
    treated as key inputs (the convention of locked-benchmark suites); pass
    ``key_prefix=None`` to read every input as a primary input."""
    path = Path(path)
    c = Circuit(path.stem)
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"^INPUT\((.+)\)$", line)
        if m:
            n = m.group(1).strip()
            (c.add_key if key_prefix and n.startswith(key_prefix) else c.add_input)(n)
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
    used = set()

    def uniq(n):
        base, j = n, 1
        while n in used:          # sanitised symbol names may collide
            n = f"{base}_{j}"; j += 1
        used.add(n)
        return n

    for i, lit in enumerate(in_lits):
        n = uniq(names.get(("i", i), f"pi{i}"))
        var_net[lit >> 1] = n
        c.add_input(n)
    onames = [uniq(names.get(("o", i), f"po{i}")) for i in range(len(out_lits))]
    for lhs, _, _ in ands:
        var_net[lhs >> 1] = uniq(f"_n{lhs >> 1}")

    def net(lit):
        if lit == 0 or lit == 1:
            cn = "const0" if lit == 0 else "const1"
            if cn not in c.gates:
                c.add_gate(cn, "CONST0" if lit == 0 else "CONST1", [])
            return cn
        base = var_net[lit >> 1]
        if lit & 1:
            inv = inv_name.get(base)
            if inv is None:
                inv = inv_name[base] = uniq(base + "_inv")
                c.add_gate(inv, "NOT", [base])
            return inv
        return base

    inv_name = {}

    for lhs, r0, r1 in ands:
        c.add_gate(var_net[lhs >> 1], "AND", [net(r0), net(r1)])
    for i, lit in enumerate(out_lits):
        oname = onames[i]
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


def lut_support(circuit: Circuit, sub: SubCircuit, part: Partition | None = None):
    """LUT select signals for ``sub``.

    An input port driven (outside the sub-circuit) by a NOT/BUF chain is traced back
    to the chain's root, so a sub-circuit that reads both ``x`` and ``NOT x`` gets a
    single select line ``x`` (the inversion is folded into the truth table).  This
    removes LUT entries that could never be addressed.  Only inverters that form a
    sub-circuit of their own (no logic gate, so never redacted) are traced through:
    an inverter inside another sub-circuit may be replaced by that sub-circuit's LUT,
    and its fan-in may then no longer exist.
    Returns (support, {port: (root, inverted)})."""
    def traceable(r):
        if r not in circuit.gates or circuit.gates[r].op not in ("NOT", "BUF") or r in sub.gates:
            return False
        if part is None:
            return True
        other = part.subs[part.owner[r]]
        return all(circuit.gates[g].op in ("NOT", "BUF") for g in other.gates)

    trace = {}
    support: List[str] = []
    for i in sub.inputs:
        r, inv = i, 0
        while traceable(r):
            inv ^= circuit.gates[r].op == "NOT"
            r = circuit.gates[r].fanins[0]
        trace[i] = (r, inv)
        if r not in support:
            support.append(r)
    return support, trace


def truth_table(circuit: Circuit, sub: SubCircuit, out: str, support=None, part=None) -> List[int]:
    """Truth table of output ``out`` of ``sub`` over its LUT support (index = sum s_i 2^i).
    Pass ``part`` (or a precomputed ``support``) so the support is traced exactly as
    ``redact`` traces it."""
    support, trace = lut_support(circuit, sub, part) if support is None else support
    words, nbits = exhaustive_words(support)
    order = [g for g in circuit.topo_order() if g in sub.gates]
    mask0 = (1 << nbits) - 1
    v = {i: (words[r] ^ (mask0 if inv else 0)) for i, (r, inv) in trace.items()}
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


def redact(circuit: Circuit, part: Partition, sids: List[int], key_prefix: str = "keyinput",
           fold_outputs: bool = False) -> Redacted:
    """Replace every selected sub-circuit by one MUX-tree LUT per output port.

    key length for a sub-circuit with n (support) inputs and m outputs = m * 2^n
    (the paper's formula, default).  An output whose truth table equals another output's
    table, or its complement, is *redundant* (e.g. a sub-circuit exporting both d and NOT d).
    Redundant outputs are always counted in ``luts[i]['redundant_outputs']``; with
    ``fold_outputs=True`` they are rebuilt as BUF/NOT of the first LUT instead of
    getting their own LUT, which shortens the key but exposes that relation in the netlist."""
    c = circuit.copy(circuit.name + f"_evolute_it{part.iteration}_k{len(sids)}")
    key: Dict[str, int] = {}
    luts = []
    kid = 0
    for sid in sids:
        sub = part.subs[sid]
        sup = lut_support(circuit, sub, part)
        tts = {o: truth_table(circuit, sub, o, sup) for o in sub.outputs}
        for g in sub.gates:                  # remove the original cone
            del c.gates[g]
        seen: Dict[tuple, tuple] = {}        # truth table -> (output that owns the LUT, inverted?)
        redundant, folded, owned = 0, 0, []
        for o in sub.outputs:
            t = tuple(tts[o])
            if t in seen:
                redundant += 1
                if fold_outputs:
                    src, inv = seen[t]
                    c.add_gate(o, "NOT" if inv else "BUF", [src])
                    folded += 1
                    continue
            else:
                seen[t] = (o, 0)
                seen.setdefault(tuple(1 - b for b in t), (o, 1))
            knames = []
            for bit in tts[o]:
                kn = f"{key_prefix}{kid}"
                kid += 1
                c.add_key(kn)
                key[kn] = bit
                knames.append(kn)
            mux_tree(c, o, list(sup[0]), knames, prefix=f"lut{sid}_{o}")
            owned.append(o)
        m = len(sub.outputs) - folded
        luts.append({"sid": sid, "inputs": len(sup[0]), "ports_in": len(sub.inputs), "outputs": m,
                     "outputs_total": len(sub.outputs), "redundant_outputs": redundant,
                     "gates_removed": sub.size, "key_bits": m << len(sup[0]),
                     "selects": list(sup[0]),
                     "outs": owned})
    c.check()
    return Redacted(c, key, luts)


def effective_key_bits(red: "Redacted", circuit: Circuit, nbits: int = 1 << 14, seed: int = 0) -> int:
    """Lower bound on the number of key bits that are *addressable*: for every LUT,
    count the distinct select patterns observed under ``nbits`` random primary-input
    patterns (times the number of outputs).  Entries never addressed are don't-cares
    for the attacker and the oracle alike, so ``key_bits`` overstates entropy."""
    import random as _r
    rng = _r.Random(seed)
    words = {n: rng.getrandbits(nbits) for n in circuit.inputs}
    v = circuit.simulate(words, nbits)
    tot = 0
    for l in red.luts:
        sel = [v[x] for x in l["selects"]]
        seen = set()
        for p in range(nbits):
            seen.add(tuple((w >> p) & 1 for w in sel))
            if len(seen) == 1 << len(sel):
                break
        tot += len(seen) * l["outputs"]
    return tot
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
from .area import NANGATE45, unit_area
from .lut import effective_key_bits, redact
from .netlist import Circuit
from .sat_attack import apply_key
from .selection import select
from .splitter import Partition, split, verify_structure, reassemble, reassembly_isomorphic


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
    fold_outputs: bool = False    # True: redundant outputs (same/complement table) become BUF/NOT
    stop_at_timeout: bool = True  # like the paper: stop increasing k once a TO is met
    fabric: FabricParams = field(default_factory=FabricParams)
    seed: int = 0


def prepare(circuit: Circuit, cfg: Config) -> List[Partition]:
    """Split + verify every iteration that will be used (structural + functional)."""
    parts = split(circuit, max(cfg.iterations))
    for p in parts[1:]:
        verify_structure(circuit, p)
        top = reassemble(circuit, p)
        assert reassembly_isomorphic(circuit, p, top), "reassembled netlist differs from the original"
        assert sim_equivalent(top, circuit, 1024), "split/merge changed the function"
    return parts


def _overhead(a: float, base: float) -> float:
    return round(100 * (a - base) / base, 2)


def redaction_point(circuit: Circuit, part: Partition, k: int, cfg: Config, base_area: float,
                    base_unit: float | None = None) -> Dict:
    """One row of Table II for LUT redaction.

    Area is reported three ways so the numbers can be cross-checked:
    * ``area_overhead_pct``         -- configured back-end (Yosys/ABC by default), key bits as free inputs
                                       (paper's convention: key lives in tamper-proof memory);
    * ``area_overhead_unit_pct``    -- deterministic Nangate45 cell-count model (no synthesis noise);
    * ``area_overhead_keystore_pct``-- back-end area + one config latch per key bit, i.e. the same
                                       storage accounting as the eFPGA fabric model.
    """
    t0 = time.time()
    sel = select(circuit, part, k, w_ckt=cfg.w_ckt, max_inputs=cfg.max_inputs, strategy=cfg.strategy, seed=cfg.seed)
    red = redact(circuit, part, sel.sids, fold_outputs=cfg.fold_outputs)
    region = set().union(*[part.subs[s].gates for s in sel.sids]) if sel.sids else set()
    rin, rout = region_ports(circuit, region)
    unlocked = apply_key(red.circuit, red.key)
    ok = region_equivalent(unlocked, circuit, rin, rout) and sim_equivalent(unlocked, circuit, 2048)
    a = backends.get_area(cfg.area)(red.circuit)
    base_unit = base_unit if base_unit is not None else unit_area(circuit)
    au = unit_area(red.circuit)
    att = backends.ATTACKS[cfg.attack](red.circuit, circuit, cfg.timeout, correct_key=red.key)
    edges = set(part.edges(circuit))
    sids = sel.sids
    adj = sum(1 for i, x in enumerate(sids) for y in sids[i + 1:] if (x, y) in edges or (y, x) in edges)
    return {"iteration": part.iteration, "k": len(sids), "requested_k": k, "key_bits": red.key_bits,
            "effective_key_bits": effective_key_bits(red, circuit, seed=cfg.seed),
            "area": round(a, 3), "area_overhead_pct": _overhead(a, base_area),
            "area_overhead_unit_pct": _overhead(au, base_unit),
            "area_overhead_keystore_pct": _overhead(a + red.key_bits * NANGATE45["LATCH"], base_area),
            "correct_key_equivalent": bool(ok), "attack": att.as_dict(), "adjacent_pairs_selected": adj,
            "lut_inputs": [l["inputs"] for l in red.luts], "lut_outputs": [l["outputs"] for l in red.luts],
            "gates_redacted": len(region),
            "redundant_outputs": sum(l["redundant_outputs"] for l in red.luts),
            "key_bits_folded": sum((l["outputs_total"] - l["redundant_outputs"]) << l["inputs"] for l in red.luts), "seconds": round(time.time() - t0, 2), "sids": sids}


def efpga_point(circuit: Circuit, part: Partition, sids: List[int], cfg: Config, base_area: float,
                run_attack: bool = True) -> Dict:
    """Coarse-grained eFPGA redaction of exactly the same logic as ``sids``.

    The fabric is analytic (Nangate45 cell areas); the removed region is costed with the
    same back-end as the base design, so total = base - region + fabric."""
    region = set().union(*[part.subs[s].gates for s in sids])
    rin, rout = region_ports(circuit, region)
    res = backends.EFPGA[cfg.efpga](circuit, region, cfg.fabric, attack_netlist=run_attack)
    area_fn = backends.get_area(cfg.area)
    reg_c = Circuit("region", list(rin), [], list(rout), {g: circuit.gates[g] for g in region})
    region_area = area_fn(reg_c)
    total = base_area - region_area + res.area
    total_lg = base_area - region_area + res.area_logic
    out = {"iteration": part.iteration, "k": len(sids), "fabric": res.as_dict(), "region_area": round(region_area, 3),
           "area": round(total, 3), "area_overhead_pct": _overhead(total, base_area),
           "area_overhead_logic_bound_pct": _overhead(total_lg, base_area),
           "key_bits": res.bitstream_bits, "key_bits_logic_bound": res.bitstream_logic,
           "attack_key_bits": len(res.attack_key)}
    if run_attack and res.attack_circuit is not None:
        ok = region_equivalent(apply_key(res.attack_circuit, res.attack_key), circuit, rin, rout)
        from .efpga import program_from_bitstream
        # program the fabric from the emitted bitstream alone and check the function
        prog = program_from_bitstream(res, cfg.fabric)
        bs_ok = (len(res.bitstream) == res.bitstream_bits and
                 region_equivalent(apply_key(res.attack_circuit, prog), circuit, rin, rout))
        out["correct_key_equivalent"] = bool(ok)
        out["programmed_from_bitstream_equivalent"] = bool(bs_ok)
        out["attack"] = backends.ATTACKS[cfg.attack](res.attack_circuit, circuit, cfg.timeout,
                                                     correct_key=res.attack_key).as_dict()
    return out


def run_benchmark(name: str, circuit: Circuit, cfg: Config, log=print) -> Dict:
    t0 = time.time()
    parts = prepare(circuit, cfg)
    base = backends.get_area(cfg.area)(circuit)
    base_unit = unit_area(circuit)
    logic = sum(1 for g in circuit.gates.values() if g.op not in ("NOT", "BUF"))
    rec = {"benchmark": name, "inputs": len(circuit.inputs), "outputs": len(circuit.outputs),
           "gates": len(circuit.gates), "logic_gates": logic, "base_area": round(base, 3),
           "base_area_unit": round(base_unit, 3),
           "subcircuits_per_iter": [len(p) for p in parts], "config": _cfg_dict(cfg), "points": [], "efpga": []}
    log(f"[{name}] logic gates={logic} (+{len(circuit.gates) - logic} NOT/BUF) area={base:.1f} [{cfg.area}] "
        f"sub-circuits/iter={rec['subcircuits_per_iter']} timeout={cfg.timeout}s")
    for it in cfg.iterations:
        if it >= len(parts):
            log(f"[{name}] iter{it} not reached (circuit fully merged earlier)")
            continue
        last = None
        n_elig = None
        for k in cfg.ks:
            if n_elig is not None and k > n_elig:
                break  # ran out of eligible sub-circuits
            r = redaction_point(circuit, parts[it], k, cfg, base, base_unit)
            rec["points"].append(r)
            last = r
            at = r["attack"]
            log(f"[{name}] iter{it} k={r['k']:>3} |k|={r['key_bits']:>6} (eff>={r['effective_key_bits']}) "
                f"a%={r['area_overhead_pct']:>7} a%unit={r['area_overhead_unit_pct']:>7} "
                f"a%+keystore={r['area_overhead_keystore_pct']:>7} gates={r['gates_redacted']} "
                f"redundant_outs={r['redundant_outputs']} t={at['seconds']:>8}s {at['status']} "
                f"DIPs={at['iterations']} key_ok={at['key_correct']} correct_key_eq={r['correct_key_equivalent']}")
            if r["k"] < k:
                n_elig = r["k"]
            if cfg.stop_at_timeout and r["attack"]["status"] == "timeout":
                break
        if last is not None:
            e = efpga_point(circuit, parts[it], last["sids"], cfg, base)
            rec["efpga"].append(e)
            ea = e.get("attack", {})
            log(f"[{name}] iter{it} eFPGA(k={e['k']}) grid={e['fabric']['grid']} a%={e['area_overhead_pct']} "
                f"bits={e['key_bits']} | logic-bound grid={e['fabric']['grid_logic_bound']} "
                f"a%={e['area_overhead_logic_bound_pct']} bits={e['key_bits_logic_bound']} | attacked key="
                f"{e['attack_key_bits']} t={ea.get('seconds')}s {ea.get('status')} DIPs={ea.get('iterations')} "
                f"correct_key_eq={e.get('correct_key_equivalent')} from_bitstream_ok={e.get('programmed_from_bitstream_equivalent')} "
                f"key_ok={ea.get('key_correct')}")
    rec["seconds"] = round(time.time() - t0, 1)
    return rec


def _cfg_dict(cfg: Config) -> Dict:
    return asdict(cfg)
```

## FILE: evolute/sat_attack.py

```python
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
```

## FILE: evolute/splitter.py

```python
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
```

## FILE: scripts/ablation_selection.py

```python
"""Ablation of the selection step at an EQUAL KEY BUDGET (RoCGC + Eq. 1 vs score-only vs random).

Round-2 review: the first ablation compared strategies at equal k, so the key lengths
differed (424..632 bits), each point ran once, and four jobs shared the CPU.  Here:

* every strategy walks its own ranked list and keeps adding sub-circuits until the
  key reaches ``--budget`` bits (the last pick may overshoot; the actual bits are logged);
* deterministic strategies (rocgc, score) are attacked ``--repeats`` times and the
  median time is reported; random selection uses ``--seeds`` different seeds;
* everything runs in ONE process, serially (run nothing else in parallel).

usage: python scripts/ablation_selection.py --budget 512 --timeout 120 --out results/ablation_selection.json BENCH...
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evolute import backends  # noqa: E402
from evolute.lut import lut_support, redact  # noqa: E402
from evolute.selection import ranked_candidates  # noqa: E402
from evolute.splitter import split  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("bench", nargs="+")
ap.add_argument("--budget", type=int, default=512)
ap.add_argument("--iter", type=int, default=1)
ap.add_argument("--timeout", type=float, default=120)
ap.add_argument("--repeats", type=int, default=2)
ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
ap.add_argument("--out", required=True)
a = ap.parse_args()


def pick(c, part, strategy, seed):
    sel = ranked_candidates(c, part, strategy=strategy, seed=seed)
    sids, bits = [], 0
    for s in sel.ranked:
        if bits >= a.budget:
            break
        sub = part.subs[s]
        bits += len(sub.outputs) << len(lut_support(c, sub, part)[0])
        sids.append(s)
    return sids


rows = []
for b in a.bench:
    c = backends.load_benchmark(b)
    part = split(c, a.iter)[a.iter]
    edges = set(part.edges(c))
    runs = [("rocgc", 0, r) for r in range(a.repeats)] + [("score", 0, r) for r in range(a.repeats)] + \
           [("random", s, 0) for s in a.seeds]
    for strat, seed, rep in runs:
        sids = pick(c, part, strat, seed)
        red = redact(c, part, sids)
        adj = sum(1 for i, x in enumerate(sids) for y in sids[i + 1:] if (x, y) in edges or (y, x) in edges)
        t = time.time()
        att = backends.ATTACKS["pysat"](red.circuit, c, a.timeout, correct_key=red.key)
        row = {"benchmark": Path(b).stem, "strategy": strat, "seed": seed, "repeat": rep, "k": len(sids),
               "key_bits": red.key_bits, "gates_redacted": sum(part.subs[s].size for s in sids),
               "adjacent_pairs_selected": adj, "attack": att.as_dict()}
        rows.append(row)
        print(json.dumps(row), flush=True)
        Path(a.out).write_text(json.dumps({"budget": a.budget, "iter": a.iter, "timeout": a.timeout, "rows": rows},
                                          indent=1))


def summary(rows):
    out = []
    for bench in dict.fromkeys(r["benchmark"] for r in rows):
        for strat in ("rocgc", "score", "random"):
            rs = [r for r in rows if r["benchmark"] == bench and r["strategy"] == strat]
            t = [r["attack"]["seconds"] if r["attack"]["status"] == "broken" else float("inf") for r in rs]
            out.append({"benchmark": bench, "strategy": strat, "runs": len(rs),
                        "key_bits": sorted({r["key_bits"] for r in rs}),
                        "k": sorted({r["k"] for r in rs}),
                        "adjacent_pairs": sorted({r["adjacent_pairs_selected"] for r in rs}),
                        "broken": sum(r["attack"]["status"] == "broken" for r in rs),
                        "median_seconds": statistics.median(t), "dips": [r["attack"]["iterations"] for r in rs]})
    return out


res = {"budget": a.budget, "iter": a.iter, "timeout": a.timeout, "rows": rows, "summary": summary(rows)}
Path(a.out).write_text(json.dumps(res, indent=1, default=str))
for s in res["summary"]:
    print(json.dumps(s, default=str))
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

## FILE: scripts/make_judge_bundle.py

```python
"""Concatenate the code (and only the code + execution logs) into judge/code_bundle.md
for the LLM-B judge chat.  The paper, README and docs are deliberately excluded
(LockForge role isolation: the judge sees code only).

usage: python scripts/make_judge_bundle.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = sorted((ROOT / "evolute").glob("*.py")) + sorted((ROOT / "scripts").glob("*.py")) + \
    [ROOT / "scripts/run_all.sh", ROOT / "requirements.txt"] + sorted((ROOT / "tests").glob("*.py"))
LOGS = [ROOT / "results/logs/pytest.log"] + sorted((ROOT / "results/logs").glob("table2_*.log")) + \
    sorted((ROOT / "results/logs").glob("fig6_*.log")) + sorted((ROOT / "results/logs").glob("ablation_*.log")) + \
    [ROOT / "results/tables.md"]
OTHER = ["benchmarks/epfl/*.aig (EPFL suite, lsils/benchmarks)", "benchmarks/scaled/*.aig + .v (generated)",
         "benchmarks/iscas/c17.bench", "pdk/NangateOpenCellLibrary_typical.lib (+ SHA256SUMS)",
         "results/*.json (raw results)", "results/fig6_arbiter_s.png"]


def main():
    out = ["# Code bundle for the LLM-B judge (code + complete execution logs only)\n",
           "Files included: " + ", ".join(str(f.relative_to(ROOT)) for f in FILES) + "\n",
           "Data files in the repository but not inlined (binary/large): " + "; ".join(OTHER) + "\n"]
    for f in FILES:
        lang = {".py": "python", ".sh": "sh"}.get(f.suffix, "text")
        out.append(f"\n## FILE: {f.relative_to(ROOT)}\n\n```{lang}\n{f.read_text().rstrip()}\n```\n")
    for f in LOGS:
        if f.exists():
            body = f.read_text().rstrip()
            if f.suffix == ".md":
                out.append(f"\n## GENERATED TABLES: {f.relative_to(ROOT)}\n\n{body}\n")
            else:
                out.append(f"\n## EXECUTION LOG (complete): {f.relative_to(ROOT)}\n\n```text\n{body}\n```\n")
    p = ROOT / "judge/code_bundle.md"
    p.write_text("".join(out))
    print(f"wrote {p} ({p.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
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
        lines.append(f"\n### {rec['benchmark']}  (inputs {rec['inputs']}, outputs {rec['outputs']}, logic gates "
                     f"{rec.get('logic_gates', rec['gates'])}, base area {rec['base_area']} um^2 [{cfg['area']}], "
                     f"SAT timeout {cfg['timeout']} s)\n")
        lines.append(f"sub-circuits per iteration (iter0, iter1, iter2): {rec['subcircuits_per_iter']}\n")
        lines.append("| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | "
                     "recovered key verified | correct-key equiv |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for p in rec["points"]:
            a = p["attack"]
            lines.append(f"| {p['iteration']} | {p['k']} LUTs | {p['area_overhead_pct']} | {p.get('area_overhead_unit_pct')} | "
                         f"{p.get('area_overhead_keystore_pct')} | {p['key_bits']} | {p.get('effective_key_bits')} | "
                         f"{fmt_t(a)} | {a['iterations']} | {a['key_correct'] if a['status'] == 'broken' else '-'} | "
                         f"{p['correct_key_equivalent']} |")
        for e in rec["efpga"]:
            a = e.get("attack", {"status": "n/a", "seconds": 0, "iterations": "-", "key_correct": "-"})
            f = e["fabric"]
            lines.append(f"| {e['iteration']} | 1 eFPGA, same logic as {e['k']} LUTs: {f['luts']} LUT4, grid {f['grid']} "
                         f"(logic-bound {f.get('grid_logic_bound')}) | {e['area_overhead_pct']} "
                         f"(logic-bound {e.get('area_overhead_logic_bound_pct')}) | - | (storage included) | "
                         f"{e['key_bits']} (logic-bound {e.get('key_bits_logic_bound')}; attacked {e.get('attack_key_bits')}) | "
                         f"- | {fmt_t(a) if a['status'] != 'n/a' else 'n/a'} | {a['iterations']} | "
                         f"{a['key_correct'] if a.get('status') == 'broken' else '-'} | {e.get('correct_key_equivalent')} "
                         f"(programmed from bitstream ok: {e.get('programmed_from_bitstream_equivalent')}) |")
    return "\n".join(lines) + "\n"


def summary(recs):
    """One row per benchmark & iteration: LUTs needed to reach timeout, a% there, vs eFPGA.
    Every row carries the back-end a% *and* the deterministic unit-model a%, so rows that use
    different back-ends (Yosys for the scaled set, unit for full EPFL) can be compared."""
    rows = ["| benchmark | iter | area back-end | timeout (s) | LUTs at first TO | gates redacted | a% LUT | "
            "a% LUT (unit) | a% LUT +key storage | ‖k‖ LUT (redundant outputs) | "
            "a% eFPGA (IO-bound / logic-bound, storage incl.) | eFPGA bitstream |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for rec in recs:
        for it in sorted({p["iteration"] for p in rec["points"]}):
            pts = [p for p in rec["points"] if p["iteration"] == it]
            to = next((p for p in pts if p["attack"]["status"] == "timeout"), None)
            last = to or pts[-1]
            e = next((e for e in rec["efpga"] if e["iteration"] == it), None)
            rows.append(f"| {rec['benchmark']} | {it} | {rec['config']['area']} | {rec['config']['timeout']} | "
                        f"{last['k'] if to else '>' + str(last['k'])} | {last.get('gates_redacted', '-')} | "
                        f"{last['area_overhead_pct']} | {last.get('area_overhead_unit_pct')} | "
                        f"{last.get('area_overhead_keystore_pct')} | {last['key_bits']} "
                        f"({last.get('redundant_outputs', '-')}) | "
                        f"{(str(e['area_overhead_pct']) + ' / ' + str(e.get('area_overhead_logic_bound_pct'))) if e else '-'} | "
                        f"{e['key_bits'] if e else '-'} |")
    return "\n".join(rows) + "\n"


def growth_fit(rec):
    """Describe SAT time vs #LUTs on the broken points, *within the measured range only*:
    power law t = a k^p and exponential t = a e^{bk}, both fitted by least squares in log
    space with a free intercept.  Timed-out points are right-censored and left out, so the
    fits describe the solved region and are NOT extrapolated (the round-2 review showed the
    earlier 24 h extrapolation was not valid)."""
    import math
    out = []
    for it in sorted({p["iteration"] for p in rec["points"]}):
        pts = [(p["k"], p["attack"]["seconds"]) for p in rec["points"]
               if p["iteration"] == it and p["attack"]["status"] == "broken" and p["attack"]["seconds"] > 0]
        n_to = sum(1 for p in rec["points"] if p["iteration"] == it and p["attack"]["status"] == "timeout")
        if len(pts) < 3:
            continue
        ly = [math.log(t) for _, t in pts]

        def linfit(xs):
            n = len(xs); mx = sum(xs) / n; my = sum(ly) / n
            sxx = sum((x - mx) ** 2 for x in xs)
            if sxx == 0:
                return float("nan"), float("nan")
            sl = sum((x - mx) * (y - my) for x, y in zip(xs, ly)) / sxx
            ssr = sum((y - (my + sl * (x - mx))) ** 2 for x, y in zip(xs, ly))
            sst = sum((y - my) ** 2 for y in ly)
            return sl, (1 - ssr / sst) if sst else float("nan")

        p_, r2p = linfit([math.log(k) for k, _ in pts])
        b_, r2e = linfit([k for k, _ in pts])
        out.append(f"| {rec['benchmark']} | {it} | {len(pts)} | {min(k for k, _ in pts)}–{max(k for k, _ in pts)} | "
                   f"{n_to} | p = {p_:.2f} (R²={r2p:.2f}) | b = {b_:.3g}/LUT (R²={r2e:.2f}) |")
    return out


def ablation_md(d):
    """Selection ablation at an equal key budget (scripts/ablation_selection.py)."""
    lines = [f"Equal key budget of {d['budget']} bits per strategy, iter{d['iter']}, {d['timeout']} s timeout, "
             "run alone (serially). rocgc/score are deterministic and were attacked twice; "
             "random uses one run per seed.\n",
             "| benchmark | strategy | runs | k | ‖k‖ | adjacent pairs | broken / runs | t (s) per run | DIPs per run |",
             "|---|---|---|---|---|---|---|---|---|"]
    for bench in dict.fromkeys(r["benchmark"] for r in d["rows"]):
        for strat in ("rocgc", "score", "random"):
            rs = [r for r in d["rows"] if r["benchmark"] == bench and r["strategy"] == strat]
            if not rs:
                continue
            uniq = lambda xs: "/".join(str(x) for x in dict.fromkeys(xs))
            ts = "/".join(fmt_t(r["attack"]) for r in rs)
            lines.append(f"| {bench} | {strat} | {len(rs)} | {uniq(r['k'] for r in rs)} | "
                         f"{uniq(r['key_bits'] for r in rs)} | {uniq(r['adjacent_pairs_selected'] for r in rs)} | "
                         f"{sum(r['attack']['status'] == 'broken' for r in rs)}/{len(rs)} | {ts} | "
                         f"{'/'.join(str(r['attack']['iterations']) for r in rs)} |")
    return "\n".join(lines) + "\n"


RESULTS_HEADER = """# Results (generated by scripts/make_tables.py)

Produced by `scripts/run_all.sh` (complete logs in `results/logs/`, raw data in `results/*.json`).
Scaled designs: Yosys + ABC on Nangate45 area, 120 s SAT timeout. Full EPFL designs: Nangate45 unit-area model,
180 s SAT timeout (every row also shows the unit-model a%). Table II jobs ran 4 in parallel on 4 vCPUs; the
selection ablation ran alone afterwards. "TO" means the attack did not finish within the timeout; it does **not**
mean the design is secure (the paper used 24 h). Every recovered key was verified against the correct key, every
correct key was checked for equivalence, every split level was proven identical after re-assembly, and every
eFPGA netlist was programmed from its own bitstream and checked. Interpretation: `docs/REPORT.md`.

![Fig. 6 analogue](fig6_arbiter_s.png)

"""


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
    ap.add_argument("--ablation", help="results/ablation_selection.json")
    ap.add_argument("--results", help="also write the full RESULTS.md (header + tables + ablation)")
    a = ap.parse_args()
    recs = [r for j in a.json for r in json.loads(Path(j).read_text())]
    if a.md:
        fits = [r for rec in recs for r in growth_fit(rec)]
        if a.fig6:
            fits += growth_fit(json.loads(Path(a.fig6).read_text())[0])
        fit_md = ("| benchmark | iter | #broken points | k range | #TO points (censored, excluded) | "
                  "power law t∝k^p (log-log R²) | exponential t∝e^(bk) (log R²) |\n|---|---|---|---|---|---|---|\n"
                  + "\n".join(fits) + "\n\nDescriptive fits over the solved points only; not extrapolated "
                  "beyond the measured k range.\n")
        body = ("## Summary\n\n" + summary(recs) + "\n## SAT-time growth vs #LUTs (in-range fits)\n\n"
                + fit_md + "\n## Detailed results\n" + table(recs))
        if a.ablation:
            body += "\n## Selection ablation (RoCGC vs score-only vs random)\n\n" + \
                    ablation_md(json.loads(Path(a.ablation).read_text()))
        Path(a.md).write_text(body)
        if a.results:
            Path(a.results).write_text(RESULTS_HEADER + body)
    if a.fig6:
        fig6(json.loads(Path(a.fig6).read_text())[0], a.png)
```

## FILE: scripts/run_all.sh

```sh
#!/bin/sh
# Re-run every experiment of results/RESULTS.md: 4 parallel Table-II jobs (~1.5 h on 4 cores),
# then the selection ablation ALONE (serial, ~30 min) so its timings are not perturbed.
set -e
cd "$(dirname "$0")/.."
mkdir -p results/logs
S=benchmarks/scaled; E=benchmarks/epfl
python3 -u -m evolute table2 $S/sin_s.aig $S/square_s.aig $S/log2_s.aig --timeout 120 --area yosys \
  --out results/table2_scaled_a.json > results/logs/table2_scaled_a.log 2>&1 &
( python3 -u -m evolute table2 $S/multiplier_s.aig $S/arbiter_s.aig --timeout 120 --area yosys \
    --out results/table2_scaled_b.json > results/logs/table2_scaled_b.log 2>&1
  python3 -u -m evolute table2 $S/arbiter_s.aig --ks 5 10 15 20 25 30 35 40 50 60 75 90 --timeout 120 --area unit \
    --no-stop --out results/fig6_arbiter_s.json > results/logs/fig6_arbiter_s.log 2>&1 ) &
python3 -u -m evolute table2 $E/sin.aig $E/arbiter.aig $E/square.aig --ks 5 25 60 150 --timeout 180 --area unit \
  --out results/table2_epfl_a.json > results/logs/table2_epfl_a.log 2>&1 &
python3 -u -m evolute table2 $E/multiplier.aig $E/log2.aig --ks 5 25 60 150 --timeout 180 --area unit \
  --out results/table2_epfl_b.json > results/logs/table2_epfl_b.log 2>&1 &
wait
python3 -u scripts/ablation_selection.py $S/multiplier_s.aig $S/arbiter_s.aig $S/square_s.aig --budget 512 \
  --timeout 120 --repeats 2 --seeds 1 2 3 4 --out results/ablation_selection.json > results/logs/ablation_selection.log 2>&1
python3 scripts/make_tables.py results/table2_scaled_a.json results/table2_scaled_b.json results/table2_epfl_a.json \
  results/table2_epfl_b.json --md results/tables.md --fig6 results/fig6_arbiter_s.json --png results/fig6_arbiter_s.png \
  --ablation results/ablation_selection.json --results results/RESULTS.md
```

## FILE: requirements.txt

```text
python-sat>=1.8.dev0
networkx>=3.0
pytest>=7
matplotlib>=3.7
yowasp-yosys>=0.40 ; platform_machine != "s390x"   # default area back-end (Yosys+ABC); use --area unit to run without it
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
from evolute.efpga import build_fabric, region_ports, FabricParams, fabric_area, decode_lut_bits, program_from_bitstream
from evolute.equiv import region_equivalent
from evolute.lut import redact
from evolute.sat_attack import sat_attack, oracle_from_circuit, apply_key
from evolute.selection import select
from evolute.splitter import split


def test_sat_attack_breaks_small_redaction(c17, log2s):
    for c, k in ((c17, 2), (log2s, 5)):
        parts = split(c, 1)
        red = redact(c, parts[1], select(c, parts[1], k).sids)
        res = sat_attack(red.circuit, oracle_from_circuit(c), timeout=60, verify_with=c, correct_key=red.key)
        assert res.status == "broken" and res.key_correct is True   # formally verified key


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
    assert r.grid_logic <= r.grid and r.area_logic <= r.area
    # the generated bitstream has exactly the analytic length and carries the programmed LUTs
    assert len(r.bitstream) == r.bitstream_bits
    dec = decode_lut_bits(r.bitstream, r.luts, FabricParams())
    assert dec == [[r.attack_key[k] for k in l["lut_bits"]] for l in r.layout["luts"]]
    assert r.grid_logic ** 2 * FabricParams().N >= r.luts
    # program the fabric from the bitstream alone: same function
    prog = program_from_bitstream(r, FabricParams())
    assert prog == r.attack_key
    assert region_equivalent(apply_key(r.attack_circuit, prog), log2s, rin, rout)
    # a flipped LUT bit in the stream is decoded into the programmed netlist
    lut0 = 0                                     # first bit of CLB 0 = LUT 0 entry 0
    bad = list(r.bitstream); bad[lut0] ^= 1
    assert program_from_bitstream(r, FabricParams(), bad)[r.layout["luts"][0]["lut_bits"][0]] == bad[lut0]
    # a set bit in an unused upper CB bit is rejected
    cb0 = FabricParams().N * (2 ** FabricParams().K + 1)
    bad = list(r.bitstream); bad[cb0 + 3] = 1
    import pytest
    with pytest.raises(ValueError):
        program_from_bitstream(r, FabricParams(), bad)


def test_routing_share_of_clb_area():
    # NB: W and Fc were chosen so that routing is ~75 % of a CLB (paper Fig. 1(b));
    # this is a calibration check of the model, not an independent result.
    _, _, share, _, _ = fabric_area(FabricParams())
    assert 0.7 <= share <= 0.8
```

## FILE: tests/test_backends.py

```python
"""Plug-in back-ends driven by fake external commands (no proprietary tools needed):
the tests pin the command-line contract documented in evolute/backends.py."""
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from evolute import area as A
from evolute import backends
from evolute.efpga import FabricParams
from evolute.splitter import split
from evolute.selection import select
from evolute.lut import redact


def _script(tmp_path, name, body):
    p = tmp_path / name
    p.write_text(body)
    return f"{sys.executable} {p}"


def test_command_area_contract(tmp_path, monkeypatch, c17):
    # fake synthesis: area = number of lines of the Verilog it receives
    cmd = _script(tmp_path, "area.py",
                  "import sys\nn=len(open(sys.argv[1]).read().splitlines())\nprint('log line')\nprint(f'AREA={n}.5')\n")
    monkeypatch.setenv("EVOLUTE_AREA_CMD", cmd)
    a = backends.get_area("command")(c17)
    assert a > 10 and a % 1 == 0.5


@pytest.mark.parametrize("last,expect", [("broken", "broken"), ("timeout", "timeout"),
                                         ("not broken", "timeout"), ("", "timeout")])
def test_command_attack_contract(tmp_path, monkeypatch, c17, last, expect):
    cmd = _script(tmp_path, "atk.py",
                  "import sys\nassert open(sys.argv[1]).read() and open(sys.argv[2]).read()\n"
                  f"float(sys.argv[3])\nprint('progress')\nprint({last!r})\n")
    monkeypatch.setenv("EVOLUTE_ATTACK_CMD", cmd)
    parts = split(c17, 1)
    red = redact(c17, parts[1], select(c17, parts[1], 1).sids)
    r = backends.ATTACKS["command"](red.circuit, c17, 5)
    assert r.status == expect and r.iterations == -1


def test_openfpga_contract_and_logic_bound_fallback(tmp_path, monkeypatch, c17):
    """The external eFPGA compiler reports one fabric; area_logic / bitstream_logic must
    fall back to it (regression: they used to be 0, giving a -100 % overhead)."""
    cmd = _script(tmp_path, "ofpga.py",
                  "import sys, json\nsrc=open(sys.argv[1]).read()\nassert 'INPUT' in src and 'OUTPUT' in src\n"
                  "print(json.dumps({'luts': 3, 'clbs': 1, 'grid': 2, 'ios': 7, 'area': 123.0,"
                  " 'routing_share': 0.7, 'bitstream_bits': 999}))\n")
    monkeypatch.setenv("EVOLUTE_OPENFPGA_CMD", cmd)
    region = set(c17.gates)
    r = backends.EFPGA["openfpga"](c17, region, FabricParams())
    assert (r.area, r.area_logic, r.bitstream_bits, r.bitstream_logic, r.grid_logic) == (123.0, 123.0, 999, 999, 2)


def test_unit_area_ignores_dangling_gates(c17):
    c = c17.copy()
    base = A.unit_area(c)
    c.add_gate("dangling_inv", "NOT", [c.inputs[0]])
    assert A.unit_area(c) == base


def test_liberty_sha_is_checked(tmp_path):
    lib = tmp_path / "x.lib"
    lib.write_text("library(x){}\n")
    (tmp_path / "SHA256SUMS").write_text("0" * 64 + "  x.lib\n")
    with pytest.raises(RuntimeError):
        A.ensure_liberty(lib)
    (tmp_path / "SHA256SUMS").write_text(A._sha256(lib) + "  x.lib\n")
    assert A.ensure_liberty(lib) == lib
    assert A.ensure_liberty(A.DEFAULT_LIB) == A.DEFAULT_LIB      # shipped file matches pdk/SHA256SUMS
```

## FILE: tests/test_lut_redaction.py

```python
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
    # every attack row carries DIP count and key verification
    assert all(p["attack"]["iterations"] >= 0 for p in rec["points"])
    assert all(p["attack"]["key_correct"] is True for p in rec["points"] if p["attack"]["status"] == "broken")
    # key-storage accounting adds exactly one latch per key bit
    for p in rec["points"]:
        assert p["area_overhead_keystore_pct"] > p["area_overhead_pct"]
    for e in rec["efpga"]:
        assert e["area_overhead_logic_bound_pct"] <= e["area_overhead_pct"]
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
```

## EXECUTION LOG (complete): results/logs/pytest.log

```text
................................                                         [100%]
32 passed in 70.88s (0:01:10)
```

## EXECUTION LOG (complete): results/logs/table2_epfl_a.log

```text
[sin] logic gates=5416 (+3569 NOT/BUF) area=7648.0 [unit] sub-circuits/iter=[5428, 2978, 1574] timeout=180.0s
[sin] iter1 k=  5 |k|=    80 (eff>=52) a%=    1.5 a%unit=    1.5 a%+keystore=   4.28 gates=19 redundant_outs=4 t= 180.816s timeout DIPs=19 key_ok=None correct_key_eq=True
[sin] iter1 eFPGA(k=5) grid=2x2 a%=146.49 bits=1856 | logic-bound grid=2x2 a%=146.49 bits=1856 | attacked key=310 t=180.019s timeout DIPs=71 correct_key_eq=True from_bitstream_ok=True key_ok=None
[sin] iter2 k=  5 |k|=   544 (eff>=296) a%=  12.43 a%unit=  12.43 a%+keystore=  31.35 gates=31 redundant_outs=3 t= 180.073s timeout DIPs=61 key_ok=None correct_key_eq=True
[sin] iter2 eFPGA(k=5) grid=2x2 a%=146.33 bits=1856 | logic-bound grid=2x2 a%=146.33 bits=1856 | attacked key=617 t=180.022s timeout DIPs=22 correct_key_eq=True from_bitstream_ok=True key_ok=None
[arbiter] logic gates=11839 (+11522 NOT/BUF) area=18657.8 [unit] sub-circuits/iter=[12095, 6060, 3077] timeout=180.0s
[arbiter] iter1 k=  5 |k|=    80 (eff>=80) a%=   0.63 a%unit=   0.63 a%+keystore=   1.77 gates=15 redundant_outs=0 t=   3.597s broken DIPs=58 key_ok=True correct_key_eq=True
[arbiter] iter1 k= 25 |k|=   400 (eff>=400) a%=   3.14 a%unit=   3.14 a%+keystore=   8.84 gates=75 redundant_outs=0 t=  40.721s broken DIPs=348 key_ok=True correct_key_eq=True
[arbiter] iter1 k= 60 |k|=   872 (eff>=872) a%=   6.67 a%unit=   6.67 a%+keystore=   19.1 gates=213 redundant_outs=21 t= 180.008s timeout DIPs=771 key_ok=None correct_key_eq=True
[arbiter] iter1 eFPGA(k=60) grid=9x9 a%=1153.44 bits=34560 | logic-bound grid=4x4 a%=231.54 bits=7040 | attacked key=3687 t=180.017s timeout DIPs=25 correct_key_eq=True from_bitstream_ok=True key_ok=None
[arbiter] iter2 k=  5 |k|=   320 (eff>=288) a%=   2.93 a%unit=   2.93 a%+keystore=   7.49 gates=33 redundant_outs=0 t=  19.142s broken DIPs=255 key_ok=True correct_key_eq=True
[arbiter] iter2 k= 25 |k|=  1728 (eff>=1472) a%=  15.91 a%unit=  15.91 a%+keystore=  40.55 gates=173 redundant_outs=0 t= 180.206s timeout DIPs=1083 key_ok=None correct_key_eq=True
[arbiter] iter2 eFPGA(k=25) grid=6x6 a%=516.3 bits=15552 | logic-bound grid=4x4 a%=231.71 bits=7040 | attacked key=2296 t=180.051s timeout DIPs=40 correct_key_eq=True from_bitstream_ok=True key_ok=None
[square] logic gates=18485 (+17208 NOT/BUF) area=28753.5 [unit] sub-circuits/iter=[18488, 10153, 5437] timeout=180.0s
[square] iter1 k=  5 |k|=   104 (eff>=104) a%=   0.54 a%unit=   0.54 a%+keystore=    1.5 gates=18 redundant_outs=3 t= 180.037s timeout DIPs=26 key_ok=None correct_key_eq=True
[square] iter1 eFPGA(k=5) grid=2x2 a%=38.97 bits=1856 | logic-bound grid=2x2 a%=38.97 bits=1856 | attacked key=403 t=180.008s timeout DIPs=44 correct_key_eq=True from_bitstream_ok=True key_ok=None
[square] iter2 k=  5 |k|=   368 (eff>=368) a%=   2.17 a%unit=   2.17 a%+keystore=   5.58 gates=31 redundant_outs=3 t= 180.001s timeout DIPs=76 key_ok=None correct_key_eq=True
[square] iter2 eFPGA(k=5) grid=2x2 a%=38.93 bits=1856 | logic-bound grid=2x2 a%=38.93 bits=1856 | attacked key=589 t=180.008s timeout DIPs=28 correct_key_eq=True from_bitstream_ok=True key_ok=None
```

## EXECUTION LOG (complete): results/logs/table2_epfl_b.log

```text
[multiplier] logic gates=27062 (+23570 NOT/BUF) area=41265.1 [unit] sub-circuits/iter=[27187, 14793, 7550] timeout=180.0s
[multiplier] iter1 k=  5 |k|=    80 (eff>=44) a%=   0.28 a%unit=   0.28 a%+keystore=   0.79 gates=21 redundant_outs=5 t= 150.759s broken DIPs=13 key_ok=True correct_key_eq=True
[multiplier] iter1 k= 25 |k|=   304 (eff>=156) a%=   1.02 a%unit=   1.02 a%+keystore=   2.98 gates=91 redundant_outs=13 t= 180.008s timeout DIPs=23 key_ok=None correct_key_eq=True
[multiplier] iter1 eFPGA(k=25) grid=4x4 a%=104.94 bits=7040 | logic-bound grid=3x3 a%=59.63 bits=4032 | attacked key=1178 t=180.024s timeout DIPs=19 correct_key_eq=True from_bitstream_ok=True key_ok=None
[multiplier] iter2 k=  5 |k|=   320 (eff>=200) a%=   1.34 a%unit=   1.34 a%+keystore=    3.4 gates=25 redundant_outs=0 t= 180.041s timeout DIPs=57 key_ok=None correct_key_eq=True
[multiplier] iter2 eFPGA(k=5) grid=2x2 a%=27.13 bits=1856 | logic-bound grid=2x2 a%=27.13 bits=1856 | attacked key=310 t=180.141s timeout DIPs=39 correct_key_eq=True from_bitstream_ok=True key_ok=None
[log2] logic gates=32060 (+22466 NOT/BUF) area=46046.7 [unit] sub-circuits/iter=[32092, 17622, 9091] timeout=180.0s
[log2] iter1 k=  5 |k|=   120 (eff>=90) a%=   0.39 a%unit=   0.39 a%+keystore=   1.08 gates=20 redundant_outs=5 t= 180.084s timeout DIPs=16 key_ok=None correct_key_eq=True
[log2] iter1 eFPGA(k=5) grid=2x2 a%=24.33 bits=1856 | logic-bound grid=2x2 a%=24.33 bits=1856 | attacked key=577 t=180.009s timeout DIPs=19 correct_key_eq=True from_bitstream_ok=True key_ok=None
[log2] iter2 k=  5 |k|=   768 (eff>=424) a%=   2.94 a%unit=   2.94 a%+keystore=   7.38 gates=40 redundant_outs=5 t=  180.02s timeout DIPs=66 key_ok=None correct_key_eq=True
[log2] iter2 eFPGA(k=5) grid=2x2 a%=24.29 bits=1856 | logic-bound grid=2x2 a%=24.29 bits=1856 | attacked key=856 t=180.006s timeout DIPs=14 correct_key_eq=True from_bitstream_ok=True key_ok=None
```

## EXECUTION LOG (complete): results/logs/table2_scaled_a.log

```text
[sin_s] logic gates=2858 (+2780 NOT/BUF) area=2356.5 [yosys] sub-circuits/iter=[2868, 1567, 823] timeout=120.0s
[sin_s] iter1 k=  5 |k|=    72 (eff>=42) a%=   0.53 a%unit=   2.28 a%+keystore=   8.66 gates=17 redundant_outs=2 t=   5.498s broken DIPs=26 key_ok=True correct_key_eq=True
[sin_s] iter1 k= 25 |k|=   472 (eff>=377) a%=  22.37 a%unit=  15.37 a%+keystore=  75.65 gates=92 redundant_outs=18 t= 120.055s timeout DIPs=107 key_ok=None correct_key_eq=True
[sin_s] iter1 eFPGA(k=25) grid=4x4 a%=1838.28 bits=7040 | logic-bound grid=3x3 a%=1044.87 bits=4032 | attacked key=1885 t=120.01s timeout DIPs=13 correct_key_eq=True from_bitstream_ok=True key_ok=None
[sin_s] iter2 k=  5 |k|=   224 (eff>=96) a%=   3.85 a%unit=   8.17 a%+keystore=  29.13 gates=34 redundant_outs=1 t=   6.629s broken DIPs=48 key_ok=True correct_key_eq=True
[sin_s] iter2 k= 25 |k|=  2256 (eff>=1102) a%=  71.66 a%unit=  86.07 a%+keystore= 326.31 gates=173 redundant_outs=23 t= 120.064s timeout DIPs=33 key_ok=None correct_key_eq=True
[sin_s] iter2 eFPGA(k=25) grid=6x6 a%=4089.93 bits=15552 | logic-bound grid=4x4 a%=1836.67 bits=7040 | attacked key=3337 t=120.003s timeout DIPs=12 correct_key_eq=True from_bitstream_ok=True key_ok=None
[square_s] logic gates=1551 (+1547 NOT/BUF) area=1242.0 [yosys] sub-circuits/iter=[1561, 875, 464] timeout=120.0s
[square_s] iter1 k=  5 |k|=   128 (eff>=82) a%=  10.02 a%unit=   7.84 a%+keystore=  37.44 gates=20 redundant_outs=6 t=  72.826s broken DIPs=30 key_ok=True correct_key_eq=True
[square_s] iter1 k= 25 |k|=   632 (eff>=414) a%=  45.64 a%unit=  38.69 a%+keystore=  181.0 gates=100 redundant_outs=30 t=  90.106s broken DIPs=56 key_ok=True correct_key_eq=True
[square_s] iter1 k= 30 |k|=   744 (eff>=470) a%=  53.99 a%unit=  45.47 a%+keystore= 213.34 gates=120 redundant_outs=35 t= 121.172s timeout DIPs=60 key_ok=None correct_key_eq=True
[square_s] iter1 eFPGA(k=30) grid=6x6 a%=7761.66 bits=15552 | logic-bound grid=4x4 a%=3486.31 bits=7040 | attacked key=2911 t=120.09s timeout DIPs=12 correct_key_eq=True from_bitstream_ok=True key_ok=None
[square_s] iter2 k=  5 |k|=   896 (eff>=626) a%=  89.25 a%unit=  64.53 a%+keystore= 281.15 gates=40 redundant_outs=9 t=  62.649s broken DIPs=110 key_ok=True correct_key_eq=True
[square_s] iter2 k= 25 |k|=  3456 (eff>=1594) a%= 199.74 a%unit= 247.11 a%+keystore= 939.94 gates=200 redundant_outs=17 t= 120.099s timeout DIPs=31 key_ok=None correct_key_eq=True
[square_s] iter2 eFPGA(k=25) grid=8x8 a%=13720.33 bits=27392 | logic-bound grid=5x5 a%=5410.54 bits=10880 | attacked key=4060 t=120.057s timeout DIPs=13 correct_key_eq=True from_bitstream_ok=True key_ok=None
[log2_s] logic gates=316 (+266 NOT/BUF) area=198.4 [yosys] sub-circuits/iter=[335, 205, 108] timeout=120.0s
[log2_s] iter1 k=  5 |k|=   104 (eff>=84) a%=  59.38 a%unit=  32.67 a%+keystore= 198.79 gates=22 redundant_outs=6 t=   0.104s broken DIPs=36 key_ok=True correct_key_eq=True
[log2_s] iter1 k= 25 |k|=   320 (eff>=261) a%= 209.52 a%unit=  94.56 a%+keystore= 638.47 gates=98 redundant_outs=12 t=   0.556s broken DIPs=92 key_ok=True correct_key_eq=True
[log2_s] iter1 k= 30 |k|=   360 (eff>=287) a%= 216.49 a%unit= 105.38 a%+keystore= 699.06 gates=117 redundant_outs=12 t=    0.76s broken DIPs=98 key_ok=True correct_key_eq=True
[log2_s] iter1 k= 35 |k|=   400 (eff>=317) a%=  244.1 a%unit= 116.42 a%+keystore= 780.29 gates=132 redundant_outs=12 t=    1.31s broken DIPs=132 key_ok=True correct_key_eq=True
[log2_s] iter1 k= 60 |k|=   712 (eff>=577) a%= 581.77 a%unit= 208.89 a%+keystore=1536.19 gates=227 redundant_outs=22 t= 120.023s timeout DIPs=44 key_ok=None correct_key_eq=True
[log2_s] iter1 eFPGA(k=60) grid=6x6 a%=48559.12 bits=15552 | logic-bound grid=4x4 a%=21800.94 bits=7040 | attacked key=2620 t=120.171s timeout DIPs=21 correct_key_eq=True from_bitstream_ok=True key_ok=None
[log2_s] iter2 k=  5 |k|=   288 (eff>=223) a%= 222.52 a%unit= 103.51 a%+keystore= 608.58 gates=33 redundant_outs=1 t=   0.565s broken DIPs=155 key_ok=True correct_key_eq=True
[log2_s] iter2 k= 25 |k|=   664 (eff>=456) a%= 409.92 a%unit= 224.41 a%+keystore= 1300.0 gates=135 redundant_outs=3 t=   7.293s broken DIPs=261 key_ok=True correct_key_eq=True
[log2_s] iter2 k= 30 |k|=   768 (eff>=528) a%= 461.53 a%unit= 257.93 a%+keystore=1491.02 gates=160 redundant_outs=3 t=   6.885s broken DIPs=252 key_ok=True correct_key_eq=True
[log2_s] iter2 k= 35 |k|=   896 (eff>=592) a%= 526.68 a%unit= 300.62 a%+keystore=1727.75 gates=188 redundant_outs=6 t=   14.45s broken DIPs=271 key_ok=True correct_key_eq=True
[log2_s] iter2 k= 60 |k|=  1784 (eff>=1143) a%=1073.59 a%unit= 609.74 a%+keystore=3465.01 gates=332 redundant_outs=16 t=  120.01s timeout DIPs=289 key_ok=None correct_key_eq=True
[log2_s] iter2 eFPGA(k=60) grid=5x5 a%=33859.38 bits=10880 | logic-bound grid=4x4 a%=21799.33 bits=7040 | attacked key=2756 t=120.051s timeout DIPs=23 correct_key_eq=True from_bitstream_ok=True key_ok=None
```

## EXECUTION LOG (complete): results/logs/table2_scaled_b.log

```text
[multiplier_s] logic gates=722 (+718 NOT/BUF) area=608.9 [yosys] sub-circuits/iter=[722, 394, 207] timeout=120.0s
[multiplier_s] iter1 k=  5 |k|=   136 (eff>=86) a%=  16.51 a%unit=  18.04 a%+keystore=  75.93 gates=20 redundant_outs=7 t=   0.307s broken DIPs=33 key_ok=True correct_key_eq=True
[multiplier_s] iter1 k= 25 |k|=   584 (eff>=410) a%=  89.21 a%unit=  76.49 a%+keystore= 344.34 gates=100 redundant_outs=23 t=  15.587s broken DIPs=60 key_ok=True correct_key_eq=True
[multiplier_s] iter1 k= 30 |k|=   680 (eff>=482) a%=  103.8 a%unit=  88.82 a%+keystore= 400.87 gates=120 redundant_outs=25 t= 120.292s timeout DIPs=36 key_ok=None correct_key_eq=True
[multiplier_s] iter1 eFPGA(k=30) grid=6x6 a%=15831.85 bits=15552 | logic-bound grid=4x4 a%=7111.18 bits=7040 | attacked key=2719 t=120.014s timeout DIPs=16 correct_key_eq=True from_bitstream_ok=True key_ok=None
[multiplier_s] iter2 k=  5 |k|=   736 (eff>=276) a%=  54.48 a%unit=  113.7 a%+keystore= 376.02 gates=40 redundant_outs=3 t=   3.368s broken DIPs=100 key_ok=True correct_key_eq=True
[multiplier_s] iter2 k= 25 |k|=  2672 (eff>=1065) a%= 242.16 a%unit= 408.29 a%+keystore=1409.48 gates=197 redundant_outs=7 t= 120.004s timeout DIPs=38 key_ok=None correct_key_eq=True
[multiplier_s] iter2 eFPGA(k=25) grid=7x7 a%=21476.89 bits=21056 | logic-bound grid=4x4 a%=7106.25 bits=7040 | attacked key=3487 t=120.017s timeout DIPs=15 correct_key_eq=True from_bitstream_ok=True key_ok=None
[arbiter_s] logic gates=893 (+568 NOT/BUF) area=502.5 [yosys] sub-circuits/iter=[926, 493, 262] timeout=120.0s
[arbiter_s] iter1 k=  5 |k|=    96 (eff>=74) a%=   42.4 a%unit=  11.55 a%+keystore=  93.22 gates=16 redundant_outs=2 t=   0.708s broken DIPs=68 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 25 |k|=   544 (eff>=277) a%= 189.99 a%unit=  65.79 a%+keystore= 477.98 gates=89 redundant_outs=18 t=   5.218s broken DIPs=273 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 30 |k|=   624 (eff>=307) a%= 208.36 a%unit=  75.18 a%+keystore=  538.7 gates=106 redundant_outs=20 t=   8.283s broken DIPs=320 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 35 |k|=   704 (eff>=337) a%=  233.4 a%unit=  84.62 a%+keystore= 606.09 gates=122 redundant_outs=21 t=  14.103s broken DIPs=387 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 60 |k|=  1088 (eff>=456) a%= 351.46 a%unit= 129.38 a%+keystore= 927.42 gates=209 redundant_outs=28 t=  54.861s broken DIPs=565 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 90 |k|=  1432 (eff>=570) a%= 462.15 a%unit= 167.62 a%+keystore=1220.22 gates=315 redundant_outs=37 t= 120.004s timeout DIPs=629 key_ok=None correct_key_eq=True
[arbiter_s] iter1 eFPGA(k=90) grid=12x12 a%=75867.18 bits=61056 | logic-bound grid=5x5 a%=13357.07 bits=10880 | attacked key=6053 t=120.64s timeout DIPs=39 correct_key_eq=True from_bitstream_ok=True key_ok=None
[arbiter_s] iter2 k=  5 |k|=   432 (eff>=252) a%= 150.56 a%unit=  60.06 a%+keystore= 379.25 gates=26 redundant_outs=2 t=   5.904s broken DIPs=385 key_ok=True correct_key_eq=True
[arbiter_s] iter2 k= 25 |k|=  2480 (eff>=746) a%= 736.58 a%unit= 349.78 a%+keystore=2049.44 gates=157 redundant_outs=11 t=  120.14s timeout DIPs=530 key_ok=None correct_key_eq=True
[arbiter_s] iter2 eFPGA(k=25) grid=7x7 a%=26027.32 bits=21056 | logic-bound grid=4x4 a%=8613.66 bits=7040 | attacked key=3123 t=120.038s timeout DIPs=31 correct_key_eq=True from_bitstream_ok=True key_ok=None
```

## EXECUTION LOG (complete): results/logs/fig6_arbiter_s.log

```text
[arbiter_s] logic gates=893 (+568 NOT/BUF) area=1234.8 [unit] sub-circuits/iter=[926, 493, 262] timeout=120.0s
[arbiter_s] iter1 k=  5 |k|=    96 (eff>=74) a%=  11.55 a%unit=  11.55 a%+keystore=  32.23 gates=16 redundant_outs=2 t=   0.471s broken DIPs=68 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 10 |k|=   208 (eff>=117) a%=  25.25 a%unit=  25.25 a%+keystore=  70.06 gates=31 redundant_outs=6 t=   0.916s broken DIPs=126 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 15 |k|=   328 (eff>=186) a%=  39.79 a%unit=  39.79 a%+keystore= 110.45 gates=51 redundant_outs=11 t=   1.456s broken DIPs=180 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 20 |k|=   440 (eff>=245) a%=  53.32 a%unit=  53.32 a%+keystore=  148.1 gates=70 redundant_outs=15 t=   3.168s broken DIPs=232 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 25 |k|=   544 (eff>=277) a%=  65.79 a%unit=  65.79 a%+keystore= 182.98 gates=89 redundant_outs=18 t=     4.8s broken DIPs=273 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 30 |k|=   624 (eff>=307) a%=  75.18 a%unit=  75.18 a%+keystore= 209.61 gates=106 redundant_outs=20 t=    6.95s broken DIPs=320 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 35 |k|=   704 (eff>=337) a%=  84.62 a%unit=  84.62 a%+keystore= 236.28 gates=122 redundant_outs=21 t=  13.206s broken DIPs=387 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 40 |k|=   784 (eff>=357) a%=  93.93 a%unit=  93.93 a%+keystore= 262.82 gates=141 redundant_outs=23 t=  16.128s broken DIPs=406 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 50 |k|=   944 (eff>=424) a%= 112.62 a%unit= 112.62 a%+keystore= 315.98 gates=177 redundant_outs=27 t=  41.557s broken DIPs=548 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 60 |k|=  1088 (eff>=456) a%= 129.38 a%unit= 129.38 a%+keystore= 363.77 gates=209 redundant_outs=28 t=  55.042s broken DIPs=565 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 75 |k|=  1232 (eff>=504) a%= 144.77 a%unit= 144.77 a%+keystore= 410.17 gates=263 redundant_outs=28 t=  71.622s broken DIPs=622 key_ok=True correct_key_eq=True
[arbiter_s] iter1 k= 90 |k|=  1432 (eff>=570) a%= 167.62 a%unit= 167.62 a%+keystore= 476.11 gates=315 redundant_outs=37 t= 120.186s timeout DIPs=642 key_ok=None correct_key_eq=True
[arbiter_s] iter1 eFPGA(k=90) grid=12x12 a%=30867.43 bits=61056 | logic-bound grid=5x5 a%=5429.77 bits=10880 | attacked key=6053 t=120.1s timeout DIPs=37 correct_key_eq=True from_bitstream_ok=True key_ok=None
[arbiter_s] iter2 k=  5 |k|=   432 (eff>=252) a%=  60.06 a%unit=  60.06 a%+keystore= 153.12 gates=26 redundant_outs=2 t=   5.953s broken DIPs=385 key_ok=True correct_key_eq=True
[arbiter_s] iter2 k= 10 |k|=  1008 (eff>=438) a%= 141.79 a%unit= 141.79 a%+keystore= 358.94 gates=62 redundant_outs=5 t= 105.803s broken DIPs=1003 key_ok=True correct_key_eq=True
[arbiter_s] iter2 k= 15 |k|=  1584 (eff>=602) a%= 223.52 a%unit= 223.52 a%+keystore= 564.76 gates=98 redundant_outs=8 t= 120.026s timeout DIPs=811 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 20 |k|=  2096 (eff>=666) a%= 296.08 a%unit= 296.08 a%+keystore= 747.61 gates=130 redundant_outs=10 t= 120.087s timeout DIPs=589 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 25 |k|=  2480 (eff>=746) a%= 349.78 a%unit= 349.78 a%+keystore= 884.04 gates=157 redundant_outs=11 t= 120.069s timeout DIPs=539 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 30 |k|=  2752 (eff>=784) a%= 387.03 a%unit= 387.03 a%+keystore= 979.88 gates=187 redundant_outs=11 t= 120.032s timeout DIPs=434 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 35 |k|=  3008 (eff>=812) a%= 422.36 a%unit= 422.36 a%+keystore=1070.36 gates=215 redundant_outs=11 t= 120.028s timeout DIPs=389 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 40 |k|=  3232 (eff>=837) a%= 452.99 a%unit= 452.99 a%+keystore=1149.25 gates=242 redundant_outs=11 t=   120.1s timeout DIPs=412 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 50 |k|=  3536 (eff>=871) a%= 493.32 a%unit= 493.32 a%+keystore=1255.06 gates=293 redundant_outs=11 t= 120.002s timeout DIPs=314 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 60 |k|=  3696 (eff>=921) a%= 512.73 a%unit= 512.73 a%+keystore=1308.94 gates=340 redundant_outs=12 t= 120.115s timeout DIPs=357 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 75 |k|=  5320 (eff>=1545) a%= 742.59 a%unit= 742.59 a%+keystore=1888.65 gates=437 redundant_outs=19 t= 120.174s timeout DIPs=228 key_ok=None correct_key_eq=True
[arbiter_s] iter2 k= 90 |k|=  6264 (eff>=1758) a%= 873.18 a%unit= 873.18 a%+keystore= 2222.6 gates=539 redundant_outs=21 t= 121.113s timeout DIPs=208 key_ok=None correct_key_eq=True
[arbiter_s] iter2 eFPGA(k=90) grid=14x14 a%=41935.07 bits=82880 | logic-bound grid=6x6 a%=7776.0 bits=15552 | attacked key=8067 t=120.024s timeout DIPs=18 correct_key_eq=True from_bitstream_ok=True key_ok=None
```

## EXECUTION LOG (complete): results/logs/ablation_selection.log

```text
{"benchmark": "multiplier_s", "strategy": "rocgc", "seed": 0, "repeat": 0, "k": 21, "key_bits": 520, "gates_redacted": 84, "adjacent_pairs_selected": 0, "attack": {"status": "broken", "seconds": 5.211, "iterations": 57, "key_correct": true, "notes": []}}
{"benchmark": "multiplier_s", "strategy": "rocgc", "seed": 0, "repeat": 1, "k": 21, "key_bits": 520, "gates_redacted": 84, "adjacent_pairs_selected": 0, "attack": {"status": "broken", "seconds": 4.562, "iterations": 57, "key_correct": true, "notes": []}}
{"benchmark": "multiplier_s", "strategy": "score", "seed": 0, "repeat": 0, "k": 20, "key_bits": 512, "gates_redacted": 80, "adjacent_pairs_selected": 11, "attack": {"status": "broken", "seconds": 3.752, "iterations": 64, "key_correct": true, "notes": []}}
{"benchmark": "multiplier_s", "strategy": "score", "seed": 0, "repeat": 1, "k": 20, "key_bits": 512, "gates_redacted": 80, "adjacent_pairs_selected": 11, "attack": {"status": "broken", "seconds": 3.598, "iterations": 64, "key_correct": true, "notes": []}}
{"benchmark": "multiplier_s", "strategy": "random", "seed": 1, "repeat": 0, "k": 30, "key_bits": 520, "gates_redacted": 119, "adjacent_pairs_selected": 6, "attack": {"status": "timeout", "seconds": 121.52, "iterations": 29, "key_correct": null, "notes": []}}
{"benchmark": "multiplier_s", "strategy": "random", "seed": 2, "repeat": 0, "k": 30, "key_bits": 520, "gates_redacted": 120, "adjacent_pairs_selected": 5, "attack": {"status": "broken", "seconds": 24.872, "iterations": 49, "key_correct": true, "notes": []}}
{"benchmark": "multiplier_s", "strategy": "random", "seed": 3, "repeat": 0, "k": 27, "key_bits": 512, "gates_redacted": 108, "adjacent_pairs_selected": 3, "attack": {"status": "broken", "seconds": 3.854, "iterations": 52, "key_correct": true, "notes": []}}
{"benchmark": "multiplier_s", "strategy": "random", "seed": 4, "repeat": 0, "k": 29, "key_bits": 512, "gates_redacted": 116, "adjacent_pairs_selected": 9, "attack": {"status": "broken", "seconds": 5.282, "iterations": 75, "key_correct": true, "notes": []}}
{"benchmark": "arbiter_s", "strategy": "rocgc", "seed": 0, "repeat": 0, "k": 23, "key_bits": 512, "gates_redacted": 81, "adjacent_pairs_selected": 0, "attack": {"status": "broken", "seconds": 4.915, "iterations": 251, "key_correct": true, "notes": []}}
{"benchmark": "arbiter_s", "strategy": "rocgc", "seed": 0, "repeat": 1, "k": 23, "key_bits": 512, "gates_redacted": 81, "adjacent_pairs_selected": 0, "attack": {"status": "broken", "seconds": 4.679, "iterations": 251, "key_correct": true, "notes": []}}
{"benchmark": "arbiter_s", "strategy": "score", "seed": 0, "repeat": 0, "k": 24, "key_bits": 520, "gates_redacted": 79, "adjacent_pairs_selected": 19, "attack": {"status": "broken", "seconds": 28.195, "iterations": 463, "key_correct": true, "notes": []}}
{"benchmark": "arbiter_s", "strategy": "score", "seed": 0, "repeat": 1, "k": 24, "key_bits": 520, "gates_redacted": 79, "adjacent_pairs_selected": 19, "attack": {"status": "broken", "seconds": 26.332, "iterations": 463, "key_correct": true, "notes": []}}
{"benchmark": "arbiter_s", "strategy": "random", "seed": 1, "repeat": 0, "k": 38, "key_bits": 512, "gates_redacted": 115, "adjacent_pairs_selected": 8, "attack": {"status": "broken", "seconds": 5.164, "iterations": 256, "key_correct": true, "notes": []}}
{"benchmark": "arbiter_s", "strategy": "random", "seed": 2, "repeat": 0, "k": 39, "key_bits": 520, "gates_redacted": 124, "adjacent_pairs_selected": 8, "attack": {"status": "broken", "seconds": 5.561, "iterations": 370, "key_correct": true, "notes": []}}
{"benchmark": "arbiter_s", "strategy": "random", "seed": 3, "repeat": 0, "k": 40, "key_bits": 512, "gates_redacted": 125, "adjacent_pairs_selected": 8, "attack": {"status": "broken", "seconds": 3.75, "iterations": 255, "key_correct": true, "notes": []}}
{"benchmark": "arbiter_s", "strategy": "random", "seed": 4, "repeat": 0, "k": 35, "key_bits": 512, "gates_redacted": 119, "adjacent_pairs_selected": 6, "attack": {"status": "broken", "seconds": 5.089, "iterations": 268, "key_correct": true, "notes": []}}
{"benchmark": "square_s", "strategy": "rocgc", "seed": 0, "repeat": 0, "k": 20, "key_bits": 512, "gates_redacted": 80, "adjacent_pairs_selected": 0, "attack": {"status": "broken", "seconds": 118.672, "iterations": 62, "key_correct": true, "notes": []}}
{"benchmark": "square_s", "strategy": "rocgc", "seed": 0, "repeat": 1, "k": 20, "key_bits": 512, "gates_redacted": 80, "adjacent_pairs_selected": 0, "attack": {"status": "broken", "seconds": 113.181, "iterations": 62, "key_correct": true, "notes": []}}
{"benchmark": "square_s", "strategy": "score", "seed": 0, "repeat": 0, "k": 20, "key_bits": 520, "gates_redacted": 80, "adjacent_pairs_selected": 6, "attack": {"status": "timeout", "seconds": 120.556, "iterations": 67, "key_correct": null, "notes": []}}
{"benchmark": "square_s", "strategy": "score", "seed": 0, "repeat": 1, "k": 20, "key_bits": 520, "gates_redacted": 80, "adjacent_pairs_selected": 6, "attack": {"status": "timeout", "seconds": 120.521, "iterations": 67, "key_correct": null, "notes": []}}
{"benchmark": "square_s", "strategy": "random", "seed": 1, "repeat": 0, "k": 29, "key_bits": 520, "gates_redacted": 117, "adjacent_pairs_selected": 1, "attack": {"status": "broken", "seconds": 61.508, "iterations": 45, "key_correct": true, "notes": []}}
{"benchmark": "square_s", "strategy": "random", "seed": 2, "repeat": 0, "k": 28, "key_bits": 512, "gates_redacted": 110, "adjacent_pairs_selected": 2, "attack": {"status": "timeout", "seconds": 121.078, "iterations": 51, "key_correct": null, "notes": []}}
{"benchmark": "square_s", "strategy": "random", "seed": 3, "repeat": 0, "k": 30, "key_bits": 520, "gates_redacted": 118, "adjacent_pairs_selected": 2, "attack": {"status": "broken", "seconds": 76.34, "iterations": 53, "key_correct": true, "notes": []}}
{"benchmark": "square_s", "strategy": "random", "seed": 4, "repeat": 0, "k": 27, "key_bits": 520, "gates_redacted": 108, "adjacent_pairs_selected": 6, "attack": {"status": "timeout", "seconds": 120.702, "iterations": 54, "key_correct": null, "notes": []}}
{"benchmark": "multiplier_s", "strategy": "rocgc", "runs": 2, "key_bits": [520], "k": [21], "adjacent_pairs": [0], "broken": 2, "median_seconds": 4.8865, "dips": [57, 57]}
{"benchmark": "multiplier_s", "strategy": "score", "runs": 2, "key_bits": [512], "k": [20], "adjacent_pairs": [11], "broken": 2, "median_seconds": 3.675, "dips": [64, 64]}
{"benchmark": "multiplier_s", "strategy": "random", "runs": 4, "key_bits": [512, 520], "k": [27, 29, 30], "adjacent_pairs": [3, 5, 6, 9], "broken": 3, "median_seconds": 15.077, "dips": [29, 49, 52, 75]}
{"benchmark": "arbiter_s", "strategy": "rocgc", "runs": 2, "key_bits": [512], "k": [23], "adjacent_pairs": [0], "broken": 2, "median_seconds": 4.797000000000001, "dips": [251, 251]}
{"benchmark": "arbiter_s", "strategy": "score", "runs": 2, "key_bits": [520], "k": [24], "adjacent_pairs": [19], "broken": 2, "median_seconds": 27.2635, "dips": [463, 463]}
{"benchmark": "arbiter_s", "strategy": "random", "runs": 4, "key_bits": [512, 520], "k": [35, 38, 39, 40], "adjacent_pairs": [6, 8], "broken": 4, "median_seconds": 5.1265, "dips": [256, 370, 255, 268]}
{"benchmark": "square_s", "strategy": "rocgc", "runs": 2, "key_bits": [512], "k": [20], "adjacent_pairs": [0], "broken": 2, "median_seconds": 115.9265, "dips": [62, 62]}
{"benchmark": "square_s", "strategy": "score", "runs": 2, "key_bits": [520], "k": [20], "adjacent_pairs": [6], "broken": 0, "median_seconds": Infinity, "dips": [67, 67]}
{"benchmark": "square_s", "strategy": "random", "runs": 4, "key_bits": [512, 520], "k": [27, 28, 29, 30], "adjacent_pairs": [1, 2, 6], "broken": 2, "median_seconds": Infinity, "dips": [45, 51, 53, 54]}
```

## GENERATED TABLES: results/tables.md

## Summary

| benchmark | iter | area back-end | timeout (s) | LUTs at first TO | gates redacted | a% LUT | a% LUT (unit) | a% LUT +key storage | ‖k‖ LUT (redundant outputs) | a% eFPGA (IO-bound / logic-bound, storage incl.) | eFPGA bitstream |
|---|---|---|---|---|---|---|---|---|---|---|---|
| sin_s | 1 | yosys | 120.0 | 25 | 92 | 22.37 | 15.37 | 75.65 | 472 (18) | 1838.28 / 1044.87 | 7040 |
| sin_s | 2 | yosys | 120.0 | 25 | 173 | 71.66 | 86.07 | 326.31 | 2256 (23) | 4089.93 / 1836.67 | 15552 |
| square_s | 1 | yosys | 120.0 | 30 | 120 | 53.99 | 45.47 | 213.34 | 744 (35) | 7761.66 / 3486.31 | 15552 |
| square_s | 2 | yosys | 120.0 | 25 | 200 | 199.74 | 247.11 | 939.94 | 3456 (17) | 13720.33 / 5410.54 | 27392 |
| log2_s | 1 | yosys | 120.0 | 60 | 227 | 581.77 | 208.89 | 1536.19 | 712 (22) | 48559.12 / 21800.94 | 15552 |
| log2_s | 2 | yosys | 120.0 | 60 | 332 | 1073.59 | 609.74 | 3465.01 | 1784 (16) | 33859.38 / 21799.33 | 10880 |
| multiplier_s | 1 | yosys | 120.0 | 30 | 120 | 103.8 | 88.82 | 400.87 | 680 (25) | 15831.85 / 7111.18 | 15552 |
| multiplier_s | 2 | yosys | 120.0 | 25 | 197 | 242.16 | 408.29 | 1409.48 | 2672 (7) | 21476.89 / 7106.25 | 21056 |
| arbiter_s | 1 | yosys | 120.0 | 90 | 315 | 462.15 | 167.62 | 1220.22 | 1432 (37) | 75867.18 / 13357.07 | 61056 |
| arbiter_s | 2 | yosys | 120.0 | 25 | 157 | 736.58 | 349.78 | 2049.44 | 2480 (11) | 26027.32 / 8613.66 | 21056 |
| sin | 1 | unit | 180.0 | 5 | 19 | 1.5 | 1.5 | 4.28 | 80 (4) | 146.49 / 146.49 | 1856 |
| sin | 2 | unit | 180.0 | 5 | 31 | 12.43 | 12.43 | 31.35 | 544 (3) | 146.33 / 146.33 | 1856 |
| arbiter | 1 | unit | 180.0 | 60 | 213 | 6.67 | 6.67 | 19.1 | 872 (21) | 1153.44 / 231.54 | 34560 |
| arbiter | 2 | unit | 180.0 | 25 | 173 | 15.91 | 15.91 | 40.55 | 1728 (0) | 516.3 / 231.71 | 15552 |
| square | 1 | unit | 180.0 | 5 | 18 | 0.54 | 0.54 | 1.5 | 104 (3) | 38.97 / 38.97 | 1856 |
| square | 2 | unit | 180.0 | 5 | 31 | 2.17 | 2.17 | 5.58 | 368 (3) | 38.93 / 38.93 | 1856 |
| multiplier | 1 | unit | 180.0 | 25 | 91 | 1.02 | 1.02 | 2.98 | 304 (13) | 104.94 / 59.63 | 7040 |
| multiplier | 2 | unit | 180.0 | 5 | 25 | 1.34 | 1.34 | 3.4 | 320 (0) | 27.13 / 27.13 | 1856 |
| log2 | 1 | unit | 180.0 | 5 | 20 | 0.39 | 0.39 | 1.08 | 120 (5) | 24.33 / 24.33 | 1856 |
| log2 | 2 | unit | 180.0 | 5 | 40 | 2.94 | 2.94 | 7.38 | 768 (5) | 24.29 / 24.29 | 1856 |

## SAT-time growth vs #LUTs (in-range fits)

| benchmark | iter | #broken points | k range | #TO points (censored, excluded) | power law t∝k^p (log-log R²) | exponential t∝e^(bk) (log R²) |
|---|---|---|---|---|---|---|
| log2_s | 1 | 4 | 5–35 | 1 | p = 1.19 (R²=0.97) | b = 0.0829/LUT (R²=1.00) |
| log2_s | 2 | 4 | 5–35 | 1 | p = 1.56 (R²=0.98) | b = 0.107/LUT (R²=0.97) |
| arbiter_s | 1 | 5 | 5–60 | 1 | p = 1.65 (R²=0.95) | b = 0.0788/LUT (R²=0.97) |
| arbiter_s | 1 | 11 | 5–75 | 1 | p = 2.04 (R²=0.96) | b = 0.0752/LUT (R²=0.93) |

Descriptive fits over the solved points only; not extrapolated beyond the measured k range.

## Detailed results

### sin_s  (inputs 12, outputs 13, logic gates 2858, base area 2356.494 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [2868, 1567, 823]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.53 | 2.28 | 8.66 | 72 | 42 | 5.50 | 26 | True | True |
| 1 | 25 LUTs | 22.37 | 15.37 | 75.65 | 472 | 377 | TO | 107 | - | True |
| 2 | 5 LUTs | 3.85 | 8.17 | 29.13 | 224 | 96 | 6.63 | 48 | True | True |
| 2 | 25 LUTs | 71.66 | 86.07 | 326.31 | 2256 | 1102 | TO | 33 | - | True |
| 1 | 1 eFPGA, same logic as 25 LUTs: 61 LUT4, grid 4x4 (logic-bound 3x3) | 1838.28 (logic-bound 1044.87) | - | (storage included) | 7040 (logic-bound 4032; attacked 1885) | - | TO | 13 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 109 LUT4, grid 6x6 (logic-bound 4x4) | 4089.93 (logic-bound 1836.67) | - | (storage included) | 15552 (logic-bound 7040; attacked 3337) | - | TO | 12 | - | True (programmed from bitstream ok: True) |

### square_s  (inputs 16, outputs 32, logic gates 1551, base area 1241.954 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [1561, 875, 464]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 10.02 | 7.84 | 37.44 | 128 | 82 | 72.83 | 30 | True | True |
| 1 | 25 LUTs | 45.64 | 38.69 | 181.0 | 632 | 414 | 90.11 | 56 | True | True |
| 1 | 30 LUTs | 53.99 | 45.47 | 213.34 | 744 | 470 | TO | 60 | - | True |
| 2 | 5 LUTs | 89.25 | 64.53 | 281.15 | 896 | 626 | 62.65 | 110 | True | True |
| 2 | 25 LUTs | 199.74 | 247.11 | 939.94 | 3456 | 1594 | TO | 31 | - | True |
| 1 | 1 eFPGA, same logic as 30 LUTs: 94 LUT4, grid 6x6 (logic-bound 4x4) | 7761.66 (logic-bound 3486.31) | - | (storage included) | 15552 (logic-bound 7040; attacked 2911) | - | TO | 12 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 133 LUT4, grid 8x8 (logic-bound 5x5) | 13720.33 (logic-bound 5410.54) | - | (storage included) | 27392 (logic-bound 10880; attacked 4060) | - | TO | 13 | - | True (programmed from bitstream ok: True) |

### log2_s  (inputs 24, outputs 15, logic gates 316, base area 198.436 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [335, 205, 108]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 59.38 | 32.67 | 198.79 | 104 | 84 | 0.10 | 36 | True | True |
| 1 | 25 LUTs | 209.52 | 94.56 | 638.47 | 320 | 261 | 0.56 | 92 | True | True |
| 1 | 30 LUTs | 216.49 | 105.38 | 699.06 | 360 | 287 | 0.76 | 98 | True | True |
| 1 | 35 LUTs | 244.1 | 116.42 | 780.29 | 400 | 317 | 1.31 | 132 | True | True |
| 1 | 60 LUTs | 581.77 | 208.89 | 1536.19 | 712 | 577 | TO | 44 | - | True |
| 2 | 5 LUTs | 222.52 | 103.51 | 608.58 | 288 | 223 | 0.56 | 155 | True | True |
| 2 | 25 LUTs | 409.92 | 224.41 | 1300.0 | 664 | 456 | 7.29 | 261 | True | True |
| 2 | 30 LUTs | 461.53 | 257.93 | 1491.02 | 768 | 528 | 6.88 | 252 | True | True |
| 2 | 35 LUTs | 526.68 | 300.62 | 1727.75 | 896 | 592 | 14.45 | 271 | True | True |
| 2 | 60 LUTs | 1073.59 | 609.74 | 3465.01 | 1784 | 1143 | TO | 289 | - | True |
| 1 | 1 eFPGA, same logic as 60 LUTs: 85 LUT4, grid 6x6 (logic-bound 4x4) | 48559.12 (logic-bound 21800.94) | - | (storage included) | 15552 (logic-bound 7040; attacked 2620) | - | TO | 21 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 60 LUTs: 92 LUT4, grid 5x5 (logic-bound 4x4) | 33859.38 (logic-bound 21799.33) | - | (storage included) | 10880 (logic-bound 7040; attacked 2756) | - | TO | 23 | - | True (programmed from bitstream ok: True) |

### multiplier_s  (inputs 20, outputs 20, logic gates 722, base area 608.874 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [722, 394, 207]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 16.51 | 18.04 | 75.93 | 136 | 86 | 0.31 | 33 | True | True |
| 1 | 25 LUTs | 89.21 | 76.49 | 344.34 | 584 | 410 | 15.59 | 60 | True | True |
| 1 | 30 LUTs | 103.8 | 88.82 | 400.87 | 680 | 482 | TO | 36 | - | True |
| 2 | 5 LUTs | 54.48 | 113.7 | 376.02 | 736 | 276 | 3.37 | 100 | True | True |
| 2 | 25 LUTs | 242.16 | 408.29 | 1409.48 | 2672 | 1065 | TO | 38 | - | True |
| 1 | 1 eFPGA, same logic as 30 LUTs: 88 LUT4, grid 6x6 (logic-bound 4x4) | 15831.85 (logic-bound 7111.18) | - | (storage included) | 15552 (logic-bound 7040; attacked 2719) | - | TO | 16 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 115 LUT4, grid 7x7 (logic-bound 4x4) | 21476.89 (logic-bound 7106.25) | - | (storage included) | 21056 (logic-bound 7040; attacked 3487) | - | TO | 15 | - | True (programmed from bitstream ok: True) |

### arbiter_s  (inputs 64, outputs 33, logic gates 893, base area 502.474 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [926, 493, 262]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 42.4 | 11.55 | 93.22 | 96 | 74 | 0.71 | 68 | True | True |
| 1 | 25 LUTs | 189.99 | 65.79 | 477.98 | 544 | 277 | 5.22 | 273 | True | True |
| 1 | 30 LUTs | 208.36 | 75.18 | 538.7 | 624 | 307 | 8.28 | 320 | True | True |
| 1 | 35 LUTs | 233.4 | 84.62 | 606.09 | 704 | 337 | 14.10 | 387 | True | True |
| 1 | 60 LUTs | 351.46 | 129.38 | 927.42 | 1088 | 456 | 54.86 | 565 | True | True |
| 1 | 90 LUTs | 462.15 | 167.62 | 1220.22 | 1432 | 570 | TO | 629 | - | True |
| 2 | 5 LUTs | 150.56 | 60.06 | 379.25 | 432 | 252 | 5.90 | 385 | True | True |
| 2 | 25 LUTs | 736.58 | 349.78 | 2049.44 | 2480 | 746 | TO | 530 | - | True |
| 1 | 1 eFPGA, same logic as 90 LUTs: 197 LUT4, grid 12x12 (logic-bound 5x5) | 75867.18 (logic-bound 13357.07) | - | (storage included) | 61056 (logic-bound 10880; attacked 6053) | - | TO | 39 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 102 LUT4, grid 7x7 (logic-bound 4x4) | 26027.32 (logic-bound 8613.66) | - | (storage included) | 21056 (logic-bound 7040; attacked 3123) | - | TO | 31 | - | True (programmed from bitstream ok: True) |

### sin  (inputs 24, outputs 25, logic gates 5416, base area 7648.032 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [5428, 2978, 1574]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 1.5 | 1.5 | 4.28 | 80 | 52 | TO | 19 | - | True |
| 2 | 5 LUTs | 12.43 | 12.43 | 31.35 | 544 | 296 | TO | 61 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 10 LUT4, grid 2x2 (logic-bound 2x2) | 146.49 (logic-bound 146.49) | - | (storage included) | 1856 (logic-bound 1856; attacked 310) | - | TO | 71 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 20 LUT4, grid 2x2 (logic-bound 2x2) | 146.33 (logic-bound 146.33) | - | (storage included) | 1856 (logic-bound 1856; attacked 617) | - | TO | 22 | - | True (programmed from bitstream ok: True) |

### arbiter  (inputs 256, outputs 129, logic gates 11839, base area 18657.772 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [12095, 6060, 3077]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.63 | 0.63 | 1.77 | 80 | 80 | 3.60 | 58 | True | True |
| 1 | 25 LUTs | 3.14 | 3.14 | 8.84 | 400 | 400 | 40.72 | 348 | True | True |
| 1 | 60 LUTs | 6.67 | 6.67 | 19.1 | 872 | 872 | TO | 771 | - | True |
| 2 | 5 LUTs | 2.93 | 2.93 | 7.49 | 320 | 288 | 19.14 | 255 | True | True |
| 2 | 25 LUTs | 15.91 | 15.91 | 40.55 | 1728 | 1472 | TO | 1083 | - | True |
| 1 | 1 eFPGA, same logic as 60 LUTs: 120 LUT4, grid 9x9 (logic-bound 4x4) | 1153.44 (logic-bound 231.54) | - | (storage included) | 34560 (logic-bound 7040; attacked 3687) | - | TO | 25 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 76 LUT4, grid 6x6 (logic-bound 4x4) | 516.3 (logic-bound 231.71) | - | (storage included) | 15552 (logic-bound 7040; attacked 2296) | - | TO | 40 | - | True (programmed from bitstream ok: True) |

### square  (inputs 64, outputs 128, logic gates 18485, base area 28753.536 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [18488, 10153, 5437]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.54 | 0.54 | 1.5 | 104 | 104 | TO | 26 | - | True |
| 2 | 5 LUTs | 2.17 | 2.17 | 5.58 | 368 | 368 | TO | 76 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 13 LUT4, grid 2x2 (logic-bound 2x2) | 38.97 (logic-bound 38.97) | - | (storage included) | 1856 (logic-bound 1856; attacked 403) | - | TO | 44 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 19 LUT4, grid 2x2 (logic-bound 2x2) | 38.93 (logic-bound 38.93) | - | (storage included) | 1856 (logic-bound 1856; attacked 589) | - | TO | 28 | - | True (programmed from bitstream ok: True) |

### multiplier  (inputs 128, outputs 128, logic gates 27062, base area 41265.112 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [27187, 14793, 7550]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.28 | 0.28 | 0.79 | 80 | 44 | 150.76 | 13 | True | True |
| 1 | 25 LUTs | 1.02 | 1.02 | 2.98 | 304 | 156 | TO | 23 | - | True |
| 2 | 5 LUTs | 1.34 | 1.34 | 3.4 | 320 | 200 | TO | 57 | - | True |
| 1 | 1 eFPGA, same logic as 25 LUTs: 38 LUT4, grid 4x4 (logic-bound 3x3) | 104.94 (logic-bound 59.63) | - | (storage included) | 7040 (logic-bound 4032; attacked 1178) | - | TO | 19 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 10 LUT4, grid 2x2 (logic-bound 2x2) | 27.13 (logic-bound 27.13) | - | (storage included) | 1856 (logic-bound 1856; attacked 310) | - | TO | 39 | - | True (programmed from bitstream ok: True) |

### log2  (inputs 32, outputs 32, logic gates 32060, base area 46046.728 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [32092, 17622, 9091]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.39 | 0.39 | 1.08 | 120 | 90 | TO | 16 | - | True |
| 2 | 5 LUTs | 2.94 | 2.94 | 7.38 | 768 | 424 | TO | 66 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 19 LUT4, grid 2x2 (logic-bound 2x2) | 24.33 (logic-bound 24.33) | - | (storage included) | 1856 (logic-bound 1856; attacked 577) | - | TO | 19 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 28 LUT4, grid 2x2 (logic-bound 2x2) | 24.29 (logic-bound 24.29) | - | (storage included) | 1856 (logic-bound 1856; attacked 856) | - | TO | 14 | - | True (programmed from bitstream ok: True) |

## Selection ablation (RoCGC vs score-only vs random)

Equal key budget of 512 bits per strategy, iter1, 120.0 s timeout, run alone (serially). rocgc/score are deterministic and were attacked twice; random uses one run per seed.

| benchmark | strategy | runs | k | ‖k‖ | adjacent pairs | broken / runs | t (s) per run | DIPs per run |
|---|---|---|---|---|---|---|---|---|
| multiplier_s | rocgc | 2 | 21 | 520 | 0 | 2/2 | 5.21/4.56 | 57/57 |
| multiplier_s | score | 2 | 20 | 512 | 11 | 2/2 | 3.75/3.60 | 64/64 |
| multiplier_s | random | 4 | 30/27/29 | 520/512 | 6/5/3/9 | 3/4 | TO/24.87/3.85/5.28 | 29/49/52/75 |
| arbiter_s | rocgc | 2 | 23 | 512 | 0 | 2/2 | 4.92/4.68 | 251/251 |
| arbiter_s | score | 2 | 24 | 520 | 19 | 2/2 | 28.20/26.33 | 463/463 |
| arbiter_s | random | 4 | 38/39/40/35 | 512/520 | 8/6 | 4/4 | 5.16/5.56/3.75/5.09 | 256/370/255/268 |
| square_s | rocgc | 2 | 20 | 512 | 0 | 2/2 | 118.67/113.18 | 62/62 |
| square_s | score | 2 | 20 | 520 | 6 | 0/2 | TO/TO | 67/67 |
| square_s | random | 4 | 29/28/30/27 | 520/512 | 1/2/6 | 2/4 | 61.51/TO/76.34/TO | 45/51/53/54 |
