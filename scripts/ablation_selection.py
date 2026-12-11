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
