from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.long_running_recovery.run_demo import run_demo


def test_small_recovery_demo_counts_and_side_effect_diagnosis() -> None:
    report = run_demo(count=8, fail_invoice=5, seed=17)
    results = {result["configuration"]: result for result in report["results"]}

    assert results["A"]["invoices_processed"] == 8
    assert results["A"]["supplier_operations"] == 13
    assert results["A"]["duplicate_operations"] == 5
    assert results["A"]["simulated_tokens_wasted"] == 125
    assert results["B"]["supplier_operations"] == 9
    assert results["B"]["duplicate_operations"] == 1
    assert results["B"]["simulated_tokens_wasted"] == 25
    assert results["C"]["invoices_processed"] == 8
    assert results["C"]["duplicate_operations"] == 1
    diagnosis = results["C"]["diagnosis"]
    assert diagnosis["failure_category"] == "TIMEOUT"
    assert diagnosis["root_cause_invoice"] == 5
    assert diagnosis["recommended_action"] == "HUMAN_REVIEW"
    assert diagnosis["idempotency_warning"] is True
