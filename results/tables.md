## Summary

| benchmark | iter | area back-end | timeout (s) | LUTs at first TO | gates redacted | a% LUT | a% LUT (unit) | a% LUT +key storage | ‖k‖ LUT (redundant outputs) | a% eFPGA (IO-bound / logic-bound, storage incl.) | eFPGA bitstream |
|---|---|---|---|---|---|---|---|---|---|---|---|
| sin_s | 1 | yosys | 120.0 | 25 | 92 | 22.37 | 15.37 | 75.65 | 472 (18) | 1838.28 / 1044.87 | 7040 |
| sin_s | 2 | yosys | 120.0 | 25 | 173 | 71.66 | 86.07 | 326.31 | 2256 (23) | 4089.93 / 1836.67 | 15552 |
| square_s | 1 | yosys | 120.0 | 30 | 120 | 53.99 | 45.47 | 213.34 | 744 (35) | 7761.66 / 3486.31 | 15552 |
| square_s | 2 | yosys | 120.0 | 25 | 200 | 199.74 | 247.11 | 939.94 | 3456 (17) | 13720.33 / 5410.54 | 27392 |
| log2_s | 1 | yosys | 120.0 | 60 | 227 | 581.77 | 208.89 | 1536.19 | 712 (22) | 48559.12 / 21800.94 | 15552 |
| log2_s | 2 | yosys | 120.0 | 60 | 332 | 1073.59 | 609.74 | 3465.01 | 1784 (16) | 33859.38 / 21799.33 | 10880 |
| multiplier_s | 1 | yosys | 120.0 | 30 | 120 | 103.8 | 88.82 | 400.87 | 680 (25) | 15831.85 / 7111.18 | 15552 |
| multiplier_s | 2 | yosys | 120.0 | 25 | 197 | 242.16 | 408.29 | 1409.48 | 2672 (7) | 21476.89 / 7106.25 | 21056 |
| arbiter_s | 1 | yosys | 120.0 | 90 | 315 | 462.15 | 167.62 | 1220.22 | 1432 (37) | 75867.18 / 13357.07 | 61056 |
| arbiter_s | 2 | yosys | 120.0 | 25 | 157 | 736.58 | 349.78 | 2049.44 | 2480 (11) | 26027.32 / 8613.66 | 21056 |
| sin | 1 | unit | 180.0 | 5 | 19 | 1.5 | 1.5 | 4.28 | 80 (4) | 146.49 / 146.49 | 1856 |
| sin | 2 | unit | 180.0 | 5 | 31 | 12.43 | 12.43 | 31.35 | 544 (3) | 146.33 / 146.33 | 1856 |
| arbiter | 1 | unit | 180.0 | 60 | 213 | 6.67 | 6.67 | 19.1 | 872 (21) | 1153.44 / 231.54 | 34560 |
| arbiter | 2 | unit | 180.0 | 25 | 173 | 15.91 | 15.91 | 40.55 | 1728 (0) | 516.3 / 231.71 | 15552 |
| square | 1 | unit | 180.0 | 5 | 18 | 0.54 | 0.54 | 1.5 | 104 (3) | 38.97 / 38.97 | 1856 |
| square | 2 | unit | 180.0 | 5 | 31 | 2.17 | 2.17 | 5.58 | 368 (3) | 38.93 / 38.93 | 1856 |
| multiplier | 1 | unit | 180.0 | 25 | 91 | 1.02 | 1.02 | 2.98 | 304 (13) | 104.94 / 59.63 | 7040 |
| multiplier | 2 | unit | 180.0 | 5 | 25 | 1.34 | 1.34 | 3.4 | 320 (0) | 27.13 / 27.13 | 1856 |
| log2 | 1 | unit | 180.0 | 5 | 20 | 0.39 | 0.39 | 1.08 | 120 (5) | 24.33 / 24.33 | 1856 |
| log2 | 2 | unit | 180.0 | 5 | 40 | 2.94 | 2.94 | 7.38 | 768 (5) | 24.29 / 24.29 | 1856 |

