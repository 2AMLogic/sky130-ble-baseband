"""Unit and CLI tests for verification/fv/envelope_check.py (issue #208).

Test-plan rows from the issue, each asserted on the library functions
(`check_envelope` / `check_manifest`) or on the CLI's exit code and
GitHub-Actions `::error file=<f>::...` diagnostics:

- FV envelope (tests + test_count) without a provenance block passes, whether
  the key is absent or explicitly null (both exempt)
- FV envelope with a provenance block whose klt_version matches --want-klt
  passes: the exemption is self-retiring, not a skip
- FV envelope with a mismatching klt_version, an empty provenance block, or a
  non-dict provenance block fails, naming the envelope and both versions
- an FV envelope with host paths embedded in two separate fields reports BOTH
  field paths in one run (not first-match-and-bail)
- host-path variants (leading /, embedded multi-segment, known host root,
  file:///, Windows drive) are flagged; relative paths such as
  `flow/build/fv/...` or `model_traces/tx_adv_ch37.trace` are not
- malformed FV shape (status, per-key counts, bool/negative counts, tests not
  a list, count disagreement, per-test status, a non-string per-test
  error_message) fails naming the detail; an omitted, null or string
  error_message passes
- non-FV envelopes: matching provenance passes; missing provenance block and
  mismatching klt_version fail
- manifest-level failures are loud, never a vacuous pass: unreadable JSON,
  non-object top level, missing/empty evidence map, entry without a `file`
  string, and an envelope file that is not JSON
- every FV citation requires the SHA-256 of the exact report bytes;
  missing or wrong hashes, a byte-only edit, and a host configuration
  substitution with the same RTL digest fail the signoff gate
- multiple offending envelopes are all reported before the non-zero exit
- the repo's committed manifests/sky130-ble-baseband.json passes whole
  (34 envelopes, including 22 FV reports, one STA report and seven yield
  count-entry reports) at the pin; a wrong pin flags all but the yield seven
- usage errors exit 2; check_reports.py shares the shape and host-path
  validators (no second copy of the regex, the walker or either shape table),
  suite.py shares the runner tables (run_host.CONFIGS, rtl_sources), and
  envelope_check.py imports no cocotb-reachable module

Pure Python: no simulator, no PDK, no cocotb. Carried by `make parser-test`.
"""

import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fv"))
import envelope_check  # noqa: E402

SCRIPT = Path(envelope_check.__file__).resolve()
REPO_ROOT = Path(__file__).resolve().parents[2]
COMMITTED_MANIFEST = "manifests/sky130-ble-baseband.json"
PIN = "0.10.0"


def fv_envelope(**over):
    """A well-formed functional-verification envelope; `over` wins."""
    d = {
        "schema_version": 2,
        "engine": "icarus",
        "hdl_toplevel": "baseband_top",
        "testbench": "test_top",
        "status": "pass",
        "test_count": 1,
        "passed_count": 1,
        "failed_count": 0,
        "skipped_count": 0,
        "tests": [{"name": "t0", "status": "passed"}],
    }
    d.update(over)
    return d


def provenance_envelope(version=PIN):
    return {"schema_version": 1, "kind": "generic", "status": "pass",
            "provenance": {"klt_version": version}}


def msgs(problems):
    return [m for _, m in problems]


def write_manifest(tmp_path, entries):
    """Write envelope files plus the manifest citing them. `entries` is
    {item: [(repo-relative path, envelope dict), ...]}; returns the
    manifest's path."""
    evidence = {}
    for item, envs in entries.items():
        evidence[item] = []
        for rel, d in envs:
            p = tmp_path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(d))
            citation = {"file": rel}
            if envelope_check.is_fv_envelope(d):
                citation["report_hash"] = "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()
            evidence[item].append(citation)
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True, exist_ok=True)
    m.write_text(json.dumps({"kind": "block", "evidence": evidence}))
    return m


