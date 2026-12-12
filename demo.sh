#!/usr/bin/env bash
# Live demo of the EvoLUTe reproduction (about 7 s of compute; press Enter to step through).
# Usage: bash demo.sh        Needs only: pip install python-sat networkx
set -e
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python)
TMP=$(mktemp -d)

B=$'\e[1m'; C=$'\e[36m'; G=$'\e[32m'; Y=$'\e[33m'; D=$'\e[2m'; R=$'\e[0m'
step()  { echo; echo "${B}${C}━━ $1 ━━${R}"; }
say()   { echo "  $*"; }
cmd()   { echo "${D}  \$ $*${R}"; }
ok()    { echo "  ${G}✓ $*${R}"; }
pause() { echo; read -r -p "${D}  [Enter to continue]${R} " _ || true; }

# run an attack and print a one-line summary; sets SECS and DIPS
attack() {
  cmd evolute attack "$(basename "$1")" "$2"
  local out; out=$("$PY" -m evolute attack "$1" "$2" --timeout 60)
  read -r STATUS SECS DIPS KEYOK < <("$PY" -c 'import json,sys; d=json.loads(sys.argv[1]); print(d["status"], d["seconds"], d["iterations"], d.get("key_correct"))' "$out")
  if [ "$STATUS" = broken ]; then
    ok "Key cracked after $DIPS oracle queries in $SECS s."
    [ "$KEYOK" = True ] && ok "Recovered key checked: the unlocked circuit is equivalent to the original."
  else
    say "${Y}Attack did not finish within 60 s ($DIPS queries).${R}"
  fi
}

echo "${B}EvoLUTe: hide parts of a circuit inside look-up tables (LUTs) whose contents are the secret key,${R}"
echo "${B}then see how hard the SAT attack has to work to recover that key.${R}"

step "1/4  Split the circuit into sub-circuits"
say "c17 is a tiny 6-gate benchmark circuit. The splitter starts with one gate per"
say "sub-circuit and merges neighbours at each iteration, so pieces get coarser."
cmd evolute split benchmarks/iscas/c17.bench
"$PY" -m evolute split benchmarks/iscas/c17.bench | sed -E 's/min=([0-9]+) max=\1$/max=\1/; s/^(iter[0-9]+): ([0-9]+) sub-circuits, gates\/sub-circuit max=([0-9]+)$/  \1: \2 piece(s) of \3 gate(s)/; s/^(iter[0-9]+): ([0-9]+) sub-circuits, gates\/sub-circuit min=([0-9]+) max=([0-9]+)/  \1: \2 pieces of \3 to \4 gates/'
pause

step "2/4  Lock it: replace 2 sub-circuits with LUTs"
say "Each chosen piece becomes a LUT: a tree of multiplexers whose select lines are the"
say "piece's inputs and whose leaves are key bits. Without the key, the logic is unknown."
cmd evolute redact benchmarks/iscas/c17.bench --iter 1 --k 2
out=$("$PY" -m evolute redact benchmarks/iscas/c17.bench --iter 1 --k 2 --out "$TMP/c17_locked.bench" --key-out "$TMP/c17_key.txt")
bits=$(echo "$out" | sed -nE 's/.*key bits=([0-9]+).*/\1/p')
ok "2 sub-circuits locked, $bits key bits. Secret key: $(cat "$TMP/c17_key.txt")"
echo "$out" | grep -q 'equivalent=True' && ok "With the correct key the locked circuit behaves exactly like the original."
say "One LUT in the locked netlist (3 inputs G11, G7, G16 pick 1 of 8 key bits):"
grep -E '^(lut1_G23_m0_0|lut1_G23_m1_0|G23) ' "$TMP/c17_locked.bench" | sed 's/^/      /'
say "${D}      ... (7 multiplexers per LUT)${R}"
pause

step "3/4  Attack it: oracle-guided SAT attack"
say "The attacker has the locked netlist plus a working chip to query. The SAT solver"
say "keeps finding inputs that tell wrong keys apart, until only the right key is left."
attack "$TMP/c17_locked.bench" benchmarks/iscas/c17.bench
pause

step "4/4  Scale up: lock more of a bigger design (arbiter_s, ~900 gates)"
say "Paper's main claim: more LUTs make the SAT attack much harder."
declare -A T Q K
for k in 5 25; do
  echo; say "${B}$k LUTs${R}"
  out=$("$PY" -m evolute redact benchmarks/scaled/arbiter_s.aig --iter 1 --k $k --out "$TMP/a$k.bench")
  K[$k]=$(echo "$out" | sed -nE 's/.*key bits=([0-9]+).*/\1/p')
  say "locked $k sub-circuits, ${K[$k]} key bits"
  attack "$TMP/a$k.bench" benchmarks/scaled/arbiter_s.aig
  T[$k]=$SECS; Q[$k]=$DIPS
done
ratio=$("$PY" -c "print(round(${T[25]}/max(${T[5]},1e-3)))")
echo
echo "${B}${C}━━ Summary ━━${R}"
say "5 LUTs:  ${K[5]} key bits, ${Q[5]} queries, ${T[5]} s"
say "25 LUTs: ${K[25]} key bits, ${Q[25]} queries, ${T[25]} s   (≈${ratio}× longer)"
say "Attack effort grows with the number of LUTs, as the paper reports."
rm -rf "$TMP"
