"""cocotb entry for the klt functional-verification le1m_tx run (issue #202).

Performs exactly the pre-step `verification/le1m_tx/run_le1m_tx.py` performs
before it hands over to the simulator -- `run_le1m_tx.write_cases`, which
generates the expected model traces with the reference model's own command
line (`sim/model/le1m_tx.py --out`, decision 0007 section 2 -- the model is
never run inside the simulator), writes the case list the bench replays and
points the bench at both through LE1M_TX_CASES / LE1M_TX_OUT -- and then
re-exports the unmodified `verification/le1m_tx/test_le1m_tx.py` suite. The
environment is set at run time so no host path is echoed into committed
evidence; the traces are a pure function of the case table, so re-running
reproduces them.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent / "le1m_tx"

sys.path[:0] = [str(BENCH), str(HERE.parent)]
import run_le1m_tx  # noqa: E402

# klt runs cocotb with cwd set to the run's output directory (-o), so relative
# paths land in that artifact directory and never echo a host path into
# cases.json or failure messages.
run_le1m_tx.write_cases(Path("."))

from test_le1m_tx import *  # noqa: E402,F401,F403
