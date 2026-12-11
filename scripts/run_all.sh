#!/bin/sh
# Re-run every experiment of results/RESULTS.md: 4 parallel Table-II jobs (~1.5 h on 4 cores),
# then the selection ablation ALONE (serial, ~30 min) so its timings are not perturbed.
set -e
cd "$(dirname "$0")/.."
mkdir -p results/logs
S=benchmarks/scaled; E=benchmarks/epfl
python3 -u -m evolute table2 $S/sin_s.aig $S/square_s.aig $S/log2_s.aig --timeout 120 --area yosys \
  --out results/table2_scaled_a.json > results/logs/table2_scaled_a.log 2>&1 &
( python3 -u -m evolute table2 $S/multiplier_s.aig $S/arbiter_s.aig --timeout 120 --area yosys \
    --out results/table2_scaled_b.json > results/logs/table2_scaled_b.log 2>&1
  python3 -u -m evolute table2 $S/arbiter_s.aig --ks 5 10 15 20 25 30 35 40 50 60 75 90 --timeout 120 --area unit \
    --no-stop --out results/fig6_arbiter_s.json > results/logs/fig6_arbiter_s.log 2>&1 ) &
python3 -u -m evolute table2 $E/sin.aig $E/arbiter.aig $E/square.aig --ks 5 25 60 150 --timeout 180 --area unit \
  --out results/table2_epfl_a.json > results/logs/table2_epfl_a.log 2>&1 &
python3 -u -m evolute table2 $E/multiplier.aig $E/log2.aig --ks 5 25 60 150 --timeout 180 --area unit \
  --out results/table2_epfl_b.json > results/logs/table2_epfl_b.log 2>&1 &
wait
python3 -u scripts/ablation_selection.py $S/multiplier_s.aig $S/arbiter_s.aig $S/square_s.aig --budget 512 \
  --timeout 120 --repeats 2 --seeds 1 2 3 4 --out results/ablation_selection.json > results/logs/ablation_selection.log 2>&1
python3 scripts/make_tables.py results/table2_scaled_a.json results/table2_scaled_b.json results/table2_epfl_a.json \
  results/table2_epfl_b.json --md results/tables.md --fig6 results/fig6_arbiter_s.json --png results/fig6_arbiter_s.png \
  --ablation results/ablation_selection.json --results results/RESULTS.md
