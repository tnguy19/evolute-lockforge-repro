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
