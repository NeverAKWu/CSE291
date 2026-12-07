"""Live progress of Phase 2 runs. Read-only: Ctrl+C quits the viewer, not the experiment.

Run it from the directory that contains results/ (the run directory on DataHub):

  python scripts/phase2_progress.py results/phase2-glm-flash-25tasks results/phase2-deepseek-v41-flash-25tasks
  python scripts/phase2_progress.py --once ...      # print once instead of refreshing

Progress counts finished jobs (one paired job = one faulty first run plus all its
recoveries). Calls, tokens and cost cover finished jobs only; jobs in flight are
not included yet. Cost uses the public UCSD TritonAI catalog prices.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import time
from collections import deque
from datetime import datetime

# $ per million input / output tokens (UCSD TritonAI public catalog, checked 2026-12-07)
PRICES = {"glm": (0.15, 0.50), "deepseek": (0.25, 0.75)}


def load_rows(path: str) -> list[dict]:
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass  # line still being written
    except FileNotFoundError:
        pass
    return rows


def usage(rows: list[dict]) -> tuple[int, int, int]:
    """API calls/tokens of finished jobs; a paired first run is counted once (in its `none` row)."""
    calls = tokens_in = tokens_out = 0
    for r in rows:
        first = r.get("method") in ("none", "verify")
        calls += r.get("llm_calls" if first else "recovery_llm_calls", 0) or 0
        tokens_in += r.get("prompt_tokens" if first else "recovery_prompt_tokens", 0) or 0
        tokens_out += r.get("completion_tokens" if first else "recovery_completion_tokens", 0) or 0
    return calls, tokens_in, tokens_out


def duration(seconds) -> str:
    if seconds is None:
        return "-"
    minutes = int(seconds // 60)
    return f"{minutes // 60}h{minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"


def bar(fraction: float, width: int = 30) -> str:
    filled = int(round(max(0.0, min(1.0, fraction)) * width))
    return "[" + "#" * filled + "-" * (width - filled) + "]"


def runner_alive():
    try:
        return subprocess.run(["pgrep", "-f", "run_phase2.py"], capture_output=True).returncode == 0
    except FileNotFoundError:
        return None


def render_run(path: str, faults: int, history: deque) -> list[str]:
    name = os.path.basename(path.rstrip("/"))
    tasks_file = os.path.join(path, "tasks.jsonl")
    if not os.path.exists(tasks_file):
        return [f"{name}", f"  {bar(0)}   0%  not started yet"]
    with open(tasks_file, encoding="utf-8") as f:
        n_tasks = sum(1 for line in f if line.strip())
    total = n_tasks * (2 + 2 * faults)
    rows = load_rows(os.path.join(path, "runs.partial.jsonl"))
    jobs = len({r.get("job") for r in rows})
    now, started = time.time(), os.path.getmtime(tasks_file)
    history.append((now, jobs))
    while len(history) > 2 and now - history[0][0] > 600:
        history.popleft()
    rate = None  # jobs per second: recent window if it moved, else average since this pass started
    (t0, j0), (t1, j1) = history[0], history[-1]
    if t1 - t0 >= 30 and j1 > j0:
        rate = (j1 - j0) / (t1 - t0)
    elif jobs and now > started:
        rate = jobs / (now - started)
    done = jobs >= total
    remaining = 0 if done else ((total - jobs) / rate if rate else None)
    calls, tokens_in, tokens_out = usage(rows)
    price = next((p for key, p in PRICES.items() if key in name), None)
    cost = f"  ~${(tokens_in * price[0] + tokens_out * price[1]) / 1e6:.2f}" if price else ""
    state = "DONE" if done else f"elapsed {duration(now - started)}, about {duration(remaining)} left"
    return [f"{name}",
            f"  {bar(jobs / total)} {100 * jobs / total:3.0f}%  jobs {jobs}/{total}  rows {len(rows)}  {state}",
            f"  finished jobs used {calls:,} API calls, {(tokens_in + tokens_out) / 1e6:.2f}M tokens{cost}"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="*", help="result directories (default: results/phase2-* except smoke runs)")
    ap.add_argument("--interval", type=float, default=5, help="seconds between refreshes")
    ap.add_argument("--faults", type=int, default=12, help="faults per task in the matrix")
    ap.add_argument("--once", action="store_true", help="print once and exit")
    args = ap.parse_args()
    histories: dict[str, deque] = {}
    try:
        while True:
            dirs = args.dirs or sorted(d for d in glob.glob("results/phase2-*") if "smoke" not in d)
            lines = [f"Phase 2 progress  {datetime.now().astimezone():%Y-%m-%d %H:%M:%S %Z}"
                     + ("" if args.once else f"  (refresh {args.interval:g}s, Ctrl+C quits the viewer only)"), ""]
            for d in dirs:
                lines += render_run(d, args.faults, histories.setdefault(d, deque())) + [""]
            failed = 0
            for log in glob.glob("logs/*.log"):
                with open(log, encoding="utf-8", errors="replace") as f:
                    failed += sum(line.startswith("FAILED") for line in f)
            alive = runner_alive()
            finished = os.path.exists("logs/run_all.status") and any(
                line.startswith("done") for line in open("logs/run_all.status", encoding="utf-8"))
            status = "all runs finished" if finished else {True: "running", False: "runner NOT running",
                                                            None: "unknown"}[alive]
            lines.append(f"failed jobs logged: {failed}   status: {status}")
            if not args.once:
                print("\033[H\033[2J", end="")
            print("\n".join(lines), flush=True)
            if args.once:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nViewer closed. The experiment keeps running in the background.")


if __name__ == "__main__":
    main()
