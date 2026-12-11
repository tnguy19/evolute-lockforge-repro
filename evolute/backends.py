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
