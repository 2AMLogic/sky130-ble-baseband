"""Controls for flow/sta/electrical_check.py on the committed STA reports."""

import copy
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "flow" / "sta"))
import electrical_check  # noqa: E402


def test_committed_reports_match_their_pins():
    done = subprocess.run([sys.executable, str(ROOT / "flow/sta/electrical_check.py")],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_changed_coverage_and_counts_are_named():
    pins = json.loads((ROOT / electrical_check.PINS).read_text())["routed"]
    report = json.loads((ROOT / electrical_check.REPORTS / "routed.json").read_text())
    for key, value in (("coverage", "unsupported"), ("violation_count", 1)):
        changed = copy.deepcopy(report)
        changed["corners"][0]["electrical_checks"]["max_transition"][key] = value
        (message,) = electrical_check.differences(changed, pins)
        assert "ss_n40C_1v60 max_transition" in message
    changed = copy.deepcopy(report)
    changed["corners"][0]["electrical_checks"] = None
    assert len(electrical_check.differences(changed, pins)) == len(electrical_check.CLASSES)