## SAT-time growth vs #LUTs (in-range fits)

| benchmark | iter | #broken points | k range | #TO points (censored, excluded) | power law t∝k^p (log-log R²) | exponential t∝e^(bk) (log R²) |
|---|---|---|---|---|---|---|
| log2_s | 1 | 4 | 5–35 | 1 | p = 1.19 (R²=0.97) | b = 0.0829/LUT (R²=1.00) |
| log2_s | 2 | 4 | 5–35 | 1 | p = 1.56 (R²=0.98) | b = 0.107/LUT (R²=0.97) |
| arbiter_s | 1 | 5 | 5–60 | 1 | p = 1.65 (R²=0.95) | b = 0.0788/LUT (R²=0.97) |
| arbiter_s | 1 | 11 | 5–75 | 1 | p = 2.04 (R²=0.96) | b = 0.0752/LUT (R²=0.93) |

Descriptive fits over the solved points only; not extrapolated beyond the measured k range.

## Detailed results

### sin_s  (inputs 12, outputs 13, logic gates 2858, base area 2356.494 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [2868, 1567, 823]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.53 | 2.28 | 8.66 | 72 | 42 | 5.50 | 26 | True | True |
| 1 | 25 LUTs | 22.37 | 15.37 | 75.65 | 472 | 377 | TO | 107 | - | True |
| 2 | 5 LUTs | 3.85 | 8.17 | 29.13 | 224 | 96 | 6.63 | 48 | True | True |
| 2 | 25 LUTs | 71.66 | 86.07 | 326.31 | 2256 | 1102 | TO | 33 | - | True |
| 1 | 1 eFPGA, same logic as 25 LUTs: 61 LUT4, grid 4x4 (logic-bound 3x3) | 1838.28 (logic-bound 1044.87) | - | (storage included) | 7040 (logic-bound 4032; attacked 1885) | - | TO | 13 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 109 LUT4, grid 6x6 (logic-bound 4x4) | 4089.93 (logic-bound 1836.67) | - | (storage included) | 15552 (logic-bound 7040; attacked 3337) | - | TO | 12 | - | True (programmed from bitstream ok: True) |

### square_s  (inputs 16, outputs 32, logic gates 1551, base area 1241.954 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [1561, 875, 464]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 10.02 | 7.84 | 37.44 | 128 | 82 | 72.83 | 30 | True | True |
| 1 | 25 LUTs | 45.64 | 38.69 | 181.0 | 632 | 414 | 90.11 | 56 | True | True |
| 1 | 30 LUTs | 53.99 | 45.47 | 213.34 | 744 | 470 | TO | 60 | - | True |
| 2 | 5 LUTs | 89.25 | 64.53 | 281.15 | 896 | 626 | 62.65 | 110 | True | True |
| 2 | 25 LUTs | 199.74 | 247.11 | 939.94 | 3456 | 1594 | TO | 31 | - | True |
| 1 | 1 eFPGA, same logic as 30 LUTs: 94 LUT4, grid 6x6 (logic-bound 4x4) | 7761.66 (logic-bound 3486.31) | - | (storage included) | 15552 (logic-bound 7040; attacked 2911) | - | TO | 12 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 133 LUT4, grid 8x8 (logic-bound 5x5) | 13720.33 (logic-bound 5410.54) | - | (storage included) | 27392 (logic-bound 10880; attacked 4060) | - | TO | 13 | - | True (programmed from bitstream ok: True) |

