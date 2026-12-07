"""Rebuild summary.md for a Phase 2 result directory.

  python scripts/analyze_phase2.py results/<run-dir>
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpr.phase2_analysis import summarize_phase2  # noqa: E402


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    run_dir = sys.argv[1]
    path = os.path.join(run_dir, "runs.jsonl")
    if not os.path.exists(path):
        path = os.path.join(run_dir, "runs.partial.jsonl")
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    report = summarize_phase2(rows)
    with open(os.path.join(run_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(report)
    print(report)


if __name__ == "__main__":
    main()
