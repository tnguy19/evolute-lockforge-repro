# Results (generated)

Produced by `scripts/run_all.sh` (complete logs in `results/logs/`, raw data in `results/*.json`).
Scaled designs: Yosys + ABC on Nangate45 area, 120 s SAT timeout. Full EPFL designs: Nangate45 unit-area model,
180 s SAT timeout. Four jobs ran in parallel on 4 vCPUs. "TO" means the attack did not finish within the timeout;
it does **not** mean the design is secure (the paper used 24 h). Interpretation: `docs/REPORT.md`.

![Fig. 6 analogue](fig6_arbiter_s.png)

## Summary

| benchmark | iter | timeout (s) | LUTs at first TO | a% LUT | a% LUT +key storage | ‖k‖ LUT | a% eFPGA (IO-bound / logic-bound) | eFPGA bitstream |
|---|---|---|---|---|---|---|---|---|
| sin_s | 1 | 120.0 | 25 | 22.37 | 75.65 | 472 | 1838.28 / 1044.87 | 7040 |
| sin_s | 2 | 120.0 | 25 | 71.66 | 326.31 | 2256 | 4089.93 / 1836.67 | 15552 |
| square_s | 1 | 120.0 | 30 | 53.99 | 213.34 | 744 | 7761.66 / 3486.31 | 15552 |
| square_s | 2 | 120.0 | 25 | 199.74 | 939.94 | 3456 | 13720.33 / 5410.54 | 27392 |
| log2_s | 1 | 120.0 | 60 | 581.77 | 1536.19 | 712 | 48559.25 / 21801.07 | 15552 |
| log2_s | 2 | 120.0 | 60 | 1073.59 | 3465.01 | 1784 | 33860.05 / 21800.0 | 10880 |
| multiplier_s | 1 | 120.0 | 30 | 103.8 | 400.87 | 680 | 15831.85 / 7111.18 | 15552 |
| multiplier_s | 2 | 120.0 | 25 | 242.16 | 1409.48 | 2672 | 21476.89 / 7106.25 | 21056 |
| arbiter_s | 1 | 120.0 | 60 | 351.46 | 927.42 | 1088 | 42837.9 / 13368.77 | 34560 |
| arbiter_s | 2 | 120.0 | 25 | 736.58 | 2049.44 | 2480 | 26027.32 / 8613.66 | 21056 |
| sin | 1 | 180.0 | 5 | 1.5 | 4.28 | 80 | 146.49 / 146.49 | 1856 |
| sin | 2 | 180.0 | 5 | 12.43 | 31.35 | 544 | 146.33 / 146.33 | 1856 |
| arbiter | 1 | 180.0 | 25 | 3.14 | 8.84 | 400 | 232.13 / 131.92 | 7040 |
| arbiter | 2 | 180.0 | 25 | 15.91 | 40.55 | 1728 | 516.3 / 231.71 | 15552 |
| square | 1 | 180.0 | 5 | 0.54 | 1.5 | 104 | 38.97 / 38.97 | 1856 |
| square | 2 | 180.0 | 5 | 2.17 | 5.58 | 368 | 38.93 / 38.93 | 1856 |
| multiplier | 1 | 180.0 | 25 | 1.02 | 2.98 | 304 | 104.94 / 59.63 | 7040 |
| multiplier | 2 | 180.0 | 5 | 1.34 | 3.4 | 320 | 27.13 / 27.13 | 1856 |
| log2 | 1 | 180.0 | 5 | 0.39 | 1.08 | 120 | 24.33 / 24.33 | 1856 |
| log2 | 2 | 180.0 | 5 | 2.94 | 7.38 | 768 | 24.29 / 24.29 | 1856 |

## SAT-time growth vs #LUTs (extrapolation to the paper's 24 h timeout)

| benchmark | iter | #broken points | quadratic fit | exponential fit | k for 24 h (quad) | k for 24 h (exp) |
|---|---|---|---|---|---|---|
| log2_s | 1 | 4 | 0.001351·k² (R²=0.94) | 0.127·e^(0.075k) (R²=0.92) | 7998 | 179 |
| log2_s | 2 | 4 | 0.01622·k² (R²=0.83) | 2.01·e^(0.0659k) (R²=0.85) | 2308 | 162 |
| arbiter_s | 1 | 4 | 0.04344·k² (R²=0.98) | 0.817·e^(0.126k) (R²=0.93) | 1410 | 92 |
| arbiter_s (Fig. 6 sweep, no stop) | 1 | 9 | 0.03642·k² (R²=0.99) | 1.52·e^(0.0925k) (R²=0.34) | 1540 | 118 |