def run_cli(capsys, monkeypatch, manifest, want=PIN, cwd=None):
    """`envelope_check.main(...)` in-process: the CLI's exit status and
    captured stdout/stderr."""
    if cwd is not None:
        monkeypatch.chdir(cwd)
    rc = envelope_check.main(["--manifest", str(manifest), "--want-klt", want])
    out, err = capsys.readouterr()
    return subprocess.CompletedProcess((), rc, out, err)


# ---------------------------------------------------------------- FV kind

def test_fv_without_provenance_passes():
    assert envelope_check.check_envelope("e.json", fv_envelope(), PIN) == []


def test_fv_with_null_provenance_passes():
    assert envelope_check.check_envelope(
        "e.json", fv_envelope(provenance=None), PIN) == []


def test_fv_with_matching_provenance_passes():
    assert envelope_check.check_envelope(
        "e.json", fv_envelope(provenance={"klt_version": PIN}), PIN) == []


def test_fv_with_mismatched_provenance_fails():
    problems = envelope_check.check_envelope(
        "e.json", fv_envelope(provenance={"klt_version": "0.8.0"}), PIN)
    assert len(problems) == 1
    assert problems[0][0] == "e.json"
    assert "provenance.klt_version is '0.8.0'" in problems[0][1]
    assert f"installed klt '{PIN}'" in problems[0][1]


@pytest.mark.parametrize("prov", [{}, "0.9.2", [], {"klt_version": None}])
def test_fv_with_provenance_lacking_klt_version_fails(prov):
    problems = envelope_check.check_envelope(
        "e.json", fv_envelope(provenance=prov), PIN)
    assert len(problems) == 1
    assert "klt_version" in problems[0][1]


def test_fv_host_paths_report_every_field():
    d = fv_envelope(
        status="fail", test_count=2, passed_count=1, failed_count=1,
        tests=[{"name": "t0", "status": "passed"},
               {"name": "t1", "status": "failed",
                "error_message": "mismatch vs /tmp/golden/le1m.bin"}],
        tool_copy="archived from /home/builder/run7",
    )
    problems = envelope_check.check_envelope("e.json", d, PIN)
    assert len(problems) == 2  # both leaks in one run, not first-and-bail
    text = msgs(problems)
    assert any("tests[1].error_message" in m for m in text)
    assert any("tool_copy" in m for m in text)
    assert all(p[0] == "e.json" for p in problems)


@pytest.mark.parametrize("bad", [
    "built at /home/builder/run7",            # known host root
    "/flow/build/fv/top.json",                # leading POSIX path
    "see icarus under /usr/local/bin/iverilog",  # embedded multi-segment
    "stored as file:///srv/evidence/top.json",   # file:/// URI
    "ran with C:\\tools\\icarus\\bin",        # Windows drive path
])
def test_host_path_variants_flagged(bad):
    problems = envelope_check.check_envelope(
        "e.json", fv_envelope(tool_copy=bad), PIN)
    assert len(problems) == 1
    assert "absolute host path" in problems[0][1]


@pytest.mark.parametrize("good", [
    "flow/build/fv/top.json",
    "model_traces/tx_adv_ch37.trace",
    "replay/case=0",
    "sha256:cfc7749b96263bd31c3f42b5c471bf756814053e847c10f3eb003417bc523d30",
    "icarus 13.0 (v13_0)",
])
def test_relative_paths_not_flagged(good):
    assert envelope_check.check_envelope(
        "e.json", fv_envelope(tool_copy=good), PIN) == []


