# Full 200-Question Ablation Summary

All rows are regenerated from complete immutable JSONL traces and their summaries.

## Overall results

| Ablation | Variant | Accuracy | Input tokens | Output tokens | Total tokens | Generations |
|---|---|---:|---:|---:|---:|---:|
| Proposed vs no_verifier | proposed | 162/200 (81.0%) | 765819 | 481769 | 1247588 | 784 |
| Proposed vs no_verifier | no_verifier | 157/200 (78.5%) | 268196 | 383947 | 652143 | 497 |
| Selective Collaboration vs always_debate | proposed | 160/200 (80.0%) | 759089 | 484311 | 1243400 | 778 |
| Selective Collaboration vs always_debate | always_debate | 159/200 (79.5%) | 940462 | 507529 | 1447991 | 878 |
| different_solver_prompt vs same_solver_prompt | different_solver_prompt | 159/200 (79.5%) | 766184 | 485651 | 1251835 | 781 |
| different_solver_prompt vs same_solver_prompt | same_solver_prompt | 162/200 (81.0%) | 688516 | 438251 | 1126767 | 750 |

## Accuracy by level

| Ablation | Variant | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 |
|---|---|---:|---:|---:|---:|---:|
| Proposed vs no_verifier | proposed | 36/40 (90.0%) | 38/40 (95.0%) | 37/40 (92.5%) | 31/40 (77.5%) | 20/40 (50.0%) |
| Proposed vs no_verifier | no_verifier | 36/40 (90.0%) | 36/40 (90.0%) | 36/40 (90.0%) | 29/40 (72.5%) | 20/40 (50.0%) |
| Selective Collaboration vs always_debate | proposed | 36/40 (90.0%) | 35/40 (87.5%) | 37/40 (92.5%) | 31/40 (77.5%) | 21/40 (52.5%) |
| Selective Collaboration vs always_debate | always_debate | 35/40 (87.5%) | 36/40 (90.0%) | 36/40 (90.0%) | 32/40 (80.0%) | 20/40 (50.0%) |
| different_solver_prompt vs same_solver_prompt | different_solver_prompt | 36/40 (90.0%) | 36/40 (90.0%) | 36/40 (90.0%) | 29/40 (72.5%) | 22/40 (55.0%) |
| different_solver_prompt vs same_solver_prompt | same_solver_prompt | 36/40 (90.0%) | 36/40 (90.0%) | 36/40 (90.0%) | 32/40 (80.0%) | 22/40 (55.0%) |

## Token cost by level

| Ablation | Variant | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 |
|---|---|---:|---:|---:|---:|---:|
| Proposed vs no_verifier | proposed | 157662 | 194657 | 231007 | 285304 | 378958 |
| Proposed vs no_verifier | no_verifier | 76800 | 99998 | 125774 | 149964 | 199607 |
| Selective Collaboration vs always_debate | proposed | 151501 | 196952 | 235492 | 286486 | 372969 |
| Selective Collaboration vs always_debate | always_debate | 217478 | 246447 | 288385 | 316345 | 379336 |
| different_solver_prompt vs same_solver_prompt | different_solver_prompt | 157811 | 185929 | 233006 | 281478 | 393611 |
| different_solver_prompt vs same_solver_prompt | same_solver_prompt | 115481 | 172468 | 218877 | 260994 | 358947 |