### log2_s  (inputs 24, outputs 15, logic gates 316, base area 198.436 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [335, 205, 108]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 59.38 | 32.67 | 198.79 | 104 | 84 | 0.10 | 36 | True | True |
| 1 | 25 LUTs | 209.52 | 94.56 | 638.47 | 320 | 261 | 0.56 | 92 | True | True |
| 1 | 30 LUTs | 216.49 | 105.38 | 699.06 | 360 | 287 | 0.76 | 98 | True | True |
| 1 | 35 LUTs | 244.1 | 116.42 | 780.29 | 400 | 317 | 1.31 | 132 | True | True |
| 1 | 60 LUTs | 581.77 | 208.89 | 1536.19 | 712 | 577 | TO | 44 | - | True |
| 2 | 5 LUTs | 222.52 | 103.51 | 608.58 | 288 | 223 | 0.56 | 155 | True | True |
| 2 | 25 LUTs | 409.92 | 224.41 | 1300.0 | 664 | 456 | 7.29 | 261 | True | True |
| 2 | 30 LUTs | 461.53 | 257.93 | 1491.02 | 768 | 528 | 6.88 | 252 | True | True |
| 2 | 35 LUTs | 526.68 | 300.62 | 1727.75 | 896 | 592 | 14.45 | 271 | True | True |
| 2 | 60 LUTs | 1073.59 | 609.74 | 3465.01 | 1784 | 1143 | TO | 289 | - | True |
| 1 | 1 eFPGA, same logic as 60 LUTs: 85 LUT4, grid 6x6 (logic-bound 4x4) | 48559.12 (logic-bound 21800.94) | - | (storage included) | 15552 (logic-bound 7040; attacked 2620) | - | TO | 21 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 60 LUTs: 92 LUT4, grid 5x5 (logic-bound 4x4) | 33859.38 (logic-bound 21799.33) | - | (storage included) | 10880 (logic-bound 7040; attacked 2756) | - | TO | 23 | - | True (programmed from bitstream ok: True) |

### multiplier_s  (inputs 20, outputs 20, logic gates 722, base area 608.874 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [722, 394, 207]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 16.51 | 18.04 | 75.93 | 136 | 86 | 0.31 | 33 | True | True |
| 1 | 25 LUTs | 89.21 | 76.49 | 344.34 | 584 | 410 | 15.59 | 60 | True | True |
| 1 | 30 LUTs | 103.8 | 88.82 | 400.87 | 680 | 482 | TO | 36 | - | True |
| 2 | 5 LUTs | 54.48 | 113.7 | 376.02 | 736 | 276 | 3.37 | 100 | True | True |
| 2 | 25 LUTs | 242.16 | 408.29 | 1409.48 | 2672 | 1065 | TO | 38 | - | True |
| 1 | 1 eFPGA, same logic as 30 LUTs: 88 LUT4, grid 6x6 (logic-bound 4x4) | 15831.85 (logic-bound 7111.18) | - | (storage included) | 15552 (logic-bound 7040; attacked 2719) | - | TO | 16 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 115 LUT4, grid 7x7 (logic-bound 4x4) | 21476.89 (logic-bound 7106.25) | - | (storage included) | 21056 (logic-bound 7040; attacked 3487) | - | TO | 15 | - | True (programmed from bitstream ok: True) |