@pytest.mark.parametrize("over,detail", [
    ({"status": "PASS"}, "status is 'PASS'"),
    ({"status": None}, "status is None"),
    ({"test_count": -1}, "test_count is -1"),
    ({"failed_count": True}, "failed_count is True"),
    ({"skipped_count": "0"}, "skipped_count is '0'"),
    ({"passed_count": None}, "passed_count is None"),
    ({"tests": {"t0": "passed"}}, "tests is"),
    ({"tests": []}, "counts disagree with tests[]"),
    ({"test_count": 2}, "counts disagree with tests[]"),
    ({"tests": [{"name": "t0", "status": "PASS"}]}, "test 't0' has status 'PASS'"),
    ({"tests": [{"name": "t0"}]}, "test 't0' has status None"),
])
def test_fv_shape_failures_name_the_detail(over, detail):
    problems = envelope_check.check_envelope("e.json", fv_envelope(**over), PIN)
    assert problems, "malformed FV envelope passed"
    assert problems[0][0] == "e.json"
    assert "not a well-formed klt functional-verification envelope" \
        in problems[0][1]
    assert detail in problems[0][1]


@pytest.mark.parametrize("bad", [
    5, 0, 2.5, True, False, ["x"], [], {"k": 1}, {},
])
def test_fv_error_message_non_string_is_named(bad):
    d = fv_envelope(status="fail", passed_count=0, failed_count=1,
                    tests=[{"name": "t0", "status": "failed",
                            "error_message": bad}])
    problems = envelope_check.check_envelope("e.json", d, PIN)
    assert len(problems) == 1
    assert problems[0][0] == "e.json"
    assert "not a well-formed klt functional-verification envelope" \
        in problems[0][1]
    assert f"test 't0' has error_message {bad!r}, expected a string or null" \
        in problems[0][1]


def test_fv_error_message_type_checked_on_every_test():
    d = fv_envelope(tests=[{"name": "t0", "status": "passed",
                            "error_message": 5}])
    problems = envelope_check.check_envelope("e.json", d, PIN)
    assert len(problems) == 1
    assert "test 't0' has error_message 5, expected a string or null" \
        in problems[0][1]


@pytest.mark.parametrize("entry", [
    {"name": "t0", "status": "failed"},
    {"name": "t0", "status": "failed", "error_message": None},
    {"name": "t0", "status": "failed", "error_message": ""},
    {"name": "t0", "status": "failed", "error_message": "tx trace mismatch"},
])
def test_fv_error_message_absent_null_or_str_passes(entry):
    d = fv_envelope(status="fail", passed_count=0, failed_count=1,
                    tests=[entry])
    assert envelope_check.check_envelope("e.json", d, PIN) == []


def test_fv_shape_reports_every_violation():
    problems = envelope_check.check_envelope(
        "e.json", fv_envelope(status="bogus", passed_count=-1,
                              tests=[{"status": "nope"}]), PIN)
    assert len(msgs(problems)) >= 3


# ------------------------------------------------------------ non-FV kind

def test_non_fv_matching_provenance_passes():
    assert envelope_check.check_envelope(
        "e.json", provenance_envelope(), PIN) == []


def test_non_fv_missing_provenance_fails():
    absent = provenance_envelope()
    del absent["provenance"]
    for d in (absent, dict(provenance_envelope(), provenance=None)):
        problems = envelope_check.check_envelope("e.json", d, PIN)
        assert len(problems) == 1
        assert "does not record a provenance.klt_version" in problems[0][1]


def test_non_fv_mismatched_provenance_fails():
    problems = envelope_check.check_envelope(
        "e.json", provenance_envelope(version="0.8.0"), PIN)
    assert len(problems) == 1
    assert "provenance.klt_version is '0.8.0'" in problems[0][1]


# ------------------------------------------------- manifest-level failures

def test_manifest_unreadable_json_is_fatal(tmp_path):
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True)
    m.write_text("{not json")
    problems, total, fv = envelope_check.check_manifest(m, PIN)
    assert total == 0 and fv == 0
    assert len(problems) == 1
    assert "unreadable" in problems[0][1]


def test_manifest_non_object_top_level_is_fatal(tmp_path):
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True)
    m.write_text("[1, 2]")
    problems, _, _ = envelope_check.check_manifest(m, PIN)
    assert "not a JSON object" in problems[0][1]


