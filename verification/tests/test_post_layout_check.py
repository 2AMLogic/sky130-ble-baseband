"""Controls for verification/fv/check_post_layout.py (issue #44).

A synthetic but complete item-7 evidence set -- receipt, Liberty record,
rules, SDF-export record, requests, per-test reports, block manifest -- over
a tmp_path tree, with the checker's module paths pointed at it. The set
passes; then one aspect is broken at a time and each must fail naming the
cause: a zero-delay report (`annotated: false`), a failed or skipped positive,
a stale report (bytes no longer the recorded digest), a missing negative
control, a request the record did not hash, an SDF on disk that is not the
recorded one, a record that does not bind the netlist to the receipt, and a
manifest whose item-7 citation or content hash is wrong. Every failure path
exits 1 with no traceback.
"""

import gzip
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fv"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_post_layout as chk  # noqa: E402

NEGATIVES = ["top_le1m_tx", "top_le1m_rx", "top_oqpsk_tx", "top_oqpsk_rx"]
TESTS = NEGATIVES + ["top_rx_phy_switch"]
SOURCE_HASH = "sha256:" + "f" * 64
NETLIST_SHA = "a" * 64
ODB_SHA = "b" * 64
SDF_SHA = "c" * 64


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        data = json.dumps(data, indent=2) + "\n"
    if isinstance(data, str):
        data = data.encode()
    path.write_bytes(data)
    return path


def _entry(root, rel, data=b""):
    _write(root, rel, data)
    return {"path": rel, "sha256": _sha(data if isinstance(data, bytes) else data.encode()),
            "bytes": len(data) if isinstance(data, bytes) else len(data.encode())}


def _report(test, *, positive=True, annotated=True):
    failed = not positive
    return {
        "schema_version": 4, "provenance": {"input": {"content_hash": SOURCE_HASH}},
        "engine": "icarus", "hdl_toplevel": "baseband_top",
        "testbench": "bench_top_one", "status": "fail" if failed else "pass",
        "test_count": 1, "passed_count": 0 if failed else 1, "failed_count": 1 if failed else 0,
        "skipped_count": 0,
        "tests": [{"name": test, "status": "failed" if failed else "passed",
                   "error_message": "x: got=1 expected=2" if failed else None}],
        "environment": {
            "random_seed": 202,
            "env": {"TOP_GATE_LEVEL": "1", "TOP_CLK_NS": "31.25", "TOP_TEST": test,
                    **({} if positive else {"TOP_NEGATIVE": "1"})},
            "sdf": {"file": {"path": chk.SDF, "scope": "repo", "sha256": "sha256:" + SDF_SHA}, "corner": "typ", "entries": "interconnect",
                    "annotated": annotated, "partial": True,
                    "dropped": {"timingcheck": {"count": 21035, "reason": "r"},
                                "iopath_interconnect_only": {"count": 303378, "reason": "r"}}},
        },
    }


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A complete evidence set under tmp_path, with the checker pointed at it."""
    _point_at(monkeypatch, tmp_path)
    receipt = {"entries": [
        {"name": chk.NETLIST, "sha256": NETLIST_SHA, "size": 10},
        {"name": chk.ODB, "sha256": ODB_SHA, "size": 20},
    ]}
    _write(tmp_path, chk.RECEIPT, receipt)
    liberties = {"liberties": {"tt_025C_1v80": "sha256:" + "d" * 64}}
    _write(tmp_path, chk.LIBERTIES, liberties)
    rules = _entry(tmp_path, chk.RULES, "# rules\n")
    models = [_entry(tmp_path, m, "// model\n") for m in chk.MODELS]
    log = b"[WARNING STA-0168]\n===SDF_EXPORT_TIMING_BEGIN===\nsetup_worst_slack_ns -2.86\n===SDF_EXPORT_TIMING_END===\n"
    _write(tmp_path, "flow/pnr/records/2026-12-20-sdf/sdf_export.log.gz", gzip.compress(log))
    record = {
        "schema": chk.SCHEMA, "route_outputs_receipt": chk.RECEIPT.as_posix(),
        "inputs": {
            "netlist": {"path": chk.NETLIST, "sha256": NETLIST_SHA, "bytes": 10},
            "odb": {"path": chk.ODB, "sha256": ODB_SHA, "bytes": 20},
            "cell_models": models,
            "liberty": {"corner": "tt_025C_1v80", "file": "sky130_fd_sc_hd__tt_025C_1v80.lib", "sha256": "d" * 64},
            "rcx_rules": {"path": chk.RULES.as_posix(), "sha256": rules["sha256"]},
            "pdk": {"family": "sky130", "variant": "sky130A", "revision": "f6eeac", "cell_library": "sky130_fd_sc_hd"},
        },
        "sdf_export": {
            "tool": "openroad", "version": "26Q3-1510-g6cb3f2b704", "script": "flow/pnr/sdf_export.tcl",
            "extraction": "OpenRCX", "corner": "tt_025C_1v80", "clock_period_ns": 31.25,
            "setup_uncertainty_ns": 0.25, "propagated_clock": True,
            "spef": {"path": "flow/build/post-layout/baseband_top.spef", "sha256": "e" * 64, "bytes": 1},
            "sdf": {"path": chk.SDF, "sha256": SDF_SHA, "bytes": 1},
            "sta_basis": {"setup_worst_slack_ns": -2.86, "hold_worst_slack_ns": 0.2, "setup_tns_ns": -75.5,
                          "hold_tns_ns": 0.0, "setup_violators": 48, "hold_violators": 0},
            "parasitic_annotation": {"unannotated_drivers": 2720, "partially_unannotated_drivers": 0},
            "transcript": {"path": "flow/pnr/records/2026-12-20-sdf/sdf_export.log.gz", "sha256": _sha(log)},
        },
        "annotation": {"corner": "typ", "entries": "interconnect", "why": "because"},
        "runs": {},
    }
    _write(tmp_path, chk.RTL_TOP, {"tests": [{"name": t} for t in TESTS]})
    runs = {}
    for test in TESTS:
        entry = {}
        for kind, name, positive in (("positive", test, True), ("negative", f"{test}.negative", False)):
            if not positive and test not in NEGATIVES:
                continue
            req = _write(tmp_path, f"{chk.REQUESTS}/{name}.json", {"test": test})
            rep = _write(tmp_path, f"{chk.REPORTS}/{name}.json", _report(test, positive=positive))
            entry[kind] = {
                "request": chk.REQUESTS.relative_to(tmp_path).as_posix() + f"/{name}.json",
                "request_sha256": _sha(req.read_bytes()),
                "report": chk.REPORTS.relative_to(tmp_path).as_posix() + f"/{name}.json",
                "report_sha256": _sha(rep.read_bytes()),
                "raw_report_sha256": "9" * 64, "vpi_errors": 1, "dropped": {"timingcheck": 21035},
            }
        runs[test] = entry
    record["runs"] = runs
    _write(tmp_path, chk.RECORD, record)
    manifest = {"evidence": {"7": [{"file": chk.REPORTS.relative_to(tmp_path).as_posix() + f"/{t}.json",
                                    "content_hash": SOURCE_HASH,
                                    "report_hash": "sha256:" + runs[t]["positive"]["report_sha256"]}
                                   for t in TESTS]}}
    _write(tmp_path, chk.MANIFEST, manifest)
    return tmp_path


def _point_at(monkeypatch, root):
    monkeypatch.setattr(chk, "ROOT", root)
    for name in ("RECORD", "REPORTS", "REQUESTS", "RECEIPT", "LIBERTIES", "RULES", "MANIFEST",
                 "RTL_TOP"):
        monkeypatch.setattr(chk, name, root / getattr(chk, name))


def _load(path):
    return json.loads(Path(path).read_text())


def _resave(path, doc):
    Path(path).write_text(json.dumps(doc, indent=2) + "\n")


def _refresh(tree, record):
    """Re-pin the record's report digests after a report edit, as a re-record would."""
    for test, entry in record["runs"].items():
        for kind, run in entry.items():
            path = tree / run["report"]
            run["report_sha256"] = _sha(path.read_bytes())
    _resave(tree / chk.RECORD, record)
    manifest = _load(tree / chk.MANIFEST)
    for cite in manifest["evidence"]["7"]:
        cite["report_hash"] = "sha256:" + _sha((tree / cite["file"]).read_bytes())
    _resave(tree / chk.MANIFEST, manifest)


