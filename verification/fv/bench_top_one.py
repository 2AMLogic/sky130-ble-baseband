"""Run one test of verification/top/test_top.py: the one named by TOP_TEST.

The post-layout suite (issue #44) re-runs the integrated top bench on the
routed gate-level netlist, where one Icarus process simulates the 123k-cell
design at a few hundred clock cycles per second; running the ten tests as ten
processes in parallel is what makes that re-run fit a session. Each request
names one test through this module, so each klt functional-verification
report holds exactly one test -- never a deselected or skipped entry -- and
check_post_layout.py requires every test of the pre-layout `top` report to be
covered by exactly one of them. The bench itself is not touched: the test
object is re-exported as it stands.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "verification" / "top"))

import test_top  # noqa: E402

NAME = os.environ["TOP_TEST"]
if not hasattr(test_top, NAME):
    raise ModuleNotFoundError(f"test_top has no test {NAME!r}")
globals()[NAME] = getattr(test_top, NAME)
