"""Run the Phase 2 recovery matrix.

  python scripts/run_phase2.py --mock --n-tasks 5                                   # no API cost
  python scripts/run_phase2.py --model api-glm-5.3-flash --n-tasks 25 --workers 6 --rpm 90 --out phase2-glm-flash

Per task and fault, ONE faulty first run is shared by none / restart /
selective / selective_graph (run_paired), so every recovery method starts from
exactly the same faulty state. The always-verify baseline runs separately with
the same fault schedule. Per task there is also one clean run without and one
with the verifier.

Rows are appended to runs.partial.jsonl as jobs finish. Rerunning the same
command with the same --out skips finished jobs (resume after an interruption).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpr.faults import FAULTS  # noqa: E402
from fpr.llm import make_llm  # noqa: E402
from fpr.methods import PAIRED_METHODS, run_one, run_paired  # noqa: E402
from fpr.phase2_analysis import summarize_phase2  # noqa: E402
from fpr.tasks import make_task  # noqa: E402


class RateLimitedLLM:
    """Spread requests from all worker threads to at most `rpm` per minute."""

    def __init__(self, llm, rpm: float):
        self.llm, self.model = llm, getattr(llm, "model", "?")
        self.interval = 60.0 / rpm
        self._lock = threading.Lock()
        self._next = 0.0

    def complete(self, system: str, user: str):
        with self._lock:
            slot = max(time.monotonic(), self._next)
            self._next = slot + self.interval
        wait = slot - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        return self.llm.complete(system, user)


def job_id(kind: str, task_id: str, fault: str | None) -> str:
    return f"{kind}|{task_id}|{fault or 'clean'}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default=os.environ.get("FPR_MODEL", "api-glm-5.3-flash"))
    ap.add_argument("--mock", action="store_true", help="use the deterministic mock LLM")
    ap.add_argument("--n-tasks", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--task-offset", type=int, default=0)
    ap.add_argument("--faults", default="all", help="comma-separated fault names, or 'all'")
    ap.add_argument("--methods", default=",".join(PAIRED_METHODS),
                    help="methods sharing one faulty first run (non-verify)")
    ap.add_argument("--no-verify", action="store_true", help="skip the always-verify baseline")
    ap.add_argument("--no-clean", action="store_true", help="skip the clean runs")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--rpm", type=float, default=0, help="global request limit per minute (0 = none)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    faults = list(FAULTS) if args.faults == "all" else args.faults.split(",")
    methods = tuple(args.methods.split(","))
    if "none" not in methods:
        methods = ("none",) + methods
    unknown = [f for f in faults if f not in FAULTS] + [m for m in methods if m not in PAIRED_METHODS]
    if unknown:
        sys.exit(f"unknown fault/method: {unknown}")

    name = args.out or time.strftime("%Y%m%d-%H%M%S") + "-phase2" + ("-mock" if args.mock else "")
    out_dir = os.path.join("results", name)
    trace_dir = os.path.join(out_dir, "traces")
    os.makedirs(trace_dir, exist_ok=True)
    partial = os.path.join(out_dir, "runs.partial.jsonl")

    llm = make_llm(args.model, args.mock)
    if args.rpm > 0:
        llm = RateLimitedLLM(llm, args.rpm)
    tasks = [make_task(i, args.seed) for i in range(args.task_offset, args.task_offset + args.n_tasks)]
    with open(os.path.join(out_dir, "tasks.jsonl"), "w", encoding="utf-8") as f:
        for t in tasks:
            f.write(json.dumps(t.to_dict()) + "\n")

    jobs = []
    for t in tasks:
        if not args.no_clean:
            jobs.append((job_id("clean_none", t.task_id, None), lambda t=t: [run_one(t, llm, None, "none", trace_dir)]))
            if not args.no_verify:
                jobs.append((job_id("clean_verify", t.task_id, None),
                             lambda t=t: [run_one(t, llm, None, "verify", trace_dir)]))
        for f in faults:
            jobs.append((job_id("paired", t.task_id, f),
                         lambda t=t, f=f: run_paired(t, llm, f, trace_dir, methods=methods)))
            if not args.no_verify:
                jobs.append((job_id("verify", t.task_id, f), lambda t=t, f=f: [run_one(t, llm, f, "verify", trace_dir)]))

    rows = []
    if os.path.exists(partial):
        with open(partial, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    done = {r["job"] for r in rows}
    todo = [(j, fn) for j, fn in jobs if j not in done]
    print(f"{len(jobs)} jobs ({len(done)} already done, {len(todo)} to run) -> {out_dir}", flush=True)

    lock = threading.Lock()
    failed = 0
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool, open(partial, "a", encoding="utf-8") as sink:
        futs = {pool.submit(fn): j for j, fn in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            j = futs[fut]
            try:
                new_rows = fut.result()
            except Exception as e:  # keep going; rerun the command to retry failed jobs
                failed += 1
                print(f"FAILED {j}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                continue
            with lock:
                for r in new_rows:
                    r["job"] = j
                    sink.write(json.dumps(r) + "\n")
                sink.flush()
                rows.extend(new_rows)
            if i % 20 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} jobs done ({time.perf_counter() - started:.0f}s)", flush=True)

    rows.sort(key=lambda r: r["run_id"])
    with open(os.path.join(out_dir, "runs.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    with open(os.path.join(out_dir, "config.json"), "w", encoding="utf-8") as f:
        json.dump({**vars(args), "faults": faults, "methods": list(methods), "failed_jobs": failed,
                   "jobs": len(jobs), "rows": len(rows), "model": getattr(llm, "model", args.model),
                   "python": sys.version.split()[0],
                   "source_commit": os.environ.get("FPR_SOURCE_COMMIT")}, f, indent=2)
    report = summarize_phase2(rows)
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    if failed:
        print(f"\n{failed} jobs failed; rerun the same command to retry them", file=sys.stderr)


if __name__ == "__main__":
    main()
