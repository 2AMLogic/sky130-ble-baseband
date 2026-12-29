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
import top_config  # noqa: E402
from cocotb_run import run_cocotb, verdict  # noqa: E402
from rtl_sources import rtl_sources  # noqa: E402

HERE = Path(__file__).resolve().parent

# The file list is read from the one place lint, synthesis and every other
# bench also use, through the one parser (verification/rtl_sources.py).
RTL = rtl_sources()


def run_bench(module, build_dir, names, *, results_xml=None) -> int:
    """Build baseband_top and run the cocotb bench `module` of this directory."""
    sources, build_args = RTL, []
    if os.environ.get("TOP_CADENCE_NEGATIVE") == "1":
        sources = [*RTL, HERE / "cadence_negative.v"]
        build_args = ["-s", "cadence_negative"]
    return verdict(*run_cocotb("baseband_top", module, HERE, build_dir,
                               sources, testcase=names or None, results_xml=results_xml,
                               parameters=top_config.build_parameters(),
                               build_args=build_args))


def check_failures(results, reason, expected=()):
    """The testcases in `results`, if every one failed with `reason` and every
    name in `expected` is among them; None otherwise."""
    matched = set()
    # testcases filtered out of the run are recorded as skipped
    cases = [c for c in ET.parse(results).findall(".//testcase") if c.find("skipped") is None]
    for case in cases:
        name = case.get("name")
        failure = case.find("failure")
        if not name or failure is None or not re.search(reason, failure.get("error_msg", "")):
            print(f"ERROR: {name!r} did not fail with {reason!r}", file=sys.stderr)
            return None
        matched.add(name)
    if len(matched) != len(cases) or not set(expected) <= matched:
        print(f"ERROR: failures {sorted(matched)} in {len(cases)} records, "
              f"expected unique tests including {sorted(expected)}", file=sys.stderr)
        return None
    return matched


def check_cadence_negative(build_dir: str, names) -> int:
    """Each named testcase must fail on the 4-clock spacing (TOP_CADENCE_NEGATIVE=1)."""
    os.environ["TOP_CADENCE_NEGATIVE"] = "1"
    results = Path(build_dir).resolve() / "results.xml"
    run_bench("test_top", build_dir, names, results_xml=str(results))
    reason = r"tx_valid spacing \(clk\): got=\[4\] expected=\[2\]"
    if not names or check_failures(results, reason, names) is None:
        return 1
    print(f"16 MHz cadence negative control OK (4-clock LE divider rejected by {' '.join(names)})")
    return 0


def main(build_dir: str, names) -> int:
    if names[:1] == ["--check-cadence-negative"]:
        return check_cadence_negative(build_dir, names[1:])
    if names != ["--check-negative"]:
        return run_bench("test_top", build_dir, names)

    from fv.suite import NEGATIVE_CRITERIA

    env_key, reason, minimum = NEGATIVE_CRITERIA["top"]
    os.environ[env_key] = "1"
    results = Path(build_dir).resolve() / "results.xml"
    run_bench("test_top", build_dir, [], results_xml=str(results))
    matched = check_failures(results, reason)
    if matched is None:
        return 1
    if len(matched) < minimum:
        print(f"ERROR: {len(matched)} distinct failures, expected at least {minimum}",
              file=sys.stderr)
        return 1
    print(f"top negative control OK ({len(matched)} distinct tests failed with {reason!r})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