@pytest.mark.parametrize("body", [{}, {"kind": "block"}])
def test_manifest_without_evidence_never_passes_vacuously(tmp_path, body):
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True)
    m.write_text(json.dumps(body))
    problems, total, _ = envelope_check.check_manifest(m, PIN)
    assert total == 0
    assert len(problems) == 1
    assert "cites no evidence envelopes" in problems[0][1]


def test_manifest_entry_without_file_is_schema_drift(tmp_path):
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True)
    m.write_text(json.dumps({"evidence": {"5": [{"path": "x.json"}]}}))
    problems, _, _ = envelope_check.check_manifest(m, PIN)
    assert "evidence['5'] entry has no 'file' string" in problems[0][1]


def test_manifest_envelope_not_json_is_named(tmp_path):
    bad = tmp_path / "evidence" / "bad.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("not json at all")
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True)
    m.write_text(json.dumps({"evidence": {"5": [{"file": "evidence/bad.json"}]}}))
    problems, total, _ = envelope_check.check_manifest(m, PIN)
    assert total == 0
    assert problems[0][0] == "evidence/bad.json"
    assert "unreadable as JSON" in problems[0][1]


def test_manifest_missing_envelope_file_is_named(tmp_path):
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True)
    m.write_text(json.dumps({"evidence": {"9": [{"file": "gone.json"}]}}))
    problems, _, _ = envelope_check.check_manifest(m, PIN)
    assert problems[0][0] == "gone.json"


def test_every_offending_envelope_reported(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    m = write_manifest(tmp_path, {
        "10": [("envs/ten.json", provenance_envelope(version="0.8.0"))],
        "5": [("envs/ok.json", fv_envelope()),
              ("envs/leak.json", fv_envelope(tool_copy="from /home/me/run")),
              ("envs/drift.json", fv_envelope(status="bogus"))],
        "9": [("envs/nine.json", provenance_envelope())],
    })
    problems, total, fv = envelope_check.check_manifest(m, PIN)
    assert (total, fv) == (5, 3)
    assert set(p[0] for p in problems) == {"envs/ten.json", "envs/leak.json",
                                           "envs/drift.json"}
    rc = run_cli(capsys, monkeypatch, m, cwd=tmp_path)
    assert rc.returncode == 1
    for f in ("envs/ten.json", "envs/leak.json", "envs/drift.json"):
        assert f"::error file={f}::" in rc.stdout
    assert "::error file=envs/ok.json::" not in rc.stdout
    assert "FAILED" in rc.stderr


def test_cli_empty_evidence_lists_exit_1(tmp_path, monkeypatch, capsys):
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True)
    m.write_text(json.dumps({"evidence": {"5": []}}))
    rc = run_cli(capsys, monkeypatch, m, cwd=tmp_path)
    assert rc.returncode == 1
    assert "cites no evidence envelopes" in rc.stdout
    assert "OK" not in rc.stdout


@pytest.mark.parametrize("bad", [None, 7, True, [1], "text"])
def test_cli_non_object_envelope_does_not_stop_validation(tmp_path, monkeypatch,
                                                          capsys, bad):
    (tmp_path / "envs").mkdir()
    (tmp_path / "envs" / "weird.json").write_text(json.dumps(bad))
    (tmp_path / "envs" / "old.json").write_text(
        json.dumps(provenance_envelope(version="0.8.0")))
    m = tmp_path / "manifests" / "block.json"
    m.parent.mkdir(parents=True)
    m.write_text(json.dumps({"evidence": {"5": [
        {"file": "envs/weird.json"}, {"file": "envs/old.json"}]}}))
    rc = run_cli(capsys, monkeypatch, m, cwd=tmp_path)
    assert rc.returncode == 1
    assert "Traceback" not in rc.stderr
    assert "::error file=envs/weird.json::" in rc.stdout
    assert "::error file=envs/old.json::" in rc.stdout


# ----------------------------------------------------------- happy paths

