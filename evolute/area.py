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
