"""Command line entry point.

  python -m evolute redact  BENCH --iter 1 --k 25 --out locked.bench
  python -m evolute split   BENCH --iters 3
  python -m evolute attack  LOCKED.bench ORACLE --timeout 60
  python -m evolute table2  BENCH [BENCH ...] --timeout 120 --out results/run.json
"""
import argparse
import json
import sys
from pathlib import Path

from . import backends
from .io import write_bench, write_verilog
from .lut import redact
from .pipeline import Config, run_benchmark
from .sat_attack import check_key, oracle_from_circuit, sat_attack
from .selection import select
from .splitter import split


def main(argv=None):
    ap = argparse.ArgumentParser(prog="evolute")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("split"); s.add_argument("bench"); s.add_argument("--iters", type=int, default=3)
    r = sp.add_parser("redact"); r.add_argument("bench"); r.add_argument("--iter", type=int, default=1)
    r.add_argument("--k", type=int, default=25); r.add_argument("--w-ckt", type=float, default=0.5)
    r.add_argument("--max-inputs", type=int, default=8); r.add_argument("--strategy", default="rocgc")
    r.add_argument("--out", required=True); r.add_argument("--key-out")
    r.add_argument("--fold-outputs", action="store_true", help="BUF/NOT for outputs with a duplicate table")
    a = sp.add_parser("attack"); a.add_argument("locked"); a.add_argument("oracle")
    a.add_argument("--timeout", type=float, default=60)
    t = sp.add_parser("table2"); t.add_argument("bench", nargs="+")
    t.add_argument("--iters", type=int, nargs="+", default=[1, 2])
    t.add_argument("--ks", type=int, nargs="+", default=[5, 25, 30, 35, 60, 90, 150])
    t.add_argument("--timeout", type=float, default=60); t.add_argument("--area", default="yosys")
    t.add_argument("--efpga", default="python"); t.add_argument("--attack", default="pysat")
    t.add_argument("--strategy", default="rocgc"); t.add_argument("--max-inputs", type=int, default=8)
    t.add_argument("--w-ckt", type=float, default=0.5); t.add_argument("--no-stop", action="store_true")
    t.add_argument("--fold-outputs", action="store_true")
    t.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    if args.cmd == "split":
        c = backends.load_benchmark(args.bench)
        for p in split(c, args.iters):
            sizes = [s.size for s in p.subs.values()]
            print(f"iter{p.iteration}: {len(p)} sub-circuits, gates/sub-circuit min={min(sizes)} max={max(sizes)}")
    elif args.cmd == "redact":
        c = backends.load_benchmark(args.bench)
        parts = split(c, args.iter)
        if args.iter >= len(parts):
            ap.error(f"--iter {args.iter}: the splitter stops at iter{len(parts) - 1} for this circuit")
        sel = select(c, parts[args.iter], args.k, w_ckt=args.w_ckt, max_inputs=args.max_inputs,
                     strategy=args.strategy)
        red = redact(c, parts[args.iter], sel.sids, fold_outputs=args.fold_outputs)
        (write_verilog if args.out.endswith(".v") else write_bench)(red.circuit, args.out)
        key = "".join(str(red.key[k]) for k in red.circuit.key_inputs)
        Path(args.key_out or args.out + ".key").write_text(key + "\n")
        print(f"redacted {len(sel.sids)} sub-circuits, key bits={red.key_bits}, "
              f"correct key equivalent={check_key(red.circuit, red.key, c)}")
    elif args.cmd == "attack":
        L = backends.load_benchmark(args.locked)
        O = backends.load_benchmark(args.oracle)
        res = sat_attack(L, oracle_from_circuit(O), timeout=args.timeout, verify_with=O)
        print(json.dumps(res.as_dict()))
    elif args.cmd == "table2":
        cfg = Config(fold_outputs=args.fold_outputs, iterations=args.iters, ks=args.ks, timeout=args.timeout, area=args.area, efpga=args.efpga,
                     attack=args.attack, strategy=args.strategy, max_inputs=args.max_inputs, w_ckt=args.w_ckt,
                     stop_at_timeout=not args.no_stop)
        out = []
        for b in args.bench:
            out.append(run_benchmark(Path(b).stem, backends.load_benchmark(b), cfg,
                                     log=lambda m: print(m, flush=True)))
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
