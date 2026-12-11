"""Turn results/*.json into Table-II-style markdown and the Fig.-6-style plot.

usage: python scripts/make_tables.py results/table2_scaled.json [more.json ...] --md out.md [--fig6 fig6.json --png out.png]
"""
import argparse
import json
from pathlib import Path


def fmt_t(a):
    return "TO" if a["status"] == "timeout" else f"{a['seconds']:.2f}"


def table(recs):
    lines = []
    for rec in recs:
        cfg = rec["config"]
        lines.append(f"\n### {rec['benchmark']}  (inputs {rec['inputs']}, outputs {rec['outputs']}, logic gates "
                     f"{rec.get('logic_gates', rec['gates'])}, base area {rec['base_area']} um^2 [{cfg['area']}], "
                     f"SAT timeout {cfg['timeout']} s)\n")
        lines.append(f"sub-circuits per iteration (iter0, iter1, iter2): {rec['subcircuits_per_iter']}\n")
        lines.append("| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | "
                     "recovered key verified | correct-key equiv |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for p in rec["points"]:
            a = p["attack"]
            lines.append(f"| {p['iteration']} | {p['k']} LUTs | {p['area_overhead_pct']} | {p.get('area_overhead_unit_pct')} | "
                         f"{p.get('area_overhead_keystore_pct')} | {p['key_bits']} | {p.get('effective_key_bits')} | "
                         f"{fmt_t(a)} | {a['iterations']} | {a['key_correct'] if a['status'] == 'broken' else '-'} | "
                         f"{p['correct_key_equivalent']} |")
        for e in rec["efpga"]:
            a = e.get("attack", {"status": "n/a", "seconds": 0, "iterations": "-", "key_correct": "-"})
            f = e["fabric"]
            lines.append(f"| {e['iteration']} | 1 eFPGA, same logic as {e['k']} LUTs: {f['luts']} LUT4, grid {f['grid']} "
                         f"(logic-bound {f.get('grid_logic_bound')}) | {e['area_overhead_pct']} "
                         f"(logic-bound {e.get('area_overhead_logic_bound_pct')}) | - | (storage included) | "
                         f"{e['key_bits']} (logic-bound {e.get('key_bits_logic_bound')}; attacked {e.get('attack_key_bits')}) | "
                         f"- | {fmt_t(a) if a['status'] != 'n/a' else 'n/a'} | {a['iterations']} | "
                         f"{a['key_correct'] if a.get('status') == 'broken' else '-'} | {e.get('correct_key_equivalent')} "
                         f"(programmed from bitstream ok: {e.get('programmed_from_bitstream_equivalent')}) |")
    return "\n".join(lines) + "\n"


def summary(recs):
    """One row per benchmark & iteration: LUTs needed to reach timeout, a% there, vs eFPGA.
    Every row carries the back-end a% *and* the deterministic unit-model a%, so rows that use
    different back-ends (Yosys for the scaled set, unit for full EPFL) can be compared."""
    rows = ["| benchmark | iter | area back-end | timeout (s) | LUTs at first TO | gates redacted | a% LUT | "
            "a% LUT (unit) | a% LUT +key storage | ‖k‖ LUT (redundant outputs) | "
            "a% eFPGA (IO-bound / logic-bound, storage incl.) | eFPGA bitstream |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for rec in recs:
        for it in sorted({p["iteration"] for p in rec["points"]}):
            pts = [p for p in rec["points"] if p["iteration"] == it]
            to = next((p for p in pts if p["attack"]["status"] == "timeout"), None)
            last = to or pts[-1]
            e = next((e for e in rec["efpga"] if e["iteration"] == it), None)
            rows.append(f"| {rec['benchmark']} | {it} | {rec['config']['area']} | {rec['config']['timeout']} | "
                        f"{last['k'] if to else '>' + str(last['k'])} | {last.get('gates_redacted', '-')} | "
                        f"{last['area_overhead_pct']} | {last.get('area_overhead_unit_pct')} | "
                        f"{last.get('area_overhead_keystore_pct')} | {last['key_bits']} "
                        f"({last.get('redundant_outputs', '-')}) | "
                        f"{(str(e['area_overhead_pct']) + ' / ' + str(e.get('area_overhead_logic_bound_pct'))) if e else '-'} | "
                        f"{e['key_bits'] if e else '-'} |")
    return "\n".join(rows) + "\n"


def growth_fit(rec):
    """Describe SAT time vs #LUTs on the broken points, *within the measured range only*:
    power law t = a k^p and exponential t = a e^{bk}, both fitted by least squares in log
    space with a free intercept.  Timed-out points are right-censored and left out, so the
    fits describe the solved region and are NOT extrapolated (the round-2 review showed the
    earlier 24 h extrapolation was not valid)."""
    import math
    out = []
    for it in sorted({p["iteration"] for p in rec["points"]}):
        pts = [(p["k"], p["attack"]["seconds"]) for p in rec["points"]
               if p["iteration"] == it and p["attack"]["status"] == "broken" and p["attack"]["seconds"] > 0]
        n_to = sum(1 for p in rec["points"] if p["iteration"] == it and p["attack"]["status"] == "timeout")
        if len(pts) < 3:
            continue
        ly = [math.log(t) for _, t in pts]

        def linfit(xs):
            n = len(xs); mx = sum(xs) / n; my = sum(ly) / n
            sxx = sum((x - mx) ** 2 for x in xs)
            if sxx == 0:
                return float("nan"), float("nan")
            sl = sum((x - mx) * (y - my) for x, y in zip(xs, ly)) / sxx
            ssr = sum((y - (my + sl * (x - mx))) ** 2 for x, y in zip(xs, ly))
            sst = sum((y - my) ** 2 for y in ly)
            return sl, (1 - ssr / sst) if sst else float("nan")

        p_, r2p = linfit([math.log(k) for k, _ in pts])
        b_, r2e = linfit([k for k, _ in pts])
        out.append(f"| {rec['benchmark']} | {it} | {len(pts)} | {min(k for k, _ in pts)}–{max(k for k, _ in pts)} | "
                   f"{n_to} | p = {p_:.2f} (R²={r2p:.2f}) | b = {b_:.3g}/LUT (R²={r2e:.2f}) |")
    return out


def ablation_md(d):
    """Selection ablation at an equal key budget (scripts/ablation_selection.py)."""
    lines = [f"Equal key budget of {d['budget']} bits per strategy, iter{d['iter']}, {d['timeout']} s timeout, "
             "run alone (serially). rocgc/score are deterministic and were attacked twice; "
             "random uses one run per seed.\n",
             "| benchmark | strategy | runs | k | ‖k‖ | adjacent pairs | broken / runs | t (s) per run | DIPs per run |",
             "|---|---|---|---|---|---|---|---|---|"]
    for bench in dict.fromkeys(r["benchmark"] for r in d["rows"]):
        for strat in ("rocgc", "score", "random"):
            rs = [r for r in d["rows"] if r["benchmark"] == bench and r["strategy"] == strat]
            if not rs:
                continue
            uniq = lambda xs: "/".join(str(x) for x in dict.fromkeys(xs))
            ts = "/".join(fmt_t(r["attack"]) for r in rs)
            lines.append(f"| {bench} | {strat} | {len(rs)} | {uniq(r['k'] for r in rs)} | "
                         f"{uniq(r['key_bits'] for r in rs)} | {uniq(r['adjacent_pairs_selected'] for r in rs)} | "
                         f"{sum(r['attack']['status'] == 'broken' for r in rs)}/{len(rs)} | {ts} | "
                         f"{'/'.join(str(r['attack']['iterations']) for r in rs)} |")
    return "\n".join(lines) + "\n"


RESULTS_HEADER = """# Results (generated by scripts/make_tables.py)

Produced by `scripts/run_all.sh` (complete logs in `results/logs/`, raw data in `results/*.json`).
Scaled designs: Yosys + ABC on Nangate45 area, 120 s SAT timeout. Full EPFL designs: Nangate45 unit-area model,
180 s SAT timeout (every row also shows the unit-model a%). Table II jobs ran 4 in parallel on 4 vCPUs; the
selection ablation ran alone afterwards. "TO" means the attack did not finish within the timeout; it does **not**
mean the design is secure (the paper used 24 h). Every recovered key was verified against the correct key, every
correct key was checked for equivalence, every split level was proven identical after re-assembly, and every
eFPGA netlist was programmed from its own bitstream and checked. Interpretation: `docs/REPORT.md`.

![Fig. 6 analogue](fig6_arbiter_s.png)

"""


def fig6(rec, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 3.6))
    ax2 = ax.twinx()
    for it, mk in ((1, "o"), (2, "s")):
        pts = [p for p in rec["points"] if p["iteration"] == it]
        if not pts:
            continue
        ks = [p["k"] for p in pts]
        ts = [p["attack"]["seconds"] for p in pts]
        ax.plot(ks, ts, marker=mk, label=f"SAT time, iter{it}")
        ax2.plot(ks, [p["key_bits"] for p in pts], marker=mk, linestyle="--", alpha=0.6, label=f"key bits, iter{it}")
    ax.axhline(rec["config"]["timeout"], color="grey", linewidth=0.8, linestyle=":")
    ax.set_xlabel("# redacted sub-circuits (LUTs)")
    ax.set_ylabel("SAT attack time (s), TO line dotted")
    ax2.set_ylabel("key length (bits)")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, fontsize=7, loc="upper left")
    ax.set_title(f"{rec['benchmark']}: #redactions vs SAT time vs key length")
    fig.tight_layout()
    fig.savefig(png, dpi=150)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("json", nargs="*")
    ap.add_argument("--md")
    ap.add_argument("--fig6")
    ap.add_argument("--png")
    ap.add_argument("--ablation", help="results/ablation_selection.json")
    ap.add_argument("--results", help="also write the full RESULTS.md (header + tables + ablation)")
    a = ap.parse_args()
    recs = [r for j in a.json for r in json.loads(Path(j).read_text())]
    if a.md:
        fits = [r for rec in recs for r in growth_fit(rec)]
        if a.fig6:
            fits += growth_fit(json.loads(Path(a.fig6).read_text())[0])
        fit_md = ("| benchmark | iter | #broken points | k range | #TO points (censored, excluded) | "
                  "power law t∝k^p (log-log R²) | exponential t∝e^(bk) (log R²) |\n|---|---|---|---|---|---|---|\n"
                  + "\n".join(fits) + "\n\nDescriptive fits over the solved points only; not extrapolated "
                  "beyond the measured k range.\n")
        body = ("## Summary\n\n" + summary(recs) + "\n## SAT-time growth vs #LUTs (in-range fits)\n\n"
                + fit_md + "\n## Detailed results\n" + table(recs))
        if a.ablation:
            body += "\n## Selection ablation (RoCGC vs score-only vs random)\n\n" + \
                    ablation_md(json.loads(Path(a.ablation).read_text()))
        Path(a.md).write_text(body)
        if a.results:
            Path(a.results).write_text(RESULTS_HEADER + body)
    if a.fig6:
        fig6(json.loads(Path(a.fig6).read_text())[0], a.png)