## Detailed results

### sin_s  (inputs 12, outputs 13, logic gates 2858, base area 2356.494 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [2868, 1567, 823]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.53 | 2.28 | 8.66 | 72 | 42 | 6.68 | 30 | True | True |
| 1 | 25 LUTs | 22.37 | 15.37 | 75.65 | 472 | 377 | TO | 67 | - | True |
| 2 | 5 LUTs | 3.85 | 8.17 | 29.13 | 224 | 96 | 6.67 | 52 | True | True |
| 2 | 25 LUTs | 71.66 | 86.07 | 326.31 | 2256 | 1102 | TO | 30 | - | True |
| 1 | 1 eFPGA, same logic as 25 LUTs: 61 LUT4, grid 4x4 (logic-bound 3x3) | 1838.28 (logic-bound 1044.87) | - | (storage included) | 7040 (logic-bound 4032; attacked 1885) | - | TO | 13 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 109 LUT4, grid 6x6 (logic-bound 4x4) | 4089.93 (logic-bound 1836.67) | - | (storage included) | 15552 (logic-bound 7040; attacked 3337) | - | TO | 13 | - | True (bitstream ok: True) |

### square_s  (inputs 16, outputs 32, logic gates 1551, base area 1241.954 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [1561, 875, 464]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 10.02 | 7.84 | 37.44 | 128 | 82 | 67.85 | 30 | True | True |
| 1 | 25 LUTs | 45.64 | 38.69 | 181.0 | 632 | 414 | 94.78 | 57 | True | True |
| 1 | 30 LUTs | 53.99 | 45.47 | 213.34 | 744 | 470 | TO | 65 | - | True |
| 2 | 5 LUTs | 89.25 | 64.53 | 281.15 | 896 | 626 | 58.73 | 111 | True | True |
| 2 | 25 LUTs | 199.74 | 247.11 | 939.94 | 3456 | 1594 | TO | 31 | - | True |
| 1 | 1 eFPGA, same logic as 30 LUTs: 94 LUT4, grid 6x6 (logic-bound 4x4) | 7761.66 (logic-bound 3486.31) | - | (storage included) | 15552 (logic-bound 7040; attacked 2911) | - | TO | 11 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 133 LUT4, grid 8x8 (logic-bound 5x5) | 13720.33 (logic-bound 5410.54) | - | (storage included) | 27392 (logic-bound 10880; attacked 4060) | - | TO | 12 | - | True (bitstream ok: True) |

### log2_s  (inputs 24, outputs 15, logic gates 316, base area 198.436 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [335, 205, 108]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 59.38 | 32.67 | 198.79 | 104 | 84 | 0.18 | 36 | True | True |
| 1 | 25 LUTs | 209.52 | 94.56 | 638.47 | 320 | 261 | 0.86 | 86 | True | True |
| 1 | 30 LUTs | 216.49 | 105.38 | 699.06 | 360 | 287 | 1.39 | 111 | True | True |
| 1 | 35 LUTs | 244.1 | 116.42 | 780.29 | 400 | 317 | 1.51 | 115 | True | True |
| 1 | 60 LUTs | 581.77 | 208.89 | 1536.19 | 712 | 577 | TO | 44 | - | True |
| 2 | 5 LUTs | 222.52 | 103.51 | 608.58 | 288 | 223 | 2.74 | 167 | True | True |
| 2 | 25 LUTs | 409.92 | 224.41 | 1300.0 | 664 | 456 | 9.79 | 234 | True | True |
| 2 | 30 LUTs | 461.53 | 257.93 | 1491.02 | 768 | 528 | 18.41 | 299 | True | True |
| 2 | 35 LUTs | 526.68 | 300.62 | 1727.75 | 896 | 592 | 17.20 | 264 | True | True |
| 2 | 60 LUTs | 1073.59 | 609.74 | 3465.01 | 1784 | 1143 | TO | 269 | - | True |
| 1 | 1 eFPGA, same logic as 60 LUTs: 85 LUT4, grid 6x6 (logic-bound 4x4) | 48559.25 (logic-bound 21801.07) | - | (storage included) | 15552 (logic-bound 7040; attacked 2620) | - | TO | 21 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 60 LUTs: 92 LUT4, grid 5x5 (logic-bound 4x4) | 33860.05 (logic-bound 21800.0) | - | (storage included) | 10880 (logic-bound 7040; attacked 2756) | - | TO | 21 | - | True (bitstream ok: True) |

