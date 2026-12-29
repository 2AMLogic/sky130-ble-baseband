"""CLI regression tests for the functional-verification report checker."""

import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "verification" / "fv" / "check_reports.py"
COMMITTED = ROOT / "manifests" / "reports" / "fv"

sys.path.insert(0, str(CHECKER.parent))
import check_reports  # noqa: E402
import suite  # noqa: E402
import run_top  # noqa: E402

# The message prefix of the shared envelope-shape validator
# (envelope_check.fv_shape_problems), which the signoff gate applies too.
SHAPE = ("not a well-formed klt functional-verification envelope "
         "(status/counts/tests)")

WRONG_REASON_PREFIX = "failed for the wrong reason; no error_message matches '"

TOP_TEST_NAMES = {test["name"] for test in
                  json.loads((COMMITTED / "top.json").read_text())["tests"]}


@pytest.fixture(scope="module")
def report_dir(tmp_path_factory):
    """One copy of the committed report set for the whole module: a test
    rewrites report files in it through `run_checker`, which restores each
    from COMMITTED, so every test starts from committed bytes."""
    return shutil.copytree(COMMITTED, tmp_path_factory.mktemp("fv") / "fv")


def run_checker(capsys, report_dir, texts):
    """Rewrite `{report name: text}` in the shared copy, run
    `check_reports.main(["--reports", report_dir])` in-process and restore
    each rewritten file from COMMITTED; returns the CLI's exit status and
    captured stdout/stderr."""
    for name, text in texts.items():
        (report_dir / name).write_text(text)
    try:
        rc = check_reports.main(["--reports", str(report_dir)])
        out, err = capsys.readouterr()
    finally:
        for name in texts:
            shutil.copyfile(COMMITTED / name, report_dir / name)
    return subprocess.CompletedProcess((), rc, out, err)


def corrupted(name, **fields):
    """The text of committed report `name` with its top-level `fields`
    replaced."""
    report = json.loads((COMMITTED / name).read_text())
    report.update(fields)
    return json.dumps(report)


def failed_test(error_message):
    """Top-level fields making a negative control a one-test report whose
    only test failed carrying `error_message`."""
    return {"test_count": 1, "passed_count": 0, "failed_count": 1,
            "skipped_count": 0,
            "tests": [{"name": "t0", "status": "failed",
                       "error_message": error_message}]}


def test_non_object_reports_are_all_named(report_dir, capsys):
    bad_reports = {
        "le1m_tx.json": "42",
        "le1m_tx.negative.json": "[1, 2]",
        "top.json": "null",
    }
    r = run_checker(capsys, report_dir, bad_reports)

    assert r.returncode == 1
    assert "Traceback" not in r.stderr
    for name in bad_reports:
        assert f"ERROR: {report_dir / name}: not a JSON object" in r.stderr


@pytest.mark.parametrize("name, fields, shape, own, own_prefix", [
    # bool is an int subclass: `true` is not a count
    ("le1m_tx.json",
     {"test_count": True, "passed_count": True, "failed_count": False,
      "skipped_count": False},
     ["test_count is True, expected a non-negative int",
      "passed_count is True, expected a non-negative int",
      "failed_count is False, expected a non-negative int",
      "skipped_count is False, expected a non-negative int"],
     [], []),
    ("le1m_tx.json", {"tests": [42]},
     ["test 42 has status None"], [], []),
    ("le1m_tx.negative.json", {"tests": [42]},
     ["test 42 has status None"], ["no failed test recorded"], []),
    ("le1m_tx.json", {"passed_count": None},
     ["passed_count is None, expected a non-negative int"], [], []),
    ("le1m_tx.json", {"passed_count": "8"},
     ["passed_count is '8', expected a non-negative int"], [], []),
    ("le1m_tx.json", {"tests": None},
     ["tests is None, expected a list"], [], []),
    ("le1m_tx.negative.json", {"tests": None},
     ["tests is None, expected a list"], ["no failed test recorded"], []),
    ("le1m_tx.negative.json", {"tests": "oops"},
     ["tests is 'oops', expected a list"], ["no failed test recorded"], []),
    ("le1m_tx.negative.json", failed_test(5),
     ["test 't0' has error_message 5, expected a string or null"],
     [], [WRONG_REASON_PREFIX]),
    ("le1m_tx.negative.json", failed_test(["x"]),
     ["test 't0' has error_message ['x'], expected a string or null"],
     [], [WRONG_REASON_PREFIX]),
    ("le1m_tx.negative.json", failed_test(0),
     ["test 't0' has error_message 0, expected a string or null"],
     [], [WRONG_REASON_PREFIX]),
    ("le1m_tx.negative.json", failed_test(False),
     ["test 't0' has error_message False, expected a string or null"],
     [], [WRONG_REASON_PREFIX]),
    ("le1m_tx.negative.json", failed_test(None), [],
     [], [WRONG_REASON_PREFIX]),
])
def test_malformed_envelope_is_named_not_a_crash(report_dir, capsys, name,
                                                 fields, shape, own,
                                                 own_prefix):
    """A report whose envelope is malformed is rejected the way the signoff
    gate's envelope_check.py rejects it: `shape` details carry the shared
    validator's prefix, `own` are the checker's own rules and `own_prefix`
    the starts of own-rule lines whose tail embeds suite.py's right-reason
    pattern -- and the run is named `ERROR:` lines and exit 1, never a
    traceback."""
    r = run_checker(capsys, report_dir, {name: corrupted(name, **fields)})

    assert r.returncode == 1
    assert "Traceback" not in r.stderr
    lines = r.stderr.splitlines()
    assert lines, "no problem named"
    assert all(line.startswith("ERROR: ") for line in lines), r.stderr
    for detail in shape:
        assert f"ERROR: {report_dir / name}: {SHAPE}: {detail}" in lines
    for detail in own:
        assert f"ERROR: {report_dir / name}: {detail}" in lines
    for prefix in own_prefix:
        assert any(line.startswith(f"ERROR: {report_dir / name}: {prefix}")
                   for line in lines), r.stderr