### arbiter_s  (inputs 64, outputs 33, logic gates 893, base area 502.474 um^2 [yosys], SAT timeout 120.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [926, 493, 262]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 42.4 | 11.55 | 93.22 | 96 | 74 | 0.71 | 68 | True | True |
| 1 | 25 LUTs | 189.99 | 65.79 | 477.98 | 544 | 277 | 5.22 | 273 | True | True |
| 1 | 30 LUTs | 208.36 | 75.18 | 538.7 | 624 | 307 | 8.28 | 320 | True | True |
| 1 | 35 LUTs | 233.4 | 84.62 | 606.09 | 704 | 337 | 14.10 | 387 | True | True |
| 1 | 60 LUTs | 351.46 | 129.38 | 927.42 | 1088 | 456 | 54.86 | 565 | True | True |
| 1 | 90 LUTs | 462.15 | 167.62 | 1220.22 | 1432 | 570 | TO | 629 | - | True |
| 2 | 5 LUTs | 150.56 | 60.06 | 379.25 | 432 | 252 | 5.90 | 385 | True | True |
| 2 | 25 LUTs | 736.58 | 349.78 | 2049.44 | 2480 | 746 | TO | 530 | - | True |
| 1 | 1 eFPGA, same logic as 90 LUTs: 197 LUT4, grid 12x12 (logic-bound 5x5) | 75867.18 (logic-bound 13357.07) | - | (storage included) | 61056 (logic-bound 10880; attacked 6053) | - | TO | 39 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 102 LUT4, grid 7x7 (logic-bound 4x4) | 26027.32 (logic-bound 8613.66) | - | (storage included) | 21056 (logic-bound 7040; attacked 3123) | - | TO | 31 | - | True (programmed from bitstream ok: True) |

### sin  (inputs 24, outputs 25, logic gates 5416, base area 7648.032 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [5428, 2978, 1574]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 1.5 | 1.5 | 4.28 | 80 | 52 | TO | 19 | - | True |
| 2 | 5 LUTs | 12.43 | 12.43 | 31.35 | 544 | 296 | TO | 61 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 10 LUT4, grid 2x2 (logic-bound 2x2) | 146.49 (logic-bound 146.49) | - | (storage included) | 1856 (logic-bound 1856; attacked 310) | - | TO | 71 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 20 LUT4, grid 2x2 (logic-bound 2x2) | 146.33 (logic-bound 146.33) | - | (storage included) | 1856 (logic-bound 1856; attacked 617) | - | TO | 22 | - | True (programmed from bitstream ok: True) |

### arbiter  (inputs 256, outputs 129, logic gates 11839, base area 18657.772 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [12095, 6060, 3077]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.63 | 0.63 | 1.77 | 80 | 80 | 3.60 | 58 | True | True |
| 1 | 25 LUTs | 3.14 | 3.14 | 8.84 | 400 | 400 | 40.72 | 348 | True | True |
| 1 | 60 LUTs | 6.67 | 6.67 | 19.1 | 872 | 872 | TO | 771 | - | True |
| 2 | 5 LUTs | 2.93 | 2.93 | 7.49 | 320 | 288 | 19.14 | 255 | True | True |
| 2 | 25 LUTs | 15.91 | 15.91 | 40.55 | 1728 | 1472 | TO | 1083 | - | True |
| 1 | 1 eFPGA, same logic as 60 LUTs: 120 LUT4, grid 9x9 (logic-bound 4x4) | 1153.44 (logic-bound 231.54) | - | (storage included) | 34560 (logic-bound 7040; attacked 3687) | - | TO | 25 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 25 LUTs: 76 LUT4, grid 6x6 (logic-bound 4x4) | 516.3 (logic-bound 231.71) | - | (storage included) | 15552 (logic-bound 7040; attacked 2296) | - | TO | 40 | - | True (programmed from bitstream ok: True) |

### square  (inputs 64, outputs 128, logic gates 18485, base area 28753.536 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [18488, 10153, 5437]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.54 | 0.54 | 1.5 | 104 | 104 | TO | 26 | - | True |
| 2 | 5 LUTs | 2.17 | 2.17 | 5.58 | 368 | 368 | TO | 76 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 13 LUT4, grid 2x2 (logic-bound 2x2) | 38.97 (logic-bound 38.97) | - | (storage included) | 1856 (logic-bound 1856; attacked 403) | - | TO | 44 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 19 LUT4, grid 2x2 (logic-bound 2x2) | 38.93 (logic-bound 38.93) | - | (storage included) | 1856 (logic-bound 1856; attacked 589) | - | TO | 28 | - | True (programmed from bitstream ok: True) |