### multiplier_s  (inputs 20, outputs 20, logic gates 722, base area 608.874 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [722, 394, 207]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 16.51 | 18.04 | 75.93 | 136 | 86 | 0.45 | 26 | True | True |
| 1 | 25 LUTs | 89.21 | 76.49 | 344.34 | 584 | 410 | 15.40 | 64 | True | True |
| 1 | 30 LUTs | 103.8 | 88.82 | 400.87 | 680 | 482 | TO | 31 | - | True |
| 2 | 5 LUTs | 54.48 | 113.7 | 376.02 | 736 | 276 | 5.91 | 97 | True | True |
| 2 | 25 LUTs | 242.16 | 408.29 | 1409.48 | 2672 | 1065 | TO | 37 | - | True |
| 1 | 1 eFPGA, same logic as 30 LUTs: 88 LUT4, grid 6x6 (logic-bound 4x4) | 15831.85 (logic-bound 7111.18) | - | (storage included) | 15552 (logic-bound 7040; attacked 2719) | - | TO | 15 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 115 LUT4, grid 7x7 (logic-bound 4x4) | 21476.89 (logic-bound 7106.25) | - | (storage included) | 21056 (logic-bound 7040; attacked 3487) | - | TO | 17 | - | True (bitstream ok: True) |

### arbiter_s  (inputs 64, outputs 33, logic gates 893, base area 502.474 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [926, 493, 262]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 42.4 | 11.55 | 93.22 | 96 | 74 | 1.44 | 72 | True | True |
| 1 | 25 LUTs | 189.99 | 65.79 | 477.98 | 544 | 277 | 21.65 | 253 | True | True |
| 1 | 30 LUTs | 208.36 | 75.18 | 538.7 | 624 | 307 | 38.58 | 334 | True | True |
| 1 | 35 LUTs | 233.4 | 84.62 | 606.09 | 704 | 337 | 56.40 | 392 | True | True |
| 1 | 60 LUTs | 351.46 | 129.38 | 927.42 | 1088 | 456 | TO | 474 | - | True |
| 2 | 5 LUTs | 150.56 | 60.06 | 379.25 | 432 | 252 | 41.98 | 389 | True | True |
| 2 | 25 LUTs | 736.58 | 349.78 | 2049.44 | 2480 | 746 | TO | 331 | - | True |
| 1 | 1 eFPGA, same logic as 60 LUTs: 154 LUT4, grid 9x9 (logic-bound 5x5) | 42837.9 (logic-bound 13368.77) | - | (storage included) | 34560 (logic-bound 10880; attacked 4720) | - | TO | 41 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 102 LUT4, grid 7x7 (logic-bound 4x4) | 26027.32 (logic-bound 8613.66) | - | (storage included) | 21056 (logic-bound 7040; attacked 3123) | - | TO | 30 | - | True (bitstream ok: True) |

### sin  (inputs 24, outputs 25, logic gates 5416, base area 7648.032 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [5428, 2978, 1574]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 1.5 | 1.5 | 4.28 | 80 | 52 | TO | 21 | - | True |
| 2 | 5 LUTs | 12.43 | 12.43 | 31.35 | 544 | 296 | TO | 64 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 10 LUT4, grid 2x2 (logic-bound 2x2) | 146.49 (logic-bound 146.49) | - | (storage included) | 1856 (logic-bound 1856; attacked 310) | - | TO | 72 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 20 LUT4, grid 2x2 (logic-bound 2x2) | 146.33 (logic-bound 146.33) | - | (storage included) | 1856 (logic-bound 1856; attacked 617) | - | TO | 23 | - | True (bitstream ok: True) |

### arbiter  (inputs 256, outputs 129, logic gates 11839, base area 18657.772 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [12095, 6060, 3077]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.63 | 0.63 | 1.77 | 80 | 80 | 10.07 | 70 | True | True |
| 1 | 25 LUTs | 3.14 | 3.14 | 8.84 | 400 | 400 | TO | 226 | - | True |
| 2 | 5 LUTs | 2.93 | 2.93 | 7.49 | 320 | 288 | 143.67 | 249 | True | True |
| 2 | 25 LUTs | 15.91 | 15.91 | 40.55 | 1728 | 1472 | TO | 214 | - | True |
| 1 | 1 eFPGA, same logic as 25 LUTs: 61 LUT4, grid 4x4 (logic-bound 3x3) | 232.13 (logic-bound 131.92) | - | (storage included) | 7040 (logic-bound 4032; attacked 1858) | - | TO | 31 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 76 LUT4, grid 6x6 (logic-bound 4x4) | 516.3 (logic-bound 231.71) | - | (storage included) | 15552 (logic-bound 7040; attacked 2296) | - | TO | 38 | - | True (bitstream ok: True) |

