"""traceroot evaluation of Bureau's frozen bill cases.

    traceroot evals run evals/bureau_bills.py --upload                      # baseline, no lessons
    BUREAU_EVAL_LESSONS=runs/candidate.json traceroot evals run evals/bureau_bills.py --upload --baseline RUN

Each case is a real bill run (smol VMs, Notte browsers, its own traceroot trace) in eval mode with
automatic approval. `bureau improve --promote` wraps the second command and promotes on a clean gain.
"""

import os

from personalagents.bureau.bill_eval import evaluation

bureau_bills = evaluation(os.environ.get("BUREAU_EVAL_LESSONS") or None)
