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
                         f"(bitstream ok: {e.get('bitstream_generated_and_checked')}) |")
    return "\n".join(lines) + "\n"


def summary(recs):
    """One row per benchmark & iteration: LUTs needed to reach timeout, a% there, vs eFPGA."""
    rows = ["| benchmark | iter | timeout (s) | LUTs at first TO | a% LUT | a% LUT +key storage | ‖k‖ LUT | "
            "a% eFPGA (IO-bound / logic-bound) | eFPGA bitstream |",
            "|---|---|---|---|---|---|---|---|---|"]
    for rec in recs:
        for it in sorted({p["iteration"] for p in rec["points"]}):
            pts = [p for p in rec["points"] if p["iteration"] == it]
            to = next((p for p in pts if p["attack"]["status"] == "timeout"), None)
            last = to or pts[-1]
            e = next((e for e in rec["efpga"] if e["iteration"] == it), None)
            rows.append(f"| {rec['benchmark']} | {it} | {rec['config']['timeout']} | "
                        f"{last['k'] if to else '>' + str(last['k'])} | {last['area_overhead_pct']} | "
                        f"{last.get('area_overhead_keystore_pct')} | {last['key_bits']} | "
                        f"{(str(e['area_overhead_pct']) + ' / ' + str(e.get('area_overhead_logic_bound_pct'))) if e else '-'} | "
                        f"{e['key_bits'] if e else '-'} |")
    return "\n".join(rows) + "\n"


def growth_fit(rec):
    """Fit SAT time vs #LUTs on the broken points: quadratic t = a k^2 and exponential
    t = a e^{bk} (paper: 'somewhere between quadratic and exponential').  Reports R^2 and
    the k at which each model reaches the paper's 24 h timeout."""
    import math
    out = []
    for it in sorted({p["iteration"] for p in rec["points"]}):
        pts = [(p["k"], p["attack"]["seconds"]) for p in rec["points"]
               if p["iteration"] == it and p["attack"]["status"] == "broken" and p["attack"]["seconds"] > 0]
        if len(pts) < 3:
            continue
        ks = [k for k, _ in pts]; ts = [t for _, t in pts]
        mt = sum(ts) / len(ts)
        sst = sum((t - mt) ** 2 for t in ts)
        a2 = sum(t * k * k for k, t in pts) / sum(k ** 4 for k in ks)
        r2q = 1 - sum((t - a2 * k * k) ** 2 for k, t in pts) / sst
        lx = [math.log(t) for t in ts]
        n = len(ks); mk = sum(ks) / n; ml = sum(lx) / n
        b = sum((k - mk) * (l - ml) for k, l in zip(ks, lx)) / sum((k - mk) ** 2 for k in ks)
        la = ml - b * mk
        r2e = 1 - sum((t - math.exp(la + b * k)) ** 2 for k, t in pts) / sst
        k24q = math.sqrt(86400 / a2)
        k24e = (math.log(86400) - la) / b if b > 0 else float("inf")
        out.append(f"| {rec['benchmark']} | {it} | {len(pts)} | {a2:.4g}·k² (R²={r2q:.2f}) | "
                   f"{math.exp(la):.3g}·e^({b:.3g}k) (R²={r2e:.2f}) | {k24q:.0f} | {k24e:.0f} |")
    return out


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
    a = ap.parse_args()
    recs = [r for j in a.json for r in json.loads(Path(j).read_text())]
    if a.md:
        fits = [r for rec in recs for r in growth_fit(rec)]
        if a.fig6:
            fits += growth_fit(json.loads(Path(a.fig6).read_text())[0])
        fit_md = ("| benchmark | iter | #broken points | quadratic fit | exponential fit | k for 24 h (quad) | "
                  "k for 24 h (exp) |\n|---|---|---|---|---|---|---|\n" + "\n".join(fits) + "\n")
        Path(a.md).write_text("## Summary\n\n" + summary(recs) + "\n## SAT-time growth vs #LUTs (extrapolation to the "
                              "paper's 24 h timeout)\n\n" + fit_md + "\n## Detailed results\n" + table(recs))
    if a.fig6:
        fig6(json.loads(Path(a.fig6).read_text())[0], a.png)
