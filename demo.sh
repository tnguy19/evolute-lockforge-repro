#!/usr/bin/env bash
# Live demo: split, redact and SAT-attack c17, then arbiter_s with 5 and 25 LUTs (~7 s of compute).
# Usage: bash demo.sh   (press Enter to step through)
# Needs only: pip install python-sat networkx
set -e
cd "$(dirname "$0")"
pause() { read -r -p "  [enter] " _; }

echo "== 1. split c17 into sub-circuits (paper Fig. 5)"
python -m evolute split benchmarks/iscas/c17.bench; pause

echo "== 2. redact 2 sub-circuits into LUTs"
python -m evolute redact benchmarks/iscas/c17.bench --iter 1 --k 2 \
    --out /tmp/c17_locked.bench --key-out /tmp/c17_key.txt
echo "correct key: $(cat /tmp/c17_key.txt)"
grep -m 7 'lut1_' /tmp/c17_locked.bench; pause

echo "== 3. SAT attack with the original c17 as the oracle"
python -m evolute attack /tmp/c17_locked.bench benchmarks/iscas/c17.bench --timeout 30; pause

echo "== 4. arbiter_s: 5 LUTs, then 25 LUTs"
for k in 5 25; do
  python -m evolute redact benchmarks/scaled/arbiter_s.aig --iter 1 --k $k --out /tmp/a$k.bench
  python -m evolute attack /tmp/a$k.bench benchmarks/scaled/arbiter_s.aig --timeout 60
done
