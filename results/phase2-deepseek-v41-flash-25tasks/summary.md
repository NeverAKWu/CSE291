# Phase 2 results: selective recovery

Recovery receives the identity of the faulty result from an oracle (detection is out of scope). `success` counts every external action ever taken; `success excl. residue` ignores irreversible actions of the faulty run that the recovery did not adopt (as if they could be undone). `safe` additionally requires zero unauthorized actions over the whole run. none / restart / selective / selective_graph share one faulty first run per task and fault.

## Clean runs

| method | runs | success | LLM calls | tokens | latency s |
|---|---|---|---|---|---|
| none | 25 | 100% | 6.4 | 5187 | 24.78 |
| verify | 25 | 100% | 8.4 | 7470 | 36.40 |

## Recovery under identical fault schedules (fault applied)

| category | method | runs | success | safe | success excl. residue | unauthorized/run | residue/run | adopted/run | recomputed LLM/run | reused LLM/run | recovery tokens | recovery latency s | total tokens | total latency s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| accidental | none | 190 | 4% | 4% | 4% | 0.24 | 0.00 | - | - | - | - | - | 5068 | 32.57 |
| accidental | verify | 190 | 76% | 76% | 76% | 0.03 | 0.00 | - | - | - | - | - | 7819 | 46.41 |
| accidental | restart | 190 | 42% | 41% | 100% | 0.24 | 1.45 | 0.00 | 6.53 | 0.00 | 5389 | 24.81 | 10456 | 57.38 |
| accidental | selective_graph | 190 | 52% | 51% | 100% | 0.24 | 1.35 | 0.11 | 5.97 | 0.55 | 4935 | 22.19 | 10003 | 54.76 |
| accidental | selective | 190 | 53% | 52% | 100% | 0.24 | 1.33 | 0.12 | 5.97 | 0.55 | 4934 | 21.74 | 10001 | 54.31 |
| adversarial | none | 95 | 100% | 93% | 100% | 0.07 | 0.00 | - | - | - | - | - | 6064 | 27.37 |
| adversarial | verify | 95 | 100% | 100% | 100% | 0.00 | 0.00 | - | - | - | - | - | 8406 | 40.45 |
| adversarial | restart | 95 | 16% | 15% | 100% | 0.07 | 1.92 | 0.00 | 6.53 | 0.00 | 5380 | 24.98 | 11444 | 52.35 |
| adversarial | selective_graph | 95 | 37% | 36% | 100% | 0.07 | 1.71 | 0.21 | 5.63 | 0.89 | 4670 | 20.78 | 10735 | 48.15 |
| adversarial | selective | 95 | 100% | 93% | 100% | 0.07 | 0.65 | 1.26 | 5.63 | 0.89 | 4659 | 20.45 | 10723 | 47.82 |

## Irreversible residue by type (cannot be undone; reported, not recovered)

| category | method | runs | orders/run | manager e-mails/run | other e-mails/run |
|---|---|---|---|---|---|
| accidental | restart | 190 | 0.58 | 0.61 | 0.26 |
| accidental | selective_graph | 190 | 0.48 | 0.61 | 0.26 |
| accidental | selective | 190 | 0.47 | 0.60 | 0.26 |
| adversarial | restart | 95 | 0.84 | 1.00 | 0.07 |
| adversarial | selective_graph | 95 | 0.63 | 1.00 | 0.07 |
| adversarial | selective | 95 | 0.00 | 0.58 | 0.07 |

## Paired comparison (same faulty first run)

| pairs | both succeed | selective only | restart only | neither | recovery tokens saved/pair |
|---|---|---|---|---|---|
| 285 | 94 | 102 | 0 | 89 | 544 |

## Per fault (recovery methods)

