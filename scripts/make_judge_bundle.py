"""Concatenate the code (and only the code + execution logs) into judge/code_bundle.md
for the LLM-B judge chat.  The paper, README and docs are deliberately excluded
(LockForge role isolation: the judge sees code only).

usage: python scripts/make_judge_bundle.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = sorted((ROOT / "evolute").glob("*.py")) + sorted((ROOT / "scripts").glob("*.py")) + \
    [ROOT / "scripts/run_all.sh", ROOT / "requirements.txt"] + sorted((ROOT / "tests").glob("*.py"))
LOGS = [ROOT / "results/logs/pytest.log"] + sorted((ROOT / "results/logs").glob("table2_*.log")) + \
    sorted((ROOT / "results/logs").glob("fig6_*.log")) + sorted((ROOT / "results/logs").glob("ablation_*.log")) + \
    [ROOT / "results/tables.md"]
OTHER = ["benchmarks/epfl/*.aig (EPFL suite, lsils/benchmarks)", "benchmarks/scaled/*.aig + .v (generated)",
         "benchmarks/iscas/c17.bench", "pdk/NangateOpenCellLibrary_typical.lib (+ SHA256SUMS)",
         "results/*.json (raw results)", "results/fig6_arbiter_s.png"]


def main():
    out = ["# Code bundle for the LLM-B judge (code + complete execution logs only)\n",
           "Files included: " + ", ".join(str(f.relative_to(ROOT)) for f in FILES) + "\n",
           "Data files in the repository but not inlined (binary/large): " + "; ".join(OTHER) + "\n"]
    for f in FILES:
        lang = {".py": "python", ".sh": "sh"}.get(f.suffix, "text")
        out.append(f"\n## FILE: {f.relative_to(ROOT)}\n\n```{lang}\n{f.read_text().rstrip()}\n```\n")
    for f in LOGS:
        if f.exists():
            body = f.read_text().rstrip()
            if f.suffix == ".md":
                out.append(f"\n## GENERATED TABLES: {f.relative_to(ROOT)}\n\n{body}\n")
            else:
                out.append(f"\n## EXECUTION LOG (complete): {f.relative_to(ROOT)}\n\n```text\n{body}\n```\n")
    p = ROOT / "judge/code_bundle.md"
    p.write_text("".join(out))
    print(f"wrote {p} ({p.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