def test_manifest_mixed_kinds_pass(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    m = write_manifest(tmp_path, {
        "10": [("envs/ten.json", provenance_envelope())],
        "5": [("envs/fv.json", fv_envelope()),
              ("envs/fvp.json", fv_envelope(provenance={"klt_version": PIN}))],
        "9": [("envs/nine.json", provenance_envelope())],
    })
    problems, total, fv = envelope_check.check_manifest(m, PIN)
    assert problems == []
    assert (total, fv) == (4, 2)
    rc = run_cli(capsys, monkeypatch, "manifests/block.json", cwd=tmp_path)
    assert rc.returncode == 0
    assert "envelope-check OK: 4 envelope(s)" in rc.stdout
    assert "2 functional-verification, 2 provenance-pinned" in rc.stdout
    assert f"match klt {PIN}" in rc.stdout


def test_committed_manifest_passes_at_the_pin(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    problems, total, fv = envelope_check.check_manifest(
        COMMITTED_MANIFEST, PIN)
    assert problems == []
    assert (total, fv) == (34, 22)
    # The one real CLI run, through the script's own `__main__` entry point.
    rc = subprocess.run(
        [sys.executable, str(SCRIPT), "--manifest", COMMITTED_MANIFEST,
         "--want-klt", PIN],
        capture_output=True, text=True, cwd=REPO_ROOT)
    assert rc.returncode == 0
    assert "envelope-check OK: 34 envelope(s)" in rc.stdout
    assert "(22 functional-verification, 5 provenance-pinned)" in rc.stdout
    assert "7 yield count-entry report(s)" in rc.stdout


FV_PROVENANCE = "0.10.0"  # the release whose klt functional-verification writes the block (#5550)


def test_host_report_substitution_fails_byte_pin(tmp_path, monkeypatch, capsys):
    # Both authentic reports record the same RTL digest, but exercise distinct
    # configurations. The signoff gate must check the bytes of each citation.
    manifest = json.loads((REPO_ROOT / COMMITTED_MANIFEST).read_text())
    citations = [e for e in manifest["evidence"]["5"]
                 if Path(e["file"]).name in ("host_d288_c32.json", "host_d5_c16.json")]
    assert len(citations) == 2
    assert citations[0]["content_hash"] == citations[1]["content_hash"]
    for citation in citations:
        path = Path(citation["file"])
        copy = tmp_path / path
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes((REPO_ROOT / path).read_bytes())
    m = tmp_path / "block.json"
    m.write_text(json.dumps({"evidence": {"5": citations}}))
    rc = run_cli(capsys, monkeypatch, m, cwd=tmp_path)
    assert rc.returncode == 0

    reports = tmp_path / "manifests/reports/fv"
    (reports / "host_d5_c16.json").write_bytes(
        (reports / "host_d288_c32.json").read_bytes())
    rc = run_cli(capsys, monkeypatch, m, cwd=tmp_path)
    assert rc.returncode == 1
    assert "::error file=manifests/reports/fv/host_d5_c16.json::" in rc.stdout
    assert "report_hash" in rc.stdout


@pytest.mark.parametrize("bad_hash", [None, "", "sha256:" + "0" * 64])
def test_fv_citation_rejects_missing_or_wrong_report_hash(tmp_path, monkeypatch,
                                                         bad_hash):
    monkeypatch.chdir(tmp_path)
    report = fv_envelope(provenance={"klt_version": PIN})
    m = write_manifest(tmp_path, {"5": [("envs/fv.json", report)]})
    manifest = json.loads(m.read_text())
    citation = manifest["evidence"]["5"][0]
    if bad_hash is None:
        del citation["report_hash"]
    else:
        citation["report_hash"] = bad_hash
    m.write_text(json.dumps(manifest))
    problems, total, fv = envelope_check.check_manifest(m, PIN)
    assert (total, fv) == (1, 1)
    assert len(problems) == 1
    assert problems[0][0] == "envs/fv.json"
    assert "report_hash" in problems[0][1]


def test_fv_citation_hashes_exact_report_bytes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    m = write_manifest(tmp_path, {"5": [("envs/fv.json", fv_envelope())]})
    report = tmp_path / "envs/fv.json"
    report.write_bytes(report.read_bytes() + b"\n")
    problems, _, _ = envelope_check.check_manifest(m, PIN)
    assert len(problems) == 1
    assert "report_hash" in problems[0][1]


def test_committed_manifest_rejects_wrong_pin(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    problems, total, _ = envelope_check.check_manifest(
        COMMITTED_MANIFEST, "0.8.0")
    assert total == 34
    manifest = json.loads(Path(COMMITTED_MANIFEST).read_text())
    item5 = {c["file"] for c in manifest["evidence"]["5"]}
    assert len(item5) == 23
    assert {p[0] for p in problems} == {
        "manifests/item1-attestation.json",
        "manifests/item2-attestation.json",
        "manifests/item9-attestation.json",
        "manifests/item10-attestation.json",
    } | item5


def test_committed_fv_reports_carry_the_pinned_provenance(monkeypatch):
    manifest = json.loads((REPO_ROOT / COMMITTED_MANIFEST).read_text())
    fv = [c["file"] for c in manifest["evidence"]["5"]
          if c["file"].startswith("manifests/reports/fv/")]
    assert len(fv) == 22
    for f in fv:
        assert json.loads((REPO_ROOT / f).read_text())["provenance"]["klt_version"] == FV_PROVENANCE, f


# -------------------------------------------------------------------- CLI

def test_cli_usage_errors_exit_2(tmp_path, capsys):
    m = write_manifest(tmp_path, {"5": [("envs/fv.json", fv_envelope())]})
    for argv in ([], ["--manifest", str(m)],
                 ["--want-klt", PIN],
                 ["--manifest", str(m), "--want-klt"],
                 ["--manifest", str(m), "--want-klt", PIN, "--bonus"]):
        assert envelope_check.main(argv) == 2, argv
        assert "usage:" in capsys.readouterr().err


# ---------------------------------------------- single source of truth

def _parsed(name):
    return ast.parse((SCRIPT.parent / name).read_text())


def _imported_modules(tree):
    """The modules `tree` imports with `import x`."""
    return {a.name for node in ast.walk(tree) if isinstance(node, ast.Import)
            for a in node.names}


def _imported_names(tree, module):
    """The names `tree` imports from `module` with `from module import x`."""
    return {n.name for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == module
            for n in node.names}


def _attributes(tree):
    """Every `name.attr` reference in `tree`."""
    return {(node.value.id, node.attr) for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)}


def _literals(tree):
    """The string sets of every tuple and list literal in `tree`."""
    return {frozenset(e.value for e in node.elts
                      if isinstance(e, ast.Constant))
            for node in ast.walk(tree)
            if isinstance(node, (ast.Tuple, ast.List))}


def _assigns(tree, name):
    """The right-hand sides assigned to the plain name `name`."""
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == name
                    for t in node.targets)]


