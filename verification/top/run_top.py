"""Build rtl/top (baseband_top with every sub-block) with Icarus and run test_top.py.

Usage: python verification/top/run_top.py <build_dir> [test_name ...]

Ordinary runs exit non-zero if any cocotb test fails. With --check-negative,
run the whole suite under TOP_NEGATIVE=1 and verify that each test failed
for the declared reason in this run's cocotb results.

`run_bench` is the one build-and-run of this directory's benches;
run_latency.py calls it for test_latency.py.
"""

import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cocotb_run import run_cocotb, verdict  # noqa: E402
from rtl_sources import rtl_sources  # noqa: E402

HERE = Path(__file__).resolve().parent

# The file list is read from the one place lint, synthesis and every other
# bench also use, through the one parser (verification/rtl_sources.py).
RTL = rtl_sources()


def results_path(build_dir) -> Path:
    """The cocotb results file of the run in `build_dir`."""
    return Path(build_dir).resolve() / "results.xml"


def run_bench(module, build_dir, names) -> int:
    """Build baseband_top and run the cocotb bench `module` of this directory.

    Results go to results_path(build_dir), so runs with distinct build
    directories can run in parallel."""
    return verdict(*run_cocotb("baseband_top", module, HERE, build_dir,
                               RTL, testcase=names or None,
                               results_xml=str(results_path(build_dir))))


def main(build_dir: str, names) -> int:
    if names != ["--check-negative"]:
        return run_bench("test_top", build_dir, names)

    from fv.suite import NEGATIVE_CRITERIA

    env_key, reason, minimum = NEGATIVE_CRITERIA["top"]
    os.environ[env_key] = "1"
    run_bench("test_top", build_dir, [])
    cases = ET.parse(results_path(build_dir)).findall(".//testcase")
    matched = set()
    for case in cases:
        name = case.get("name")
        failure = case.find("failure")
        if not name or failure is None or not re.search(reason, failure.get("error_msg", "")):
            print(f"ERROR: {name!r} did not fail with {reason!r}", file=sys.stderr)
            return 1
        matched.add(name)
    if len(matched) != len(cases) or len(matched) < minimum:
        print(f"ERROR: {len(matched)} distinct failures in {len(cases)} records, "
              f"expected at least {minimum} unique tests", file=sys.stderr)
        return 1
    print(f"top negative control OK ({len(matched)} distinct tests failed with {reason!r})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