### multiplier  (inputs 128, outputs 128, logic gates 27062, base area 41265.112 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [27187, 14793, 7550]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.28 | 0.28 | 0.79 | 80 | 44 | 150.76 | 13 | True | True |
| 1 | 25 LUTs | 1.02 | 1.02 | 2.98 | 304 | 156 | TO | 23 | - | True |
| 2 | 5 LUTs | 1.34 | 1.34 | 3.4 | 320 | 200 | TO | 57 | - | True |
| 1 | 1 eFPGA, same logic as 25 LUTs: 38 LUT4, grid 4x4 (logic-bound 3x3) | 104.94 (logic-bound 59.63) | - | (storage included) | 7040 (logic-bound 4032; attacked 1178) | - | TO | 19 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 10 LUT4, grid 2x2 (logic-bound 2x2) | 27.13 (logic-bound 27.13) | - | (storage included) | 1856 (logic-bound 1856; attacked 310) | - | TO | 39 | - | True (programmed from bitstream ok: True) |

### log2  (inputs 32, outputs 32, logic gates 32060, base area 46046.728 um^2 [unit], SAT timeout 180.0 s)

sub-circuits per iteration (iter0, iter1, iter2): [32092, 17622, 9091]

| iter | redact | a% | a% (unit model) | a% (+key storage) | ‖k‖ | ‖k‖ addressable ≥ | t (s) | DIPs | recovered key verified | correct-key equiv |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 LUTs | 0.39 | 0.39 | 1.08 | 120 | 90 | TO | 16 | - | True |
| 2 | 5 LUTs | 2.94 | 2.94 | 7.38 | 768 | 424 | TO | 66 | - | True |
| 1 | 1 eFPGA, same logic as 5 LUTs: 19 LUT4, grid 2x2 (logic-bound 2x2) | 24.33 (logic-bound 24.33) | - | (storage included) | 1856 (logic-bound 1856; attacked 577) | - | TO | 19 | - | True (programmed from bitstream ok: True) |
| 2 | 1 eFPGA, same logic as 5 LUTs: 28 LUT4, grid 2x2 (logic-bound 2x2) | 24.29 (logic-bound 24.29) | - | (storage included) | 1856 (logic-bound 1856; attacked 856) | - | TO | 14 | - | True (programmed from bitstream ok: True) |

## Selection ablation (RoCGC vs score-only vs random)

Equal key budget of 512 bits per strategy, iter1, 120.0 s timeout, run alone (serially). rocgc/score are deterministic and were attacked twice; random uses one run per seed.

| benchmark | strategy | runs | k | ‖k‖ | adjacent pairs | broken / runs | t (s) per run | DIPs per run |
|---|---|---|---|---|---|---|---|---|
| multiplier_s | rocgc | 2 | 21 | 520 | 0 | 2/2 | 5.21/4.56 | 57/57 |
| multiplier_s | score | 2 | 20 | 512 | 11 | 2/2 | 3.75/3.60 | 64/64 |
| multiplier_s | random | 4 | 30/27/29 | 520/512 | 6/5/3/9 | 3/4 | TO/24.87/3.85/5.28 | 29/49/52/75 |
| arbiter_s | rocgc | 2 | 23 | 512 | 0 | 2/2 | 4.92/4.68 | 251/251 |
| arbiter_s | score | 2 | 24 | 520 | 19 | 2/2 | 28.20/26.33 | 463/463 |
| arbiter_s | random | 4 | 38/39/40/35 | 512/520 | 8/6 | 4/4 | 5.16/5.56/3.75/5.09 | 256/370/255/268 |
| square_s | rocgc | 2 | 20 | 512 | 0 | 2/2 | 118.67/113.18 | 62/62 |
| square_s | score | 2 | 20 | 520 | 6 | 0/2 | TO/TO | 67/67 |
| square_s | random | 4 | 29/28/30/27 | 520/512 | 1/2/6 | 2/4 | 61.51/TO/76.34/TO | 45/51/53/54 |