def _fails(capsys, fragment):
    rc = chk.main([])
    out = capsys.readouterr()
    assert rc == 1
    assert fragment in out.err, out.err
    assert "Traceback" not in out.err
    return out


def test_complete_set_passes(tree, capsys):
    assert chk.main([]) == 0
    out = capsys.readouterr().out
    assert "post-layout OK" in out and "5 top tests passed" in out


def test_publish_keeps_klt_report_bytes_and_emits_valid_citations(tree, monkeypatch):
    import publish_post_layout as publish

    monkeypatch.chdir(tree)
    monkeypatch.setattr(publish, "ROOT", tree)
    monkeypatch.setattr(chk, "REQUESTS", chk.REQUESTS.relative_to(tree))
    record = _load(chk.RECORD)
    monkeypatch.setattr(publish, "export_record", lambda: {
        "inputs": record["inputs"], "sdf_export": record["sdf_export"]})
    rows = [next(row for row in publish.suite.POST_LAYOUT if row["test"] == test) for test in TESTS]
    monkeypatch.setattr(publish.suite, "POST_LAYOUT", rows)

    for path in chk.REPORTS.glob("*.json"):
        if path != chk.RECORD:
            # Distinct formatting makes a parse-and-reserialize detectable.
            raw = json.dumps(_load(path), separators=(",", ":")).encode()
            _write(tree, publish.SCRATCH / "reports" / path.name, raw)
            path.unlink()
    _resave(chk.MANIFEST, {"evidence": {}})
    publish.main()

    for cite in _load(chk.MANIFEST)["evidence"]["7"]:
        path = tree / cite["file"]
        assert path.read_bytes() == (publish.SCRATCH / "reports" / path.name).read_bytes()
    assert chk.main([]) == 0


