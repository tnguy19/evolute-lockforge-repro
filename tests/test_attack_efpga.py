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
