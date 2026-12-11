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
