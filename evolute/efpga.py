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
