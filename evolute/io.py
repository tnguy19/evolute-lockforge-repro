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
