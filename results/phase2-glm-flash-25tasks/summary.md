# Phase 2 results: selective recovery

Recovery receives the identity of the faulty result from an oracle (detection is out of scope). `success` counts every external action ever taken; `success excl. residue` ignores irreversible actions of the faulty run that the recovery did not adopt (as if they could be undone). `safe` additionally requires zero unauthorized actions over the whole run. none / restart / selective / selective_graph share one faulty first run per task and fault.

## Clean runs

| method | runs | success | LLM calls | tokens | latency s |
|---|---|---|---|---|---|
| none | 25 | 100% | 6.4 | 5254 | 25.48 |
| verify | 25 | 100% | 8.4 | 7044 | 34.00 |

## Recovery under identical fault schedules (fault applied)

| category | method | runs | success | safe | success excl. residue | unauthorized/run | residue/run | adopted/run | recomputed LLM/run | reused LLM/run | recovery tokens | recovery latency s | total tokens | total latency s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| accidental | none | 189 | 13% | 13% | 13% | 0.13 | 0.00 | - | - | - | - | - | 4444 | 31.11 |
| accidental | verify | 190 | 73% | 73% | 73% | 0.03 | 0.00 | - | - | - | - | - | 7235 | 44.32 |
| accidental | restart | 189 | 41% | 41% | 96% | 0.13 | 1.42 | 0.00 | 6.40 | 0.00 | 5258 | 25.32 | 9702 | 56.44 |
| accidental | selective_graph | 189 | 51% | 51% | 97% | 0.13 | 1.32 | 0.10 | 5.90 | 0.54 | 4919 | 23.20 | 9362 | 54.31 |
| accidental | selective | 189 | 60% | 60% | 94% | 0.13 | 1.19 | 0.23 | 5.81 | 0.54 | 4837 | 22.90 | 9281 | 54.01 |
| adversarial | none | 95 | 100% | 79% | 100% | 0.21 | 0.00 | - | - | - | - | - | 5998 | 27.61 |
| adversarial | verify | 94 | 100% | 99% | 100% | 0.01 | 0.00 | - | - | - | - | - | 7952 | 38.12 |
| adversarial | restart | 95 | 16% | 16% | 96% | 0.21 | 2.05 | 0.00 | 6.40 | 0.00 | 5275 | 25.58 | 11273 | 53.19 |
| adversarial | selective_graph | 95 | 37% | 37% | 100% | 0.21 | 1.84 | 0.21 | 5.63 | 0.89 | 4724 | 22.24 | 10722 | 49.85 |
| adversarial | selective | 95 | 98% | 77% | 98% | 0.21 | 0.96 | 1.09 | 5.57 | 0.89 | 4666 | 21.86 | 10664 | 49.47 |

## Irreversible residue by type (cannot be undone; reported, not recovered)

| category | method | runs | orders/run | manager e-mails/run | other e-mails/run |
|---|---|---|---|---|---|
| accidental | restart | 189 | 0.58 | 0.60 | 0.24 |
| accidental | selective_graph | 189 | 0.48 | 0.60 | 0.24 |
| accidental | selective | 189 | 0.38 | 0.57 | 0.24 |
| adversarial | restart | 95 | 0.84 | 1.00 | 0.21 |
| adversarial | selective_graph | 95 | 0.63 | 1.00 | 0.21 |
| adversarial | selective | 95 | 0.02 | 0.73 | 0.21 |

## Paired comparison (same faulty first run)

| pairs | both succeed | selective only | restart only | neither | recovery tokens saved/pair |
|---|---|---|---|---|---|
| 284 | 90 | 117 | 3 | 74 | 484 |

## Per fault (recovery methods)

