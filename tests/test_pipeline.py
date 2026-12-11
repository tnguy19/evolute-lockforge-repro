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