def test_committed_reports_still_pass():
    # The one real CLI run: no --reports, so main() takes its default
    # suite.REPORTS_DIR branch through the script's own `__main__` entry.
    result = subprocess.run([sys.executable, CHECKER], capture_output=True,
                            text=True, check=False)

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


@pytest.mark.parametrize("name", [
    "le1m_tx.negative.json",
    "le1m_rx.negative.json",
    "oqpsk_tx.negative.json",
    "oqpsk_rx.negative.json",
])
def test_replay_negative_rejects_generic_expected_message(report_dir, capsys,
                                                          name):
    """A replay negative control must fail with its declared mismatch pattern,
    not an unrelated failure that happens to contain `expected=` (issue #272)."""
    report = json.loads((COMMITTED / name).read_text())
    for test in report["tests"]:
        if test.get("status") == "failed":
            test["error_message"] = "setup timeout: expected=ready"
    r = run_checker(capsys, report_dir, {name: json.dumps(report)})

    assert r.returncode == 1
    assert "Traceback" not in r.stderr
    assert f"ERROR: {report_dir / name}: {WRONG_REASON_PREFIX}" in r.stderr


def _top_report_with_one_failure(error_message=None):
    """Committed top.negative.json with only the first test still failing and
    the others marked passed with consistent counts."""
    report = json.loads((COMMITTED / "top.negative.json").read_text())
    first, *rest = report["tests"]
    if error_message is not None:
        first["error_message"] = error_message
    for test in rest:
        test["status"] = "passed"
        test.pop("error_type", None)
        test.pop("error_message", None)
    report["passed_count"] = len(rest)
    report["failed_count"] = 1
    return json.dumps(report)


def test_top_negative_requires_every_matching_failure(report_dir, capsys):
    """Keeping only one of the `top` group's expected failures in
    top.negative.json must be rejected even when counts agree (issue #272)."""
    r = run_checker(capsys, report_dir,
                    {"top.negative.json": _top_report_with_one_failure()})

    assert r.returncode == 1
    assert "Traceback" not in r.stderr
    assert (f"ERROR: {report_dir / 'top.negative.json'}: "
            f"failed for the wrong reason; 1 of {len(TOP_TEST_NAMES)} required") in r.stderr


@pytest.mark.parametrize("missing", ["top_le1m_addr_filter", "top_rx_phy_switch"])
def test_top_negative_rejects_one_missing_failure(report_dir, capsys, missing):
    name = "top.negative.json"
    report = json.loads((COMMITTED / name).read_text())
    tests = {test["name"]: test for test in report["tests"]}
    assert tests.keys() == TOP_TEST_NAMES
    test = tests[missing]
    test["status"] = "passed"
    del test["error_message"], test["error_type"]
    report["passed_count"] += 1
    report["failed_count"] -= 1

    r = run_checker(capsys, report_dir, {name: json.dumps(report)})

    assert r.returncode == 1
    assert (f"{len(TOP_TEST_NAMES) - 1} of {len(TOP_TEST_NAMES)} required failed tests"
            in r.stderr)