def test_check_reports_imports_the_shared_copies():
    tree = _parsed("check_reports.py")
    imported = _imported_names(tree, "envelope_check")
    assert {"fv_shape_problems", "host_path_problems", "is_count"} <= imported
    # shared directly: the regex, the walker and the private names stay here
    assert not imported & {"_ABS_HOST_PATH_RE", "_walk_strings",
                           "_fv_shape_problems", "_host_path_problems"}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not names & {"_walk_strings", "_ABS_HOST_PATH_RE"}
    defined = {node.name for node in ast.walk(tree)
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert not defined & {"_walk_strings", "fv_shape_problems",
                          "host_path_problems"}
    assigned = {t.id for node in ast.walk(tree)
                if isinstance(node, ast.Assign)
                for t in node.targets if isinstance(t, ast.Name)}
    assert "_ABS_HOST_PATH_RE" not in assigned
    # no second copy of either invariant: no local host-path pattern is
    # compiled, and neither shape table (the klt count keys, the per-test
    # statuses) is enumerated in check_reports.py
    calls = [node.func.attr for node in ast.walk(tree)
             if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute)]
    assert "compile" not in calls
    literals = _literals(tree)
    assert frozenset({"test_count", "passed_count", "failed_count",
                      "skipped_count"}) not in literals
    assert frozenset({"passed", "failed", "skipped"}) not in literals


