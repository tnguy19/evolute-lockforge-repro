#!/usr/bin/env bash
# Live demo of the EvoLUTe reproduction: paper overview, 4 live steps, then a scorecard
# of what was reproduced (about 7 s of compute; press Enter to step through).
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

claim() { echo "  ${Y}Paper claim: $*${R}"; }

echo "${B}${C}━━ The paper: EvoLUTe (DATE 2023) ━━${R}"
say "${B}Problem:${R} chips are made by untrusted foundries that could copy or tamper with the design."
say "${B}Idea:${R} redaction. Cut the netlist into small sub-circuits, pick some, and replace each one"
say "with a look-up table (LUT). The LUT contents are the secret key, loaded only after fabrication."
say "${B}Threat:${R} the oracle-guided SAT attack, which uses a working chip to solve for the key."
say "${B}Claims:${R}"
say "  1. SAT attack time grows fast (quadratic to exponential) with the number of LUTs"
say "  2. Coarser sub-circuits reach the attack timeout with fewer LUTs, but cost a longer key and more area"
say "  3. Key length depends on granularity (coarser = many more key bits per LUT)"
say "  4. LUT redaction costs 1-2 orders of magnitude less area than an eFPGA (100-350 %)"
say "  5. With few LUTs, area overhead can even be negative"
say "  6. RoCGC picks LUTs that don't touch, so the attacker must face each one alone"
say "  7. Absolute attack times: hours, up to a 24 h budget"
say "${D}No public code exists: everything below was rebuilt from the paper text.${R}"
pause

step "1/4  Split the circuit into sub-circuits"
say "${D}Paper step: the graph-based splitter (Alg. 1), shown in the paper on c17 (Fig. 5).${R}"
say "c17 is a tiny 6-gate benchmark circuit. The splitter starts with one gate per"
say "sub-circuit and merges neighbours at each iteration, so pieces get coarser."
cmd evolute split benchmarks/iscas/c17.bench
"$PY" -m evolute split benchmarks/iscas/c17.bench | sed -E 's/min=([0-9]+) max=\1$/max=\1/; s/^(iter[0-9]+): ([0-9]+) sub-circuits, gates\/sub-circuit max=([0-9]+)$/  \1: \2 piece(s) of \3 gate(s)/; s/^(iter[0-9]+): ([0-9]+) sub-circuits, gates\/sub-circuit min=([0-9]+) max=([0-9]+)/  \1: \2 pieces of \3 to \4 gates/'
pause

step "2/4  Lock it: replace 2 sub-circuits with LUTs"
say "${D}Paper step: cone-to-LUT redaction, key length = sum of m·2^n per LUT.${R}"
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
say "${D}Paper step: the attack used for every result in the paper (Subramanyan et al.).${R}"
say "The attacker has the locked netlist plus a working chip to query. The SAT solver"
say "keeps finding inputs that tell wrong keys apart, until only the right key is left."
attack "$TMP/c17_locked.bench" benchmarks/iscas/c17.bench
pause

step "4/4  Scale up: lock more of a bigger design (arbiter_s, ~900 gates)"
claim "1. more LUTs make the SAT attack much harder (Fig. 6)"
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
pause

step "Scorecard: what we checked against the paper (full runs in results/RESULTS.md)"
echo "  ${G}REPRODUCED${R}"
say "  1. Attack time grows with #LUTs: arbiter_s 0.47 s at 5 LUTs, 72 s at 75, timeout at 90."
say "     Power-law fit p ≈ 2, the quadratic end of the paper's range (within the measured range)."
say "  2. Coarser cuts time out sooner: arbiter_s at 25 LUTs instead of 90 (ties where both hit"
say "     the timeout at the first point), always with a longer key and more area."
say "  3. Key length vs granularity: at 5 LUTs coarser keys are 3.5-7x longer (log2: 120 -> 768 bits)."
say "  4. Area vs eFPGA: full EPFL 0.4-6.7 % for LUTs vs 24-1153 % for an eFPGA with the same logic."
echo "  ${Y}NOT REPRODUCED${R}"
say "  5. Negative area: ours is small but positive (0.28 % at best). We split gate-level AIG"
say "     netlists where cones are tiny; the paper split RTL, so a LUT never got smaller than its cone."
say "  6. RoCGC: its picks never touch, but at an equal key size they were never the hardest to"
say "     attack. Picks that touch resisted longer (arbiter_s: about 5.6x the time)."
echo "  ${D}NOT COMPARABLE${R}"
say "  7. Absolute hours: our timeouts are 2-3 min on 4 CPUs, not 24 h on 32 cores."
say "     A timeout here means \"resisted at least T seconds\", not \"secure\"."
echo
say "${D}How it was built: LockForge. A coder LLM with the paper wrote the code; a judge LLM that never"
say "saw the paper scored it 8 -> 9 -> 10/10 over three rounds, with 10/10 on a T/F exam each time.${R}"
rm -rf "$TMP"