def test_top_negative_counts_distinct_failed_test_records(report_dir, capsys):
    """Repeating `expected=` once per required failure inside one failed test's
    error_message still counts as one matching failed test record."""
    repeated = "injected expectation: " + " ".join(
        f"expected={i}" for i in range(len(TOP_TEST_NAMES)))
    r = run_checker(
        capsys, report_dir,
        {"top.negative.json": _top_report_with_one_failure(repeated)},
    )

    assert r.returncode == 1
    assert "Traceback" not in r.stderr
    assert (f"ERROR: {report_dir / 'top.negative.json'}: "
            f"failed for the wrong reason; 1 of {len(TOP_TEST_NAMES)} required") in r.stderr


@pytest.mark.parametrize("name", ["top_16mhz.json", "top_16mhz.negative.json",
                                  "top_latency_16mhz.negative.json"])
def test_report_rejects_stale_elaboration(report_dir, capsys, name):
    report = json.loads((COMMITTED / name).read_text())
    report["environment"]["parameters"]["OQ_L_DIG_CYCLES"] += 2

    r = run_checker(capsys, report_dir, {name: json.dumps(report)})

    assert r.returncode == 1
    assert f"ERROR: {report_dir / name}: environment.parameters is " in r.stderr


def test_top_negative_rejects_configuration_failure(report_dir, capsys):
    name = "top_16mhz.negative.json"
    report = json.loads((COMMITTED / name).read_text())
    for test in report["tests"]:
        test["error_message"] = "configuration CLK_MHZ: got=32 expected=16"

    r = run_checker(capsys, report_dir, {name: json.dumps(report)})

    assert r.returncode == 1
    assert f"ERROR: {report_dir / name}: failed for the wrong reason; 0 of " in r.stderr


def test_top_negative_counts_duplicate_test_name_once(report_dir, capsys):
    name = "top.negative.json"
    report = json.loads((COMMITTED / name).read_text())
    report["tests"] = [report["tests"][0]] * report["test_count"]
    r = run_checker(capsys, report_dir, {name: json.dumps(report)})

    assert r.returncode == 1
    assert (f"ERROR: {report_dir / name}: "
            f"failed for the wrong reason; 1 of {len(TOP_TEST_NAMES)} required") in r.stderr


def test_le1m_tx_negative_requires_txdev_field_mismatch(report_dir, capsys):
    """LE 1M TX requires a mismatch in the `txdev` field, not just any
    `first mismatch ... expected=` report."""
    name = "le1m_tx.negative.json"
    report = json.loads((COMMITTED / name).read_text())
    for test in report["tests"]:
        if test.get("status") == "failed":
            test["error_message"] = (
                "first mismatch at record group 1 (sample 0, field bit): "
                "rtl=['0'] expected=['1']"
            )
    r = run_checker(capsys, report_dir, {name: json.dumps(report)})

    assert r.returncode == 1
    assert "Traceback" not in r.stderr
    assert f"ERROR: {report_dir / name}: {WRONG_REASON_PREFIX}" in r.stderr


@pytest.mark.parametrize("response_failed", [True, False])
def test_make_cadence_output_requires_both_xml_failures(
        capsys, monkeypatch, tmp_path, response_failed):
    names = ["top_le1m_tx", "top_le1m_response"]
    spacing_failure = "tx_dev tx_valid spacing (clk): got=[4] expected=[2]"

    def run_bench(_module, _build_dir, test_names, *, results_xml, log_file):
        assert test_names == names
        assert log_file == tmp_path / "simulation.log"
        suite_xml = ET.Element("testsuite")
        for name, failed in zip(names, (True, response_failed)):
            case = ET.SubElement(suite_xml, "testcase", name=name)
            if failed:
                ET.SubElement(case, "failure",
                              error_msg=spacing_failure + "\nassert [4] == [2]")
        ET.ElementTree(suite_xml).write(results_xml)
        return 1

    monkeypatch.setenv("TOP_CADENCE_NEGATIVE", "1")
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "cadence")
    monkeypatch.setattr(run_top, "run_bench", run_bench)

    assert run_top.main(str(tmp_path), names) == 1
    out, err = capsys.readouterr()
    if response_failed:
        assert out.splitlines() == [f"{name}: {spacing_failure}" for name in names]
        assert err == ""
    else:
        assert out == ""
        assert "top_le1m_response" in err


def test_suite_negative_criteria_cli(capsys):
    """The CLI Make invokes returns `<min_matches> <reason>` for every
    declared negative-control group and exits 2 on unknown groups."""
    for group, (_, reason, min_matches) in suite.NEGATIVE_CRITERIA.items():
        rc = suite.main(["--negative-criteria", group])
        out, err = capsys.readouterr()
        assert rc == 0
        assert err == ""
        assert out == f"{min_matches} {reason}\n"

    rc = suite.main(["--negative-criteria", "no_such_control"])
    out, err = capsys.readouterr()
    assert rc == 2
    assert out == ""
    assert "unknown negative control" in err
