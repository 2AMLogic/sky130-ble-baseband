"""Build rtl/top (baseband_top with every sub-block) with Icarus and run test_top.py.

Usage: python verification/top/run_top.py <build_dir> [test_name ...]

TOP_NEGATIVE=1 perturbs one expected value of each test, so the run must fail
with an `expected=` message (the Makefile `test-top-negative` target inverts
the exit status). Exits non-zero if any cocotb test fails.

`run_bench` is the one build-and-run of this directory's benches;
run_latency.py calls it for test_latency.py.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cocotb_run import run_cocotb, verdict  # noqa: E402
from rtl_sources import rtl_sources  # noqa: E402

HERE = Path(__file__).resolve().parent

# The file list is read from the one place lint, synthesis and every other
# bench also use, through the one parser (verification/rtl_sources.py).
RTL = rtl_sources()


def run_bench(module, build_dir, names) -> int:
    """Build baseband_top and run the cocotb bench `module` of this directory."""
    return verdict(*run_cocotb("baseband_top", module, HERE, build_dir,
                               RTL, testcase=names or None))


def main(build_dir: str, names) -> int:
    return run_bench("test_top", build_dir, names)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
