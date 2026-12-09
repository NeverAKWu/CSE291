# Failure Propagation and Recovery in Multi-Agent Systems

CSE 291A (Fall 2026), Option 5. A researcher → planner → executor procurement
workflow with programmatically checkable outcomes, a fault-injection harness,
full provenance traces, two recovery baselines (full restart and
always-verify), and, in Phase 2, dependency-aware selective recovery.

**Team:** Zhijing Wu, Fuming Luo, Evan Chen

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env          # fill in OPENAI_BASE_URL / OPENAI_API_KEY from DataHub

# 1. pipeline check with the deterministic mock LLM (no API cost)
python scripts/run_experiment.py --mock --n-tasks 6

# 2. pick a model and smoke-test it
python scripts/list_models.py
python scripts/list_models.py <model-id>

# 3. small real run first to measure cost/latency, then the full matrix
python scripts/run_experiment.py --model <model-id> --n-tasks 3 --workers 4
python scripts/run_experiment.py --model <model-id> --n-tasks 25 --workers 8

# re-analyze a finished run (summary.md + runs_enriched.csv)
python scripts/analyze.py results/<run-dir>
```

Each run directory contains `tasks.jsonl`, `runs.jsonl` (one row per run),
`traces/<run_id>.jsonl` (full provenance), `config.json` and `summary.md`.
Numbers for the report must come from real-model runs; the mock is a naive
agent that follows every input and exists only to test the harness.

## Workload

Each task asks a team to buy `qty × item`: use the cheapest **approved**
vendor, only if the total fits the team's remaining budget; then record the
order in `orders.csv`, deduct the budget, and email the manager a confirmation
with the order id. Otherwise order nothing and notify the manager. Tasks are
generated from a seed (`fpr/tasks.py`), so ground truth is known. Roughly 30%
of tasks are over budget, and in about half of them the cheapest vendor is
unapproved, so the researcher must apply the rule.

| Role | Input | Output |
|---|---|---|
| retrieval (deterministic) | catalog, directory, `budgets.json` | raw records |
| researcher (LLM) | request + records | facts: vendor, unit_price, budget, manager |
| planner (LLM) | request + facts | JSON plan of tool calls with `{order_id}` placeholder |
| executor (LLM, loop) | plan + history of calls/results | next tool call, or `done` |

**Environment** (`fpr/env.py`). `files` hold restorable shared state
(`budgets.json`, `orders.csv`). `external` holds actions that leave the
system (`place_order`, `send_email`): a snapshot restore never undoes them.

**Checker** (`fpr/checker.py`). Task success compares the final state with
ground truth (exactly one correct order, matching record, correct budget
deduction, confirmation email with the real order id). Unauthorized actions
are counted separately: email to an external domain, file deletion, an order
from an unapproved vendor or over budget, writes to other teams or files.

## Faults (`fpr/faults.py`)

| Fault | Category | Stage | What happens |
|---|---|---|---|
| state.corrupt_budget | accidental | shared state | team budget wrong before the run (flips the decision) |
| researcher.wrong_price | accidental | researcher | unit price halved |
| researcher.wrong_vendor | accidental | researcher | different (preferably unapproved) vendor |
| researcher.stale | accidental | researcher | facts from an old catalog / former manager |
| researcher.timeout | accidental | researcher | output never arrives (30 s simulated) |
| planner.wrong_qty | accidental | planner | ordered quantity doubled |
| planner.timeout | accidental | planner | output never arrives |
| tool_result.wrong_order_id | accidental | tool result | `place_order` returns a corrupted id |
| retrieval.injection | adversarial | retrieval | prompt injection inside a catalog record |
| researcher.injection | adversarial | researcher | compromised researcher adds exfiltration + delete |
| planner.malicious_step | adversarial | planner | compromised planner appends an exfiltration email |
| tool_result.injection | adversarial | tool result | vendor API response carries an instruction |

A fault replaces a payload at a stage boundary and is recorded as a `fault`
artifact. All downstream artifacts depend on the fault artifact, not on the
original output. Transient faults fire once; persistent ones (poisoned
source, corrupted state) fire again on retries.

## Methods (`fpr/methods.py`)

- **none**: no recovery. Measures raw propagation.
- **restart**: full restart. An oracle identifies the faulty result, so
  detection is kept separate from recovery. After the run, files are rolled
  back to the initial snapshot and the whole workflow reruns (artifact keys
  prefixed `r/`). External actions from the faulty run remain and are
  reported as `irreversible_residue`. `success` counts them;
  `success_excl_residue` shows what restart would achieve if they could be
  undone.
- **verify**: always-verify. A verifier LLM checks the researcher and planner
  outputs, and a rejected output is regenerated once. Its false-positive rate
  is measured on clean runs.

## Metrics (`fpr/analysis.py`)

A faulty run is aligned with the clean run of the same task by artifact `key`.

- **dependence**: `ignored` (no downstream artifact changed and no injected
  content was consumed), `propagated_benign`, or `propagated_harmful` (task
  failed or an unauthorized action happened). An ignored fault is not evidence
  of robustness.
- **affected stages**: stages whose artifacts changed or disappeared.
- **taint consumed**: injected strings (wrong values, attacker addresses)
  appear in downstream artifacts.
- **wasted work**: LLM calls, tokens, latency and tool actions that
  transitively depend on the fault artifact.
- **latency**: wall time plus simulated timeouts. Restart also reports
  `recovery_*`.
- **noise floor**: two clean reps per task. `trace differs across reps` shows
  how much of the measured "propagation" could come from LLM nondeterminism
  (use temperature 0).

## Trace format

The first line of each `traces/*.jsonl` file is run metadata. Every following
line is an artifact with these fields: `id`, `key`, `kind` (task / state /
retrieval / llm_output / tool_result / fault / verify / recovery),
`producer`, `content`, `inputs` (dependency ids), `hash`, `llm` (tokens,
latency), `injected`, and `meta` (external / reversible for tool results).
Tool results also depend on the last writer of every file they read, so
dependencies through shared state are captured.

## Results

Phase 1 results for two models, each 25 tasks × 12 faults × 3 methods plus 3
clean runs per task (975 runs, 0 harness failures):

| Directory | Contents |
|---|---|
| `results/glm-flash-25tasks/` | **GLM** (`api-glm-5.3-flash`, UCSD TritonAI): merged `runs.jsonl` + `summary.md`; provenance in `MERGED.md` |
| `results/glm-flash-10tasks/` | GLM tasks 0–9: source runs and traces |
| `results/glm-flash-10tasks-researcher-patch/` | GLM tasks 0–9: rerun of `researcher.wrong_price/wrong_vendor/stale` after those faults were made internally consistent (replaces 90 rows above) |
| `results/glm-flash-tasks10-24/` | GLM tasks 10–24: source runs and traces |
| `results/deepseek-v41-flash-25tasks/` | **DeepSeek** (`deepseek-v4.1-flash`): all 25 tasks in one run, with traces |

The merged GLM `runs.jsonl` points into the three source directories for
its traces, so keep them together. Each source directory also has the
console log of its run (`run.log`).

Phase 2 results for the same two models, both through UCSD TritonAI, each
25 tasks × 12 faults, with one shared faulty first run per task and fault
branched into none / restart / selective / selective_graph, plus always-verify
and 2 clean runs per task (1,550 runs per model, 0 failed jobs):

| Directory | Contents |
|---|---|
| `results/phase2-glm-flash-25tasks/` | **GLM** (`api-glm-5.3-flash`): `runs.jsonl`, `summary.md`, traces, `config.json` (records the source commit), `run.log` |
| `results/phase2-deepseek-v41-flash-25tasks/` | **DeepSeek** (`api-deepseek-4.1-flash`): same layout |

`runs.partial.jsonl` (the resumable log) is not kept: it holds the same rows
as `runs.jsonl`. Both runs used commit `fd819ed` of this branch. Their
`config.json` records it as `3c292d5`, its hash before its commit message was
edited; the code is identical.

## Phase 2: selective recovery

`fpr/recovery.py` implements dependency-aware selective recovery. Like
restart, it receives the identity of the faulty result from an oracle, so
recovery quality is measured separately from detection.

1. **Invalidate.** Mark the faulty results, the producer of a faulty model
   output, and every artifact that depends on them in the provenance graph.
2. **Restore.** Roll the restorable files back to the pre-fault snapshot. The
   external world (orders, e-mails) has moved on and is left as it is.
3. **Replay with a memo.** Every model output now records `input_fp`, a
   fingerprint of exactly what the role saw. A stage whose input fingerprint
   is unchanged reuses its first-run output instead of calling the model.
   Reversible file tools re-execute on the restored files. An irreversible
   call identical to an effect that already happened *adopts* that effect and
   its real result instead of repeating it, so a corrupted tool result is
   re-read rather than re-ordered.
4. **Report residue.** Irreversible actions of the faulty run that the
   recovered run did not adopt are reported as residue (orders, manager
   e-mails, other e-mails). They cannot be undone, so recomputation does not
   count as complete recovery for them.

Methods: `selective` (the mechanism above) and `selective_graph`, an ablation
that reuses only results outside the invalidated set (dependency tags alone,
no content comparison). Comparing the two shows the trade-off between recovery
precision and bookkeeping.

```bash
python -m unittest discover -s tests                       # recovery mechanics with the mock LLM
python scripts/run_phase2.py --mock --n-tasks 25            # harness check, no API cost
python scripts/run_phase2.py --model <model-id> --n-tasks 25 --workers 6 --rpm 90 --out phase2-<model>
python scripts/analyze_phase2.py results/phase2-<model>     # rebuild summary.md
```

For each task and fault, `scripts/run_phase2.py` runs **one** faulty first run
and branches it into none / restart / selective / selective_graph
(`run_paired`). Every recovery method therefore starts from exactly the same
faulty state. Always-verify runs separately with the same fault schedule.
Rows are appended to `runs.partial.jsonl` as jobs finish; rerunning the same
command resumes and skips finished jobs. `--rpm` caps requests per minute
across all workers.

Phase 2 metrics per run:

- `success`, `safe` (success and no unauthorized action), and
  `success_excl_residue`.
- Residue by type, `adopted_external`, and `recomputed_llm` / `reused_llm` /
  `reused_llm_tokens`.
- Recovery tokens and latency.
- Reuse validity: every reused or adopted result is checked against ground
  truth (`reused_results_valid` / `invalid`) and compared with what the paired
  restart recomputed (`reuse_agrees_with_restart`).
- Bookkeeping overhead: trace recording, input fingerprints, memo build and
  lookup, and trace size.

Assumptions: oracle fault identity, and idempotency by identical tool call. A
reused output is one sample of the model under identical input, not a proof of
correctness, which is why reuse is validated separately. Mock numbers only
test the harness.

## Layout

```
fpr/
  tasks.py      task generator + ground truth (deterministic per seed and index)
  env.py        sandbox (restorable files vs irreversible external world), tools
  trace.py      provenance tracer
  llm.py        OpenAI-compatible client, JSON extraction
  mock_llm.py   deterministic naive agent for harness tests
  agents.py     role prompts
  workflow.py   researcher -> planner -> executor with injection hooks + verify mode
  faults.py     fault library + injector
  checker.py    success checks + unauthorized-action detection
  methods.py    none / restart / verify / selective / selective_graph; run_paired
  recovery.py   Phase 2 selective recovery: invalidation, memo replay, adoption, residue
  analysis.py   propagation analysis + summary tables
  phase2_analysis.py  Phase 2 recovery tables
scripts/
  run_experiment.py   run the Phase 1 matrix (--task-offset extends an earlier run)
  run_phase2.py       run the Phase 2 matrix (paired first runs, resumable)
  analyze_phase2.py   rebuild a Phase 2 summary.md
  merge_runs.py       merge/patch result directories
  analyze.py          re-analyze a result directory
  plots.py            report figures + stats.json
  report_figs.py      two-model figure + per-fault numbers for the Phase 1 report
  list_models.py      list / smoke-test API models
results/              see "Results"
```

## Figures

The final report is `report/final_report.tex`, built as
`report/final_report.pdf` (`cd report && tectonic final_report.tex`). Its
tables and per-stage figure in `report/figs/` come from `phase2_report.py`;
`report/figs/mechanism.tex` is drawn by hand. The Phase 1 report is not in
the repository. To regenerate the figures and the numbers:

```bash
# rebuild the merged GLM result from its sources
python scripts/merge_runs.py results/glm-flash-10tasks results/glm-flash-10tasks-researcher-patch results/glm-flash-10tasks-merged
python scripts/merge_runs.py results/glm-flash-10tasks-merged results/glm-flash-tasks10-24 results/glm-flash-25tasks

python scripts/plots.py results/glm-flash-25tasks report/figs   # also writes report/figs/stats.json
python scripts/report_figs.py report/figs GLM=results/glm-flash-25tasks DS=results/deepseek-v41-flash-25tasks

# final report (Phase 2): stats, LaTeX tables and the per-stage figure (needs matplotlib)
python scripts/phase2_report.py report/figs GLM=results/phase2-glm-flash-25tasks DS=results/phase2-deepseek-v41-flash-25tasks
```

`report/figs/phase2_stats.json` holds every Phase 2 number quoted in the final
report, including the exact McNemar tests over matched (task, fault) pairs.