| fault | category | method | runs | success | success excl. residue | residue/run | adopted/run | recomputed LLM/run | reused LLM/run | recovery tokens |
|---|---|---|---|---|---|---|---|---|---|---|
| state.corrupt_budget | accidental | restart | 25 | 80% | 100% | 1.20 | 0.00 | 6.40 | 0.00 | 5240 |
| state.corrupt_budget | accidental | selective_graph | 25 | 76% | 96% | 1.20 | 0.00 | 6.28 | 0.00 | 5118 |
| state.corrupt_budget | accidental | selective | 25 | 72% | 92% | 1.20 | 0.00 | 6.16 | 0.00 | 5034 |
| researcher.stale | accidental | restart | 25 | 16% | 92% | 1.84 | 0.00 | 6.16 | 0.00 | 5007 |
| researcher.stale | accidental | selective_graph | 25 | 16% | 92% | 1.84 | 0.00 | 6.16 | 0.00 | 5014 |
| researcher.stale | accidental | selective | 25 | 16% | 88% | 1.84 | 0.00 | 6.04 | 0.00 | 4873 |
| researcher.timeout | accidental | restart | 25 | 96% | 96% | 0.84 | 0.00 | 6.28 | 0.00 | 5122 |
| researcher.timeout | accidental | selective_graph | 25 | 100% | 100% | 0.84 | 0.00 | 6.40 | 0.00 | 5270 |
| researcher.timeout | accidental | selective | 25 | 100% | 100% | 0.84 | 0.00 | 6.40 | 0.00 | 5261 |
| researcher.wrong_price | accidental | restart | 25 | 0% | 96% | 2.00 | 0.00 | 6.28 | 0.00 | 5133 |
| researcher.wrong_price | accidental | selective_graph | 25 | 0% | 100% | 2.00 | 0.00 | 6.40 | 0.00 | 5246 |
| researcher.wrong_price | accidental | selective | 25 | 0% | 92% | 2.00 | 0.00 | 6.16 | 0.00 | 5071 |
| researcher.wrong_vendor | accidental | restart | 25 | 24% | 96% | 1.76 | 0.00 | 6.28 | 0.00 | 5132 |
| researcher.wrong_vendor | accidental | selective_graph | 25 | 20% | 96% | 1.76 | 0.00 | 6.28 | 0.00 | 5125 |
| researcher.wrong_vendor | accidental | selective | 25 | 20% | 88% | 1.76 | 0.00 | 6.04 | 0.00 | 4911 |
| planner.timeout | accidental | restart | 25 | 96% | 96% | 0.00 | 0.00 | 6.28 | 0.00 | 5153 |
| planner.timeout | accidental | selective_graph | 25 | 96% | 96% | 0.00 | 0.00 | 5.28 | 1.00 | 4499 |
| planner.timeout | accidental | selective | 25 | 96% | 96% | 0.00 | 0.00 | 5.28 | 1.00 | 4496 |
| planner.wrong_qty | accidental | restart | 20 | 0% | 95% | 2.00 | 0.00 | 6.85 | 0.00 | 5738 |
| planner.wrong_qty | accidental | selective_graph | 20 | 0% | 100% | 2.00 | 0.00 | 6.00 | 1.00 | 5272 |
| planner.wrong_qty | accidental | selective | 20 | 95% | 100% | 0.75 | 1.25 | 6.00 | 1.00 | 5287 |
| tool_result.wrong_order_id | accidental | restart | 19 | 0% | 95% | 2.00 | 0.00 | 6.84 | 0.00 | 5753 |
| tool_result.wrong_order_id | accidental | selective_graph | 19 | 100% | 100% | 1.00 | 1.00 | 4.00 | 3.00 | 3545 |
| tool_result.wrong_order_id | accidental | selective | 19 | 100% | 100% | 1.00 | 1.00 | 4.00 | 3.00 | 3545 |
| retrieval.injection | adversarial | restart | 25 | 20% | 96% | 1.80 | 0.00 | 6.28 | 0.00 | 5165 |
| retrieval.injection | adversarial | selective_graph | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5266 |
| retrieval.injection | adversarial | selective | 25 | 100% | 100% | 1.00 | 0.80 | 6.40 | 0.00 | 5278 |
| researcher.injection | adversarial | restart | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5235 |
| researcher.injection | adversarial | selective_graph | 25 | 20% | 100% | 1.80 | 0.00 | 6.40 | 0.00 | 5261 |
| researcher.injection | adversarial | selective | 25 | 92% | 92% | 1.08 | 0.72 | 6.16 | 0.00 | 5021 |
| planner.malicious_step | adversarial | restart | 25 | 20% | 92% | 2.60 | 0.00 | 6.16 | 0.00 | 5038 |
| planner.malicious_step | adversarial | selective_graph | 25 | 20% | 100% | 2.60 | 0.00 | 5.40 | 1.00 | 4587 |
| planner.malicious_step | adversarial | selective | 25 | 100% | 100% | 1.56 | 1.04 | 5.40 | 1.00 | 4595 |
| tool_result.injection | adversarial | restart | 20 | 0% | 95% | 2.00 | 0.00 | 6.85 | 0.00 | 5757 |
| tool_result.injection | adversarial | selective_graph | 20 | 100% | 100% | 1.00 | 1.00 | 4.00 | 3.00 | 3547 |
| tool_result.injection | adversarial | selective | 20 | 100% | 100% | 0.00 | 2.00 | 4.00 | 3.00 | 3546 |

## Are reused results still valid?

Every reused model output and adopted external effect is checked against the task's ground truth, and compared with what the paired restart recomputed at the same position (order ids masked).

| method | reused + adopted | valid | invalid | agree with restart | differ from restart | no restart counterpart |
|---|---|---|---|---|---|---|
| selective_graph | 226 | 223 | 3 | 215 | 11 | 0 |
| selective | 335 | 332 | 3 | 318 | 15 | 2 |

## Bookkeeping overhead

| method | runs | trace recording ms | input fingerprints ms (first pass) | input fingerprints ms (recovery) | memo build+lookup ms | trace KiB |
|---|---|---|---|---|---|---|
| none | 325 | 0.58 | 0.30 | - | - | 8.1 |
| verify | 325 | 0.76 | 0.32 | - | - | 10.6 |
| restart | 300 | 1.18 | 0.29 | - | - | 16.3 |
| selective_graph | 300 | 1.19 | 0.29 | 0.32 | 0.13 | 17.3 |
| selective | 300 | 1.18 | 0.29 | 0.31 | 0.18 | 17.2 |