def test_suite_shares_the_runner_tables():
    """suite.py declares no host configuration of its own: the host rows are
    run_host.CONFIGS under the runner's d<depth>_c<clocks> names, and the mac
    modules come from rtl_sources like every other block."""
    tree = _parsed("suite.py")
    assert "run_host" in _imported_modules(tree)
    assert "block_modules" in _imported_names(tree, "rtl_sources")
    assert ("run_mac", "block_modules") not in _attributes(tree)
    host_configs = _assigns(tree, "HOST_CONFIGS")
    assert len(host_configs) == 1
    assert ("run_host", "CONFIGS") in _attributes(host_configs[0])
    dict_keys = {k.value for node in ast.walk(tree)
                 if isinstance(node, ast.Dict)
                 for k in node.keys if isinstance(k, ast.Constant)}
    assert not dict_keys & {"FIFO_DEPTH", "CLK_PER_US"}


def test_envelope_check_stays_cocotb_free():
    tree = ast.parse(SCRIPT.read_text())
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module.split(".")[0])
    assert not (modules & {"suite", "check_reports", "cocotb", "numpy"})


# -- klt yield count-entry reports (issue #395) -------------------------------

YIELD_REPORT = "manifests/reports/yield/per_snr.json"


def yield_citation():
    manifest = json.loads((REPO_ROOT / COMMITTED_MANIFEST).read_text())
    return next(e for e in manifest["evidence"]["6"] if e["file"] == YIELD_REPORT)


def run_yield(tmp_path, monkeypatch, edit=lambda d: None, **cite):
    """check_manifest over a copy of one committed report and its document."""
    d = json.loads((REPO_ROOT / YIELD_REPORT).read_text())
    edit(d)
    for rel, text in ((YIELD_REPORT, json.dumps(d)),
                      (d["samples"], (REPO_ROOT / d["samples"]).read_text())):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    good = "sha256:" + hashlib.sha256(
        (tmp_path / YIELD_REPORT).read_bytes()).hexdigest()
    entry = {**yield_citation(), "report_hash": good, **cite}
    (tmp_path / "block.json").write_text(json.dumps({"evidence": {"6": [entry]}}))
    monkeypatch.chdir(tmp_path)
    return [m for _, m in envelope_check.check_manifest("block.json", PIN)[0]]


def test_yield_count_report_passes_without_provenance(tmp_path, monkeypatch):
    assert run_yield(tmp_path, monkeypatch) == []


@pytest.mark.parametrize("edit, cite, needle", [
    (lambda d: d["source"]["provenance"]["builder"].update(
        yield_source_commit="0" * 40), {}, "source.provenance.builder"),
    (lambda d: d["source"].update(provenance=None), {}, "source.provenance.builder"),
    (lambda d: d.update(limits="/home/u/limits.json"), {}, "absolute host path"),
    (lambda d: d.update(status="error"), {}, "status is"),
    (lambda d: None, {"content_hash": "sha256:0"}, "content_hash"),
    (lambda d: None, {"report_hash": "sha256:0"}, "report_hash"),
    # A sample-measurement report is not exempt from the provenance block.
    (lambda d: d.update(measurement_count=1), {}, "provenance.klt_version"),
    # Nor is a count report once it carries a provenance block off the pin.
    (lambda d: d.update(provenance={"klt_version": "0.0.0"}), {}, "re-attest"),
])
def test_yield_count_report_rejections(tmp_path, monkeypatch, edit, cite, needle):
    problems = run_yield(tmp_path, monkeypatch, edit, **cite)
    assert any(needle in m for m in problems), problems
