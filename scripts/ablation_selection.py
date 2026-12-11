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