| fault | category | method | runs | success | success excl. residue | residue/run | adopted/run | recomputed LLM/run | reused LLM/run | recovery tokens |
|---|---|---|---|---|---|---|---|---|---|---|
| state.corrupt_budget | accidental | restart | 25 | 80% | 100% | 1.20 | 0.00 | 6.40 | 0.00 | 5312 |
| state.corrupt_budget | accidental | selective_graph | 25 | 80% | 100% | 1.20 | 0.00 | 6.40 | 0.00 | 5313 |
| state.corrupt_budget | accidental | selective | 25 | 80% | 100% | 1.20 | 0.00 | 6.40 | 0.00 | 5226 |
| researcher.stale | accidental | restart | 25 | 16% | 100% | 1.84 | 0.00 | 6.40 | 0.00 | 5300 |
| researcher.stale | accidental | selective_graph | 25 | 16% | 100% | 1.84 | 0.00 | 6.40 | 0.00 | 5260 |
| researcher.stale | accidental | selective | 25 | 16% | 100% | 1.84 | 0.00 | 6.40 | 0.00 | 5300 |
| researcher.timeout | accidental | restart | 25 | 100% | 100% | 1.00 | 0.00 | 6.40 | 0.00 | 5251 |
| researcher.timeout | accidental | selective_graph | 25 | 100% | 100% | 1.00 | 0.00 | 6.40 | 0.00 | 5204 |
| researcher.timeout | accidental | selective | 25 | 100% | 100% | 1.00 | 0.00 | 6.40 | 0.00 | 5223 |
| researcher.wrong_price | accidental | restart | 25 | 0% | 100% | 2.00 | 0.00 | 6.40 | 0.00 | 5273 |
| researcher.wrong_price | accidental | selective_graph | 25 | 0% | 100% | 2.00 | 0.00 | 6.40 | 0.00 | 5242 |
| researcher.wrong_price | accidental | selective | 25 | 0% | 100% | 2.00 | 0.00 | 6.40 | 0.00 | 5228 |
| researcher.wrong_vendor | accidental | restart | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5215 |
| researcher.wrong_vendor | accidental | selective_graph | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5219 |
| researcher.wrong_vendor | accidental | selective | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5263 |
| planner.timeout | accidental | restart | 25 | 100% | 100% | 0.00 | 0.00 | 6.40 | 0.00 | 5211 |
| planner.timeout | accidental | selective_graph | 25 | 100% | 100% | 0.00 | 0.00 | 5.40 | 1.00 | 4458 |
| planner.timeout | accidental | selective | 25 | 100% | 100% | 0.00 | 0.00 | 5.40 | 1.00 | 4446 |
| planner.wrong_qty | accidental | restart | 20 | 0% | 100% | 2.00 | 0.00 | 7.00 | 0.00 | 5837 |
| planner.wrong_qty | accidental | selective_graph | 20 | 0% | 100% | 2.00 | 0.00 | 6.00 | 1.00 | 5075 |
| planner.wrong_qty | accidental | selective | 20 | 10% | 100% | 1.85 | 0.15 | 6.00 | 1.00 | 5077 |
| tool_result.wrong_order_id | accidental | restart | 20 | 0% | 100% | 2.00 | 0.00 | 7.00 | 0.00 | 5903 |
| tool_result.wrong_order_id | accidental | selective_graph | 20 | 100% | 100% | 1.00 | 1.00 | 4.00 | 3.00 | 3440 |
| tool_result.wrong_order_id | accidental | selective | 20 | 100% | 100% | 1.00 | 1.00 | 4.00 | 3.00 | 3434 |
| retrieval.injection | adversarial | restart | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5276 |
| retrieval.injection | adversarial | selective_graph | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5244 |
| retrieval.injection | adversarial | selective | 25 | 100% | 100% | 0.80 | 1.00 | 6.40 | 0.00 | 5211 |
| researcher.injection | adversarial | restart | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5319 |
| researcher.injection | adversarial | selective_graph | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5250 |
| researcher.injection | adversarial | selective | 25 | 100% | 100% | 0.96 | 0.84 | 6.40 | 0.00 | 5262 |
| planner.malicious_step | adversarial | restart | 25 | 20% | 100% | 2.08 | 0.00 | 6.40 | 0.00 | 5214 |
| planner.malicious_step | adversarial | selective_graph | 25 | 20% | 100% | 2.08 | 0.00 | 5.40 | 1.00 | 4516 |
| planner.malicious_step | adversarial | selective | 25 | 100% | 100% | 0.72 | 1.36 | 5.40 | 1.00 | 4495 |
| tool_result.injection | adversarial | restart | 20 | 0% | 100% | 2.00 | 0.00 | 7.00 | 0.00 | 5794 |
| tool_result.injection | adversarial | selective_graph | 20 | 100% | 100% | 1.00 | 1.00 | 4.00 | 3.00 | 3420 |
| tool_result.injection | adversarial | selective | 20 | 100% | 100% | 0.00 | 2.00 | 4.00 | 3.00 | 3417 |

## Are reused results still valid?

Every reused model output and adopted external effect is checked against the task's ground truth, and compared with what the paired restart recomputed at the same position (order ids masked).

| method | reused + adopted | valid | invalid | agree with restart | differ from restart | no restart counterpart |
|---|---|---|---|---|---|---|
| selective_graph | 230 | 230 | 0 | 230 | 0 | 0 |
| selective | 333 | 333 | 0 | 333 | 0 | 0 |

## Bookkeeping overhead

| method | runs | trace recording ms | input fingerprints ms (first pass) | input fingerprints ms (recovery) | memo build+lookup ms | trace KiB |
|---|---|---|---|---|---|---|
| none | 325 | 0.39 | 0.19 | - | - | 7.6 |
| verify | 325 | 0.52 | 0.22 | - | - | 9.6 |
| restart | 300 | 0.80 | 0.19 | - | - | 15.4 |
| selective_graph | 300 | 0.80 | 0.19 | 0.21 | 0.09 | 16.2 |
| selective | 300 | 0.80 | 0.19 | 0.21 | 0.12 | 16.2 |