def test_zero_delay_report_is_not_evidence(tree, capsys):
    rep_path = tree / chk.REPORTS / f"{TESTS[0]}.json"
    rep = _load(rep_path)
    rep["environment"]["sdf"]["annotated"] = False
    _resave(rep_path, rep)
    _refresh(tree, _load(tree / chk.RECORD))
    _fails(capsys, "environment.sdf.annotated is False")


def test_null_sdf_block_is_refused(tree, capsys):
    rep_path = tree / chk.REPORTS / f"{TESTS[0]}.json"
    rep = _load(rep_path)
    rep["environment"]["sdf"] = None
    _resave(rep_path, rep)
    _fails(capsys, "environment.sdf is None")


def test_full_population_is_refused(tree, capsys):
    rep_path = tree / chk.REPORTS / f"{TESTS[0]}.json"
    rep = _load(rep_path)
    rep["environment"]["sdf"]["entries"] = "all"
    rep["environment"]["sdf"]["dropped"] = {"timingcheck": {"count": 3, "reason": "r"}}
    _resave(rep_path, rep)
    _refresh(tree, _load(tree / chk.RECORD))
    _fails(capsys, "environment.sdf.entries is 'all'")


def test_failed_positive_is_refused(tree, capsys):
    rep_path = tree / chk.REPORTS / f"{TESTS[0]}.json"
    _resave(rep_path, _report(TESTS[0], positive=False))
    _refresh(tree, _load(tree / chk.RECORD))
    _fails(capsys, "expected the one test passed")


def test_skipped_test_is_refused(tree, capsys):
    rep_path = tree / chk.REPORTS / f"{TESTS[0]}.json"
    rep = _load(rep_path)
    rep["test_count"], rep["passed_count"], rep["skipped_count"] = 2, 1, 1
    rep["tests"].append({"name": "other", "status": "skipped", "error_message": None})
    _resave(rep_path, rep)
    _refresh(tree, _load(tree / chk.RECORD))
    _fails(capsys, "expected exactly")


def test_wrong_sdf_file_digest_is_refused(tree, capsys):
    path = tree / chk.REPORTS / f"{TESTS[0]}.json"
    rep = _load(path)
    rep["environment"]["sdf"]["file"]["sha256"] = "sha256:" + "0" * 64
    _resave(path, rep)
    _refresh(tree, _load(tree / chk.RECORD))
    _fails(capsys, "environment.sdf.file")


def test_stale_report_bytes_are_refused(tree, capsys):
    rep_path = tree / chk.REPORTS / f"{TESTS[0]}.json"
    rep = _load(rep_path)
    rep["environment"]["random_seed"] = 7
    _resave(rep_path, rep)
    _fails(capsys, "committed bytes hash to")


def test_missing_negative_control_is_refused(tree, capsys):
    (tree / chk.REPORTS / f"{TESTS[0]}.negative.json").unlink()
    _fails(capsys, "unreadable")


def test_negative_for_the_wrong_reason_is_refused(tree, capsys):
    rep_path = tree / chk.REPORTS / f"{TESTS[0]}.negative.json"
    rep = _load(rep_path)
    rep["tests"][0]["error_message"] = "timeout"
    _resave(rep_path, rep)
    _refresh(tree, _load(tree / chk.RECORD))
    _fails(capsys, "failed for the wrong reason")


def test_request_drift_is_refused(tree, capsys):
    (tree / chk.REQUESTS / f"{TESTS[0]}.json").write_text("{}\n")
    _fails(capsys, "request bytes hash to")


def test_record_not_bound_to_the_receipt_is_refused(tree, capsys):
    record = _load(tree / chk.RECORD)
    record["inputs"]["netlist"]["sha256"] = "0" * 64
    _resave(tree / chk.RECORD, record)
    _fails(capsys, "is not the bytes")


def test_sdf_on_disk_not_the_recorded_one_is_refused(tree, capsys):
    _write(tree, chk.SDF, "(DELAYFILE)\n")
    _fails(capsys, "does not hash to the recorded sha256")


def test_manifest_citation_or_hash_drift_is_refused(tree, capsys):
    manifest = _load(tree / chk.MANIFEST)
    manifest["evidence"]["7"][0]["content_hash"] = "sha256:" + "0" * 64
    _resave(tree / chk.MANIFEST, manifest)
    _fails(capsys, "content_hash")
    manifest["evidence"]["7"][0]["content_hash"] = SOURCE_HASH
    del manifest["evidence"]["7"][0]["report_hash"]
    _resave(tree / chk.MANIFEST, manifest)
    _fails(capsys, "report_hash")
    manifest["evidence"]["7"] = manifest["evidence"]["7"][:1]
    _resave(tree / chk.MANIFEST, manifest)
    _fails(capsys, "evidence.7 must cite exactly")


def test_undeclared_report_is_refused(tree, capsys):
    _write(tree, f"{chk.REPORTS}/extra.json", {})
    _fails(capsys, "not declared by the post-layout record")


def test_missing_record_is_refused(tmp_path, monkeypatch, capsys):
    _point_at(monkeypatch, tmp_path)
    _fails(capsys, "unreadable")