### square  (inputs 64, outputs 128, logic gates 18485, base area 28753.536 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [18488, 10153, 5437]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.54 | 0.54 | 1.5 | 104 | 104 | TO | 24 | - | True |
| 2 | 5 LUTs | 2.17 | 2.17 | 5.58 | 368 | 368 | TO | 72 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 13 LUT4, grid 2x2 (logic-bound 2x2) | 38.97 (logic-bound 38.97) | - | (storage included) | 1856 (logic-bound 1856; attacked 403) | - | TO | 40 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 19 LUT4, grid 2x2 (logic-bound 2x2) | 38.93 (logic-bound 38.93) | - | (storage included) | 1856 (logic-bound 1856; attacked 589) | - | TO | 26 | - | True (bitstream ok: True) |

### multiplier  (inputs 128, outputs 128, logic gates 27062, base area 41265.112 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [27187, 14793, 7550]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.28 | 0.28 | 0.79 | 80 | 44 | 110.43 | 12 | True | True |
| 1 | 25 LUTs | 1.02 | 1.02 | 2.98 | 304 | 156 | TO | 21 | - | True |
| 2 | 5 LUTs | 1.34 | 1.34 | 3.4 | 320 | 200 | TO | 45 | - | True |
| 1 | 1 eFPGA, same logic as 25 LUTs: 38 LUT4, grid 4x4 (logic-bound 3x3) | 104.94 (logic-bound 59.63) | - | (storage included) | 7040 (logic-bound 4032; attacked 1178) | - | TO | 17 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 10 LUT4, grid 2x2 (logic-bound 2x2) | 27.13 (logic-bound 27.13) | - | (storage included) | 1856 (logic-bound 1856; attacked 310) | - | TO | 35 | - | True (bitstream ok: True) |

### log2  (inputs 32, outputs 32, logic gates 32060, base area 46046.728 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [32092, 17622, 9091]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.39 | 0.39 | 1.08 | 120 | 90 | TO | 18 | - | True |
| 2 | 5 LUTs | 2.94 | 2.94 | 7.38 | 768 | 424 | TO | 63 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 19 LUT4, grid 2x2 (logic-bound 2x2) | 24.33 (logic-bound 24.33) | - | (storage included) | 1856 (logic-bound 1856; attacked 577) | - | TO | 19 | - | True (bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 28 LUT4, grid 2x2 (logic-bound 2x2) | 24.29 (logic-bound 24.29) | - | (storage included) | 1856 (logic-bound 1856; attacked 856) | - | TO | 15 | - | True (bitstream ok: True) |

## Selection ablation (iter1, k=25, 120 s)

| benchmark | strategy | seed | ‖k‖ | adjacent pairs | SAT | t (s) | DIPs | a% (unit) |
|---|---|---|---|---|---|---|---|---|
| multiplier_s | rocgc | 0 | 584 | 0 | broken | 12.311 | 64 | 76.49 |
| multiplier_s | score | 0 | 632 | 14 | timeout | 120.028 | 49 | 83.36 |
| multiplier_s | random | 1 | 432 | 4 | broken | 55.6 | 50 | 54.81 |
| multiplier_s | random | 2 | 424 | 4 | broken | 4.631 | 45 | 53.66 |
| multiplier_s | random | 3 | 464 | 2 | broken | 3.333 | 50 | 59.34 |
| arbiter_s | rocgc | 0 | 544 | 0 | broken | 15.24 | 253 | 65.79 |
| arbiter_s | score | 0 | 536 | 20 | broken | 89.267 | 553 | 65.08 |
| arbiter_s | random | 1 | 360 | 2 | broken | 6.589 | 183 | 42.16 |
| arbiter_s | random | 2 | 320 | 4 | broken | 3.46 | 160 | 36.75 |
| arbiter_s | random | 3 | 336 | 4 | broken | 5.152 | 199 | 38.78 |
| square_s | rocgc | 0 | 632 | 0 | broken | 82.086 | 57 | 38.69 |
| square_s | score | 0 | 664 | 9 | timeout | 121.971 | 75 | 40.81 |
| square_s | random | 1 | 440 | 1 | broken | 43.815 | 46 | 25.97 |
| square_s | random | 2 | 448 | 2 | broken | 100.054 | 49 | 26.54 |
| square_s | random | 3 | 416 | 0 | broken | 42.926 | 47 | 24.46 |
