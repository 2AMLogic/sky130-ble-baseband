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
import os
import signal
import time
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fv"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_post_layout as chk  # noqa: E402
import scalar_netlist  # noqa: E402

NEGATIVES = ["top_le1m_tx", "top_le1m_rx", "top_oqpsk_tx", "top_oqpsk_rx"]
TESTS = NEGATIVES + ["top_rx_phy_switch"]
REPO = chk.ROOT
HISTORY = Path("flow/pnr/records/2026-12-20-sdf")
RUN_DIR = Path("flow/build/post-layout/run.12345678")
LOGS = {"build_log": b"", "test_log": b"cocotb regression finished\n"}
REASONS = {t["name"]: t["error_message"] for t in
           json.loads((REPO / "manifests/reports/fv/top.negative.json").read_text())["tests"]}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


# A routed netlist in the flat write_verilog form, and the netlist the simulator reads.
NETLIST_BYTES = (b"module baseband_top (clk);\n input clk;\n\n wire [1:0] v ;\n\n"
                 b" cell u1 (.A(clk),\n    .Y(v [1]));\n cell u2 (.A(v [1]));\nendmodule\n")
NETLIST_SHA = _sha(NETLIST_BYTES)
SIM_BYTES = scalar_netlist.derive(NETLIST_BYTES.decode())[0].encode()
SIM_SHA = _sha(SIM_BYTES)
ODB_SHA = _sha(b"odb")


def _sdf(wires):
    delay = f"(DELAY (ABSOLUTE\n   {wires}\n  ))" if wires else ""
    return f"""(DELAYFILE
 (SDFVERSION "3.0")
 (DESIGN "baseband_top")
 (DIVIDER .)
 (TIMESCALE 1ns)
 (CELL
  (CELLTYPE "baseband_top")
  (INSTANCE)
  {delay}
 )
 (CELL
  (CELLTYPE "buffer")
  (INSTANCE u1)
  (DELAY (ABSOLUTE (IOPATH A Z (8:8:8))))
 )
)
""".encode()


SDF_BYTES = _sdf("(INTERCONNECT u1.Z u2.A (0))\n   (INTERCONNECT u2.Z out (1:2:3))")
SDF_SHA = _sha(SDF_BYTES)
SOURCES = [{"path": path, "sha256": digest, "scope": "repo"} for path, digest in zip(
    [chk.SIM_NETLIST, *chk.MODELS], [SIM_SHA, _sha(b"primitives"), _sha(b"std cells")])]
SOURCE_HASH = "sha256:" + _sha("".join(sorted(e["sha256"] for e in SOURCES)).encode())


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


PINS = chk.tool_pins(REPO)
ORACLE_FILES = {"verification/fv/bench_top_one.py": "bench wrapper\n",
                "verification/top/test_top.py": "assert post_tx_state == 3\n",
                "sim/model/le1m_tx.py": "model\n"}


def _report(test, *, positive=True, annotated=True):
    failed = not positive
    name = test if positive else test + ".negative"
    request = json.loads((REPO / chk.REQUESTS / (name + ".json")).read_text())
    request_hash = _sha(json.dumps(request, sort_keys=True, separators=(",", ":")).encode())
    return {
        "schema_version": 4, "provenance": {"klt_version": PINS["klt"], "input": {"role": "source", "content_hash": SOURCE_HASH},
                                             "request_sha256": request_hash, "sdf_sha256": SDF_SHA},
        "engine": "icarus", "hdl_toplevel": "baseband_top",
        "testbench": "bench_top_one", "status": "fail" if failed else "pass",
        "test_count": 1, "passed_count": 0 if failed else 1, "failed_count": 1 if failed else 0,
        "skipped_count": 0,
        "tests": [{"name": test, "status": "failed" if failed else "passed",
                   "error_message": REASONS[test] if failed else None}],
        "environment": {
            "sources": SOURCES,
            **{key: {"path": f"{RUN_DIR}/{name}/{file}", "scope": "repo",
                     "sha256": "sha256:" + _sha(LOGS[key])} for key, file in chk.LOG_FILES.items()},
            "random_seed": 202, "engine_version": PINS["icarus"], "cocotb_version": PINS["cocotb"],
            "env": {"TOP_GATE_LEVEL": "1", "TOP_CLK_NS": "31.25", "TOP_TEST": test,
                    **({} if positive else {"TOP_NEGATIVE": "1"})},
            "sdf": {"file": {"path": chk.SDF, "scope": "repo", "sha256": "sha256:" + SDF_SHA}, "corner": "typ", "entries": "interconnect",
                    "annotated": annotated, "partial": True, "time_unit": "1ns",
                    "dropped": {"timingcheck": {"count": 21035, "reason": "r"},
                                "iopath_interconnect_only": {"count": 303378, "reason": "r"}}},
        },
    }


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A complete evidence set under tmp_path, with the checker pointed at it."""
    _point_at(monkeypatch, tmp_path)
    # The driver declares its ignored inputs in a copy of the git index.
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    receipt = {"entries": [
        {"name": chk.NETLIST, "sha256": NETLIST_SHA, "size": len(NETLIST_BYTES)},
        {"name": chk.ODB, "sha256": ODB_SHA, "size": 3},
    ]}
    _write(tmp_path, chk.RECEIPT, receipt)
    for pin_file in ("flow/versions.mk", "requirements.txt", "verification/fv/run_post_layout.sh",
                     "flow/route_artifact.sh", chk.DERIVATION_TOOL):
        _write(tmp_path, pin_file, (REPO / pin_file).read_bytes())
    for oracle_file, text in ORACLE_FILES.items():
        _write(tmp_path, oracle_file, text)
    oracle_files = chk.oracle_digests(tmp_path)
    liberties = {"liberties": {"tt_025C_1v80": "sha256:" + _sha(b"lib")}}
    _write(tmp_path, chk.LIBERTIES, liberties)
    rules = _entry(tmp_path, chk.RULES, "# rules\n")
    models = [_entry(tmp_path, m, data) for m, data in zip(chk.MODELS, [b"primitives", b"std cells"])]
    log = b"[WARNING STA-0168]\n===SDF_EXPORT_TIMING_BEGIN===\nsetup_worst_slack_ns -2.86\n===SDF_EXPORT_TIMING_END===\n"
    _write(tmp_path, "flow/pnr/records/2026-12-20-sdf/sdf_export.log.gz", gzip.compress(log))
    scripts = {n: _sha(_write(tmp_path, HISTORY / n, "historical script " + n).read_bytes())
               for n in chk.EXPORT_SCRIPTS}
    _write(tmp_path, "flow/pnr/sdf_export.tcl", "historical script sdf_export.tcl")
    _write(tmp_path, HISTORY / "attempt.json", {"outcome": "attempt"})
    record = {
        "schema": chk.SCHEMA, "archive": str(HISTORY), "invocation": str(RUN_DIR), "route_outputs_receipt": chk.RECEIPT.as_posix(),
        "inputs": {
            "netlist": {"path": chk.NETLIST, "sha256": NETLIST_SHA, "bytes": len(NETLIST_BYTES)},
            "odb": {"path": chk.ODB, "sha256": ODB_SHA, "bytes": 3},
            "cell_models": models,
            "liberty": {"corner": "tt_025C_1v80", "file": "sky130_fd_sc_hd__tt_025C_1v80.lib", "sha256": _sha(b"lib")},
            "rcx_rules": {"path": chk.RULES.as_posix(), "sha256": rules["sha256"]},
            "pdk": {"family": "sky130", "variant": "sky130A", "revision": chk.flow_pins()["PDK_REV"], "cell_library": "sky130_fd_sc_hd"},
        },
        "sdf_export": {
            "tool": "openroad", "version": "26Q3-1510-g6cb3f2b704", "script": "flow/pnr/sdf_export.tcl",
            "extraction": "OpenRCX", "corner": "tt_025C_1v80", "clock_period_ns": 31.25,
            "setup_uncertainty_ns": 0.25, "propagated_clock": True,
            "spef": {"path": "flow/build/post-layout/baseband_top.spef", "sha256": "e" * 64, "bytes": 1},
            "sdf": {"path": chk.SDF, "sha256": SDF_SHA, "bytes": len(SDF_BYTES),
                    "interconnect": {"total": 2, "nonzero_typ": 1}},
            "sta_basis": {"setup_worst_slack_ns": -2.86, "hold_worst_slack_ns": 0.2, "setup_tns_ns": -75.5,
                          "hold_tns_ns": 0.0, "setup_violators": 48, "hold_violators": 0},
            "parasitic_annotation": {"unannotated_drivers": 2720, "partially_unannotated_drivers": 0},
            "scripts": scripts,
            "transcript": {"path": "flow/pnr/records/2026-12-20-sdf/sdf_export.log.gz", "sha256": _sha(log)},
        },
        "annotation": {"corner": "typ", "entries": "interconnect", "why": "because"},
        "oracle": {"files": oracle_files, "sha256": chk.oracle_sha256(oracle_files)},
        "runs": {},
    }
    record["simulation_netlist"] = _derivation(tmp_path)
    _write(tmp_path, HISTORY / chk.DERIVATION_ARCHIVE, record["simulation_netlist"])
    export = record["sdf_export"]
    captured = export.copy()
    captured["transcript"] = {"sha256": _sha(log)}
    _write(tmp_path, HISTORY / "export.json", {"inputs": record["inputs"], "sdf_export": captured})
    _write(tmp_path, chk.RTL_TOP, {"tests": [{"name": t} for t in TESTS]})
    runs = {}
    for test in TESTS:
        entry = {}
        for kind, name, positive in (("positive", test, True), ("negative", f"{test}.negative", False)):
            if not positive and test not in NEGATIVES:
                continue
            request = chk.REQUESTS / f"{name}.json"
            req = _write(tmp_path, request, (REPO / request).read_bytes())
            for key, file in chk.LOG_FILES.items():
                _write(tmp_path, HISTORY / name / (file + ".gz"), gzip.compress(LOGS[key]))
            rep = _write(tmp_path, f"{chk.REPORTS}/{name}.json", _report(test, positive=positive))
            entry[kind] = {
                "request": chk.REQUESTS.as_posix() + f"/{name}.json",
                "request_sha256": _sha(req.read_bytes()),
                "report": chk.REPORTS.as_posix() + f"/{name}.json",
                "report_sha256": _sha(rep.read_bytes()),
                "raw_report_sha256": _sha(rep.read_bytes()), "vpi_errors": 0,
                "oracle_sha256": chk.oracle_sha256(oracle_files),
                "sdf_corner": "typ", "sdf_entries": "interconnect", "sdf_time_unit": "1ns",
                "retained_interconnect": 2,
                "dropped": {"timingcheck": 21035, "iopath_interconnect_only": 303378},
            }
        runs[test] = entry
    record["runs"] = runs
    _write(tmp_path, chk.RECORD, record)
    manifest = {"evidence": {"7": [{"file": chk.REPORTS.as_posix() + f"/{t}.json",
                                    "content_hash": SOURCE_HASH,
                                    "report_hash": "sha256:" + runs[t]["positive"]["report_sha256"]}
                                   for t in TESTS]}}
    _write(tmp_path, chk.MANIFEST, manifest)
    return tmp_path


def _derivation(root):
    """scalar_netlist.py's record of the fixture pair; the checkout keeps neither netlist (as in CI)."""
    routed = _write(root, chk.NETLIST, NETLIST_BYTES)
    derived = _write(root, chk.SIM_NETLIST, SIM_BYTES)
    problems, counts, digests = scalar_netlist.compare(NETLIST_BYTES.decode(), SIM_BYTES.decode())
    assert not problems and counts["pins_moved"] == 2
    record = scalar_netlist.record_of(chk.NETLIST, chk.SIM_NETLIST, counts, digests)
    routed.unlink()
    derived.unlink()
    return record


def _point_at(monkeypatch, root):
    monkeypatch.setattr(chk, "ROOT", root)
    monkeypatch.chdir(root)


def _load(path):
    return json.loads(Path(path).read_text())


def _resave(path, doc):
    Path(path).write_text(json.dumps(doc, indent=2) + "\n")


def _refresh(tree, record):
    """Re-pin the record's report digests after a report edit, as a re-record would."""
    for entry in record["runs"].values():
        for run in entry.values():
            path = tree / run["report"]
            run["report_sha256"] = run["raw_report_sha256"] = _sha(path.read_bytes())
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


@pytest.fixture
def worker(tree, monkeypatch):
    """Fresh export and klt outputs alongside an already cited, historical run."""
    import publish_post_layout as publish

    monkeypatch.setattr(publish, "ROOT", tree)
    rows = [next(row for row in publish.suite.POST_LAYOUT if row["test"] == test) for test in TESTS]
    monkeypatch.setattr(publish.suite, "POST_LAYOUT", rows)
    for path in chk.REPORTS.glob("*.json"):
        if path == chk.RECORD:
            continue
        # Distinct formatting makes a parse-and-reserialize detectable.
        raw = json.dumps(_load(path), separators=(",", ":")).encode()
        _write(tree, RUN_DIR / "reports" / path.name, raw)
        _write(tree, RUN_DIR / "reports" / (path.stem + ".oracle"),
               chk.oracle_sha256(chk.oracle_digests(tree)) + "\n")
        _write(tree, RUN_DIR / "reports" / (path.stem + ".request.sha256"),
               chk.sha256(chk.REQUESTS / path.name) + "\n")
        _write(tree, RUN_DIR / "reports" / (path.stem + ".rc"),
               "3\n" if path.stem.endswith(".negative") else "0\n")
        for key, file in chk.LOG_FILES.items():
            _write(tree, RUN_DIR / path.stem / file, LOGS[key])

    # Exercise the normal export entry point with a small route and stand-in engine.
    for path in ("verification/fv/export_sdf.py", "verification/fv/check_post_layout.py",
                 "verification/fv/envelope_check.py", "flow/pnr/pdk_check.py",
                 "flow/declare_inputs.sh"):
        _write(tree, path, (REPO / path).read_bytes())
    pins = chk.flow_pins()
    pdk = tree / "pdk" / pins["PDK_VARIANT"]
    cells = pdk / "libs.ref" / pins["STD_CELL_LIB"]
    _write(pdk, ".config/nodeinfo.json", {"node": pins["PDK_VARIANT"]})
    _write(pdk, "SOURCES", f"open_pdks {pins['PDK_REV']}\n")
    _write(cells, f"lib/{pins['STD_CELL_LIB']}__{pins['LIB_CORNER']}.lib", b"lib")
    for path in chk.MODELS:
        _write(cells, "verilog/" + Path(path).name, Path(path).read_bytes())
    _write(tree, chk.NETLIST, NETLIST_BYTES)
    _write(tree, chk.ODB, b"odb")
    _write(tree, "engine.sdf", SDF_BYTES)
    _write(tree, "engine.log", gzip.decompress((REPO / HISTORY / "sdf_export.log.gz").read_bytes()))
    openroad = _write(tree, "bin/openroad", f"""#!/bin/sh
set -eu
if [ "$1" = -version ]; then echo '{pins["OPENROAD_VERSION"]}'; exit 0; fi
test -s "$3"
cp engine.sdf {chk.SDF}
printf spef > {publish.SPEF}
cat engine.log
""")
    openroad.chmod(0o755)
    monkeypatch.setenv("PATH", str(openroad.parent) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("PDK_ROOT", str(pdk.parent))
    subprocess.run(["bash", "verification/fv/run_post_layout.sh", "sdf"], check=True)
    _bind_fixture_run(publish)
    return publish


def _bind_fixture_run(worker):
    """Associate the synthetic run fixture with the just-created export."""
    receipt = _load(worker.EXPORT_RECEIPT)
    entries = [_load(chk.DERIVATION)["derived"], *receipt["inputs"]["cell_models"]]
    _write(worker.ROOT, RUN_DIR / "derivation.sha256", chk.sha256(chk.DERIVATION) + "\n")
    _write(worker.ROOT, RUN_DIR / "sources.sha256",
           "".join(f"{entry['sha256']}  {entry['path']}\n" for entry in entries))
    _write(worker.ROOT, RUN_DIR / "export.sha256", chk.sha256(worker.EXPORT_RECEIPT) + "\n")
    _write(worker.ROOT, RUN_DIR / "sdf.sha256", receipt["sdf_export"]["sdf"]["sha256"] + "\n")
    _write(worker.ROOT, worker.SCRATCH / "latest-run", str(RUN_DIR) + "\n")


def snapshot(path):
    return {f.relative_to(path): f.read_bytes() for f in path.rglob("*") if f.is_file()}


def test_publish_keeps_klt_report_bytes_and_emits_valid_citations(worker):
    history = snapshot(HISTORY)
    worker.main()
    archive = Path(_load(chk.RECORD)["archive"])
    assert archive != HISTORY
    for name in chk.EXPORT_SCRIPTS:
        assert (archive / name).read_bytes() == (worker.EXPORT / name).read_bytes()
    assert snapshot(HISTORY) == history
    for cite in _load(chk.MANIFEST)["evidence"]["7"]:
        path = Path(cite["file"])
        assert path.read_bytes() == (RUN_DIR / "reports" / path.name).read_bytes()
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


@pytest.mark.parametrize(("change", "diagnostic"), [
    (lambda block: block["routed"].update(sha256="0" * 64), "simulation_netlist.routed is not the routed netlist"),
    (lambda block: block["derived"].update(path=chk.NETLIST), f"must be a record for {chk.SIM_NETLIST}"),
    (lambda block: block.update(tool_sha256="0" * 64), "was not derived by this checkout's"),
    (lambda block: block["connectivity_sha256"].update(derived="0" * 64), "one digest for both netlists"),
    (lambda block: block["counts"].update(alias_assigns_added=0), "one scalar wire and one alias per moved"),
    (lambda block: block.update(schema="other"), "record of the simulated netlist"),
])
def test_simulated_netlist_must_be_the_recorded_derivation_of_the_routed_one(tree, capsys, change, diagnostic):
    record = _load(tree / chk.RECORD)
    change(record["simulation_netlist"])
    _resave(tree / chk.RECORD, record)
    _fails(capsys, diagnostic)


def test_record_without_a_simulated_netlist_is_refused(tree, capsys):
    record = _load(tree / chk.RECORD)
    del record["simulation_netlist"]
    _resave(tree / chk.RECORD, record)
    _fails(capsys, "record of the simulated netlist")


def test_derivation_script_or_archived_record_drift_is_refused(tree, capsys):
    with (tree / chk.DERIVATION_TOOL).open("a") as script:
        script.write("# edited after the runs\n")
    _fails(capsys, "was not derived by this checkout's")
    _write(tree, chk.DERIVATION_TOOL, (REPO / chk.DERIVATION_TOOL).read_bytes())
    assert chk.main([]) == 0
    capsys.readouterr()
    archived = _load(tree / HISTORY / chk.DERIVATION_ARCHIVE)
    archived["counts"]["pins_moved"] += 1
    _resave(tree / HISTORY / chk.DERIVATION_ARCHIVE, archived)
    _fails(capsys, f"simulation_netlist differs from {HISTORY / chk.DERIVATION_ARCHIVE}")


def test_simulated_netlist_on_disk_not_the_recorded_one_is_refused(tree, capsys):
    _write(tree, chk.SIM_NETLIST, SIM_BYTES + b"// edited\n")
    _fails(capsys, "simulation_netlist.derived")


def test_report_of_the_routed_netlist_itself_is_refused(tree, capsys):
    """A run that compiled the routed netlist, not its derivation, is not this record's run."""
    def routed(report):
        report["environment"]["sources"][0].update(path=chk.NETLIST, sha256=NETLIST_SHA)
    _edit_report(tree, TESTS[0], routed)
    _fails(capsys, "environment.sources differs from the ordered simulation netlist")


def test_publication_refuses_an_edited_simulated_netlist(worker, capsys):
    previous = snapshot(Path("manifests"))
    with Path(chk.SIM_NETLIST).open("a") as netlist:
        netlist.write("// edited after the derivation\n")
    with pytest.raises(SystemExit, match="is not the recorded derivation"):
        worker.main()
    assert snapshot(Path("manifests")) == previous


def test_sdf_on_disk_not_the_recorded_one_is_refused(tree, capsys):
    _write(tree, chk.SDF, "(DELAYFILE)\n")
    _fails(capsys, "does not hash to the recorded sha256")


@pytest.mark.parametrize("wires,unit,total", [
    ("", None, 0),
    ("(INTERCONNECT u1.Z u2.A (1:0:3) (0))", "1ns", 1),
])
def test_no_nonzero_interconnect_blocks_publication_and_offline_check(worker, capsys, wires, unit, total):
    worker.main()
    previous = snapshot(Path("manifests"))
    Path("engine.sdf").write_bytes(_sdf(wires))
    subprocess.run(["bash", "verification/fv/run_post_layout.sh", "sdf"], check=True)
    receipt = _load(worker.EXPORT_RECEIPT)
    exported = receipt["sdf_export"]["sdf"]
    assert exported["interconnect"] == {"total": total, "nonzero_typ": 0}
    attempt = _new_attempt(worker)
    assert attempt["sdf_export"]["sdf"] == exported
    assert attempt["outcome"] == "attempt"
    assert snapshot(Path("manifests")) == previous

    for path in (RUN_DIR / "reports").glob("*.json"):
        report = _load(path)
        report["provenance"]["sdf_sha256"] = exported["sha256"]
        report["environment"]["sdf"]["file"]["sha256"] = "sha256:" + exported["sha256"]
        report["environment"]["sdf"]["time_unit"] = unit
        _resave(path, report)
    with pytest.raises(SystemExit) as exc:
        worker.main()
    out = capsys.readouterr()
    assert "at least one nonzero typical delay" in f"{exc.value}\n{out.err}"
    assert snapshot(Path("manifests")) == previous

    # Assemble the same digest-bound record offline as if it had been cited.
    record = _load(chk.RECORD)
    record["sdf_export"]["sdf"] = exported
    archive = Path(record["archive"])
    (archive / "export.json").write_bytes(worker.EXPORT_RECEIPT.read_bytes())
    for runs in record["runs"].values():
        for run in runs.values():
            dest = Path(run["report"])
            dest.write_bytes((RUN_DIR / "reports" / dest.name).read_bytes())
            run["retained_interconnect"] = total
            run["sdf_time_unit"] = unit
    _refresh(worker.ROOT, record)
    shutil.rmtree(worker.SCRATCH)
    out = _fails(capsys, "at least one nonzero typical delay")
    if unit is None:
        assert "retained delay unit" in out.err


def test_missing_retained_time_unit_is_refused_with_nonzero_export(tree, capsys):
    path = chk.REPORTS / "top_le1m_tx.json"
    report = _load(path)
    del report["environment"]["sdf"]["time_unit"]
    _resave(path, report)
    record = _load(chk.RECORD)
    record["runs"]["top_le1m_tx"]["positive"]["sdf_time_unit"] = None
    _refresh(tree, record)
    _fails(capsys, "retained delay unit")


@pytest.mark.parametrize("name,reason", [
    ("zero_delay_alias_port_interconnect", "zero-delay output alias"),
    ("zero_delay_internal_bus_net_interconnect", "zero-delay internal bus bit"),
])
def test_retained_interconnect_accounts_for_zero_delay_drops(worker, capsys, name, reason):
    path = RUN_DIR / "reports" / "top_le1m_tx.json"
    report = _load(path)
    dropped = report["environment"]["sdf"]["dropped"]
    dropped[name] = {"count": 1, "reason": reason}
    _resave(path, report)
    worker.main()
    run = _load(chk.RECORD)["runs"]["top_le1m_tx"]["positive"]
    assert run["retained_interconnect"] == 1
    assert chk.main([]) == 0

    dropped[name]["count"] = 2
    _resave(path, report)
    with pytest.raises(SystemExit):
        worker.main()
    assert "fewer retained INTERCONNECT entries" in capsys.readouterr().err


def test_unknown_interconnect_drop_blocks_publication(worker, capsys):
    path = RUN_DIR / "reports" / "top_le1m_tx.json"
    report = _load(path)
    report["environment"]["sdf"]["dropped"]["zero_delay_unknown_interconnect"] = {
        "count": 1, "reason": "unknown drop class",
    }
    _resave(path, report)
    with pytest.raises(SystemExit):
        worker.main()
    assert "'zero_delay_unknown_interconnect', a class that changes or hides delay" in capsys.readouterr().err


def test_interconnect_coverage_must_match_sdf_bytes(worker, capsys):
    worker.main()
    record = _load(chk.RECORD)
    coverage = record["sdf_export"]["sdf"]["interconnect"]
    coverage["nonzero_typ"] = 2
    _resave(chk.RECORD, record)
    path = Path(record["archive"]) / "export.json"
    receipt = _load(path)
    receipt["sdf_export"]["sdf"]["interconnect"] = coverage
    _resave(path, receipt)
    _fails(capsys, "INTERCONNECT coverage differs from the SDF on disk")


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


def test_input_digest_orders_the_digests_not_the_file_names(worker, capsys):
    """klt 0.10.15 sorts the digest values; this fixture's file-name order differs."""
    by_name = [e["sha256"] for e in sorted(SOURCES, key=lambda e: e["path"])]
    assert by_name != sorted(by_name)
    name = "top_le1m_tx.json"
    report = _load(chk.REPORTS / name)
    report["provenance"]["input"]["content_hash"] = "sha256:" + _sha("".join(by_name).encode())
    for parent in (chk.REPORTS, RUN_DIR / "reports"):
        _resave(parent / name, report)
    _refresh(chk.ROOT, _load(chk.RECORD))
    _fails(capsys, "provenance.input")


@pytest.mark.parametrize(("change", "field"), [
    (lambda r: r["environment"]["sources"].reverse(), "environment.sources"),
    (lambda r: r["environment"]["sources"][0].update(path="old/other.v"), "environment.sources"),
    (lambda r: r["environment"]["sources"][2].update(sha256="0" * 64), "environment.sources"),
    (lambda r: r["provenance"].update(request_sha256="0" * 64), "provenance.request_sha256"),
    (lambda r: r["provenance"]["input"].update(content_hash="sha256:" + "0" * 64), "provenance.input"),
    (lambda r: r["tests"][0].update(status="skipped"), "expected the one test passed"),
])
def test_stale_or_inconsistent_report_refused_offline_and_at_publication(worker, capsys, change, field):
    name = "top_le1m_tx.json"
    report = _load(chk.REPORTS / name)
    change(report)
    for parent in (chk.REPORTS, RUN_DIR / "reports"):
        _resave(parent / name, report)
    _refresh(chk.ROOT, _load(chk.RECORD))
    _fails(capsys, field)
    with pytest.raises(SystemExit):
        worker.main()
    assert field in capsys.readouterr().err


@pytest.mark.parametrize(("test", "reason"), [
    ("top_le1m_rx", "le1m: STATE while receiving: got=0 expected=1"),
    ("top_oqpsk_rx", "le1m: RX_DATA octets: got='00' expected='01'"),
    ("top_le1m_rx", "le1m: RX_DATA octets: got='0042' expected='0143'"),
    ("top_le1m_tx", "tx_dev word 99: got=29 expected=30"),
    ("top_oqpsk_tx", "tx_dev word 100: got=60 expected=65"),
])
def test_control_must_reach_its_perturbation(tree, capsys, test, reason):
    path = chk.REPORTS / f"{test}.negative.json"
    report = _load(path)
    report["tests"][0]["error_message"] = reason
    _resave(path, report)
    _refresh(tree, _load(chk.RECORD))
    _fails(capsys, "failed for the wrong reason")


def test_negative_summary_must_count_the_failed_test(tree, capsys):
    path = chk.REPORTS / "top_le1m_rx.negative.json"
    report = _load(path)
    report.update(failed_count=0, skipped_count=1)
    _resave(path, report)
    _refresh(tree, _load(chk.RECORD))
    _fails(capsys, "matching summary counts")


@pytest.mark.parametrize(("filename", "data", "reason"), [
    ("build_icarus.log", None, "unreadable run log"),
    ("test_icarus.log", None, "unreadable run log"),
    ("build_icarus.log", b"different build log", "digest differs"),
    ("test_icarus.log", b"different test log", "digest differs"),
    ("test_icarus.log", b"VPI error: Could not insert intermodpath!\n" * 66, "66 VPI errors"),
    ("build_icarus.log", b"warning: Omitting $sdf_annotate", "1 SDF diagnostics"),
])
def test_failed_publication_preserves_history_and_citations(worker, capsys, filename, data, reason):
    name = "top_le1m_rx.negative"
    historical_files = snapshot(worker.RECORDS)
    prior_evidence = snapshot(Path("manifests"))
    path = RUN_DIR / name / filename
    if data is None:
        path.unlink()
    else:
        path.write_bytes(data)
        if b"VPI error" in data or b"Omitting" in data:
            # A valid log digest still cannot excuse an annotation failure.
            report_path = RUN_DIR / "reports" / (name + ".json")
            report = _load(report_path)
            key = next(k for k, v in chk.LOG_FILES.items() if v == filename)
            report["environment"][key]["sha256"] = "sha256:" + _sha(data)
            _resave(report_path, report)
    with pytest.raises(SystemExit) as exc:
        worker.main()
    assert reason in str(exc.value) + capsys.readouterr().err
    assert snapshot(worker.RECORDS) == historical_files
    assert snapshot(Path("manifests")) == prior_evidence


def test_offline_check_requires_reported_log_and_zero_vpi_errors(tree, capsys):
    name = "top_le1m_tx"
    record = _load(chk.RECORD)
    record["runs"][name]["positive"]["vpi_errors"] = 66
    _resave(chk.RECORD, record)
    _fails(capsys, "requires zero recorded VPI errors")
    record["runs"][name]["positive"]["vpi_errors"] = 0
    _resave(chk.RECORD, record)
    path = HISTORY / name / "test_icarus.log.gz"
    path.unlink()
    _fails(capsys, "unreadable test_log")
    path.write_bytes(gzip.compress(b"VPI error: Could not insert intermodpath!\n"))
    out = _fails(capsys, "test_log digest differs from the report")
    assert "1 VPI errors" in out.err


def test_report_must_name_its_own_run_log(tree, capsys):
    path = chk.REPORTS / "top_le1m_tx.json"
    report = _load(path)
    report["environment"]["test_log"]["path"] = "flow/build/post-layout/old/test_icarus.log"
    _resave(path, report)
    _refresh(tree, _load(chk.RECORD))
    _fails(capsys, "expected environment.test_log")


def test_missing_report_and_new_attempt_preserve_historical_export(worker):
    history = snapshot(HISTORY)
    (RUN_DIR / "reports" / "top_le1m_tx.json").unlink()
    with pytest.raises(SystemExit):
        worker.main()
    assert snapshot(HISTORY) == history
    prior_manifest = chk.MANIFEST.read_bytes()
    worker.main(incomplete=True)
    (new_attempt,) = set(worker.RECORDS.glob("*/attempt.json")) - {HISTORY / "attempt.json"}
    assert _load(new_attempt)["runs"]["top_le1m_tx"]["status"] == "finished_without_report"
    assert all((new_attempt.parent / n).is_file() for n in chk.EXPORT_SCRIPTS)
    assert snapshot(HISTORY) == history
    assert chk.MANIFEST.read_bytes() == prior_manifest


def test_offline_check_verifies_archived_export_scripts(tree, capsys):
    (HISTORY / "sdf_export_run.tcl").write_text("another export")
    _fails(capsys, "missing export script or digest mismatch")


def test_manifest_write_failure_restores_previous_publication(worker, monkeypatch):
    prior_manifests = snapshot(Path("manifests"))
    prior_records = snapshot(worker.RECORDS)
    replace = Path.replace

    def fail_manifest(path, target):
        if target == chk.MANIFEST:
            raise OSError("cannot replace manifest")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_manifest)
    with pytest.raises(OSError, match="cannot replace manifest"):
        worker.main()
    assert snapshot(Path("manifests")) == prior_manifests
    assert snapshot(worker.RECORDS) == prior_records


def _edit_report(tree, test, mutate):
    path = tree / chk.REPORTS / f"{test}.json"
    doc = _load(path)
    mutate(doc)
    _resave(path, doc)
    record = _load(tree / chk.RECORD)
    _refresh(tree, record)


def test_changed_bench_after_the_runs_is_refused(tree, capsys):
    (tree / "verification/top/test_top.py").write_text("assert post_tx_state == 4\n")
    _fails(capsys, "oracle does not match the bench")


def test_changed_trace_oracle_is_refused(tree, capsys):
    (tree / "sim/model/le1m_tx.py").write_text("changed model\n")
    _fails(capsys, "oracle does not match the bench")


def test_run_not_captured_against_the_recorded_oracle_is_refused(tree, capsys):
    record = _load(tree / chk.RECORD)
    record["runs"][TESTS[0]]["positive"]["oracle_sha256"] = "0" * 64
    _resave(tree / chk.RECORD, record)
    _fails(capsys, "not captured against the recorded bench and oracle digest")


@pytest.mark.parametrize("where,key,value,pin", [
    ("environment", "engine_version", "14.0", "icarus"),
    ("environment", "cocotb_version", "2.1.0", "cocotb"),
    ("provenance", "klt_version", "0.10.1", "klt")])
def test_unpinned_tool_version_is_refused(tree, capsys, where, key, value, pin):
    assert value != PINS[pin]
    _edit_report(tree, TESTS[0], lambda doc: doc[where].__setitem__(key, value))
    _fails(capsys, f"{where}.{key} is '{value}', expected the pinned '{PINS[pin]}'")


def test_unpinned_tool_version_in_a_negative_is_refused(tree, capsys):
    _edit_report(tree, NEGATIVES[0] + ".negative",
                 lambda doc: doc["environment"].__setitem__("engine_version", "14.0"))
    _fails(capsys, "environment.engine_version is '14.0'")


def test_publish_refuses_a_run_captured_against_an_older_oracle(worker, capsys):
    (worker.ROOT / "verification/top/test_top.py").write_text("assert post_tx_state == 4\n")
    with pytest.raises(SystemExit):
        worker.main()
    assert "not captured against the current bench" in capsys.readouterr().err


def test_suite_lists_tests_without_the_committed_report(monkeypatch, tmp_path):
    import suite
    assert suite.top_tests() == [t["name"] for t in
                                 json.loads((REPO / "manifests/reports/fv/top.json").read_text())["tests"]]
    monkeypatch.setattr(suite, "REPORTS_DIR", tmp_path)
    (tmp_path / "top.json").write_text("")
    assert suite.top_tests()


def test_sdf_cell_count_ignores_celltype_lines(worker):
    (worker.ROOT / chk.SDF).write_text("(DELAYFILE\n (CELL\n  (CELLTYPE \"a\")\n )\n"
                                       " (CELL\n  (CELLTYPE \"b\")\n )\n)\n")
    assert worker._sdf_counts()["cells"] == 2


def test_attempt_cannot_be_cited_even_with_current_oracles(tree, capsys):
    record = _load(chk.RECORD)
    record["outcome"] = "attempt"
    _resave(chk.RECORD, record)
    _fails(capsys, "an attempt cannot be cited")
    (tree / "verification/top/test_top.py").write_text("assert post_tx_state == 4\n")
    out = _fails(capsys, "oracle does not match the bench")
    assert "an attempt cannot be cited" in out.err


@pytest.mark.parametrize(("path", "error"), [
    (chk.RULES, "recorded rules sha256"),
    (Path(chk.SDF), "sdf_export.sdf"),
    (Path("flow/build/post-layout/baseband_top.spef"), "sdf_export.spef"),
    (Path("flow/build/post-layout/sdf_export/sdf_export.log"), "OpenROAD transcript digest mismatch"),
])
def test_changed_export_file_blocks_publication(worker, path, error):
    previous = snapshot(Path("manifests"))
    with path.open("ab") as f:
        f.write(b"changed after extraction")
    with pytest.raises(SystemExit, match=error):
        worker.main()
    assert snapshot(Path("manifests")) == previous


@pytest.mark.parametrize(("pin", "diagnostic"), [
    ("PDK_REV", "inputs.pdk differs"), ("OPENROAD_VERSION", "differs from the OpenROAD pin"),
])
def test_changed_export_pin_blocks_publication_and_offline_check(worker, capsys, pin, diagnostic):
    worker.main()
    versions = Path("flow/versions.mk")
    versions.write_text(versions.read_text().replace(chk.flow_pins()[pin], "different"))
    with pytest.raises(SystemExit, match=diagnostic):
        worker.main()
    shutil.rmtree(worker.SCRATCH)
    _fails(capsys, diagnostic)


def test_archive_retains_the_export_time_receipt(worker, capsys):
    # Publication and offline checking do not query the currently installed engine.
    Path("bin/openroad").unlink()
    worker.main()
    record = _load(chk.RECORD)
    archived = Path(record["archive"]) / "export.json"
    assert archived.read_bytes() == worker.EXPORT_RECEIPT.read_bytes()
    # Republishing or editing the citation cannot relabel the original extraction.
    chk.RULES.write_text("replacement rules\n")
    record["inputs"]["rcx_rules"]["sha256"] = chk.sha256(chk.RULES)
    _resave(chk.RECORD, record)
    _fails(capsys, "inputs or SDF export differ")


@pytest.mark.parametrize("finish", ["exit 1", "echo changed >> flow/pnr/rcx_patterns.rules; cat engine.log"])
def test_failed_export_cannot_publish_an_old_receipt(worker, finish):
    engine = Path("bin/openroad")
    engine.write_text(engine.read_text().replace("cat engine.log", finish))
    assert subprocess.run(["bash", "verification/fv/run_post_layout.sh", "sdf"]).returncode != 0
    assert not worker.EXPORT_RECEIPT.exists()
    with pytest.raises(SystemExit, match="missing .*export.json"):
        worker.main()


def test_fresh_export_after_rules_change_requires_a_new_run(worker):
    chk.RULES.write_text("new extraction rules\n")
    subprocess.run(["bash", "verification/fv/run_post_layout.sh", "sdf"], check=True)
    with pytest.raises(SystemExit, match="no run invocation matches"):
        worker.main()
    _bind_fixture_run(worker)
    worker.main()
    assert _load(chk.RECORD)["inputs"]["rcx_rules"]["sha256"] == chk.sha256(chk.RULES)
    assert chk.main([]) == 0


def _prepare_driver(worker, monkeypatch):
    """Exercise the real scheduler and output paths with deterministic klt outputs."""
    helper = "verification/fv/pilot_post_layout.py"
    _write(worker.ROOT, helper, (REPO / helper).read_bytes())
    iverilog = _write(worker.ROOT, "bin/iverilog", f"#!/bin/sh\necho 'Icarus Verilog version {PINS['icarus']}'\n")
    iverilog.chmod(0o755)
    runner = _write(worker.ROOT, "bin/uvx", f"""#!{sys.executable}
import json, os, signal, subprocess, sys, time
from pathlib import Path

if "--version" in sys.argv:
    print("klt 0.10.0")
    sys.exit(0)
req = Path(sys.argv[sys.argv.index("functional-verification") + 1])
out = Path(sys.argv[sys.argv.index("-o") + 1])
name = req.stem
test = name.removesuffix(".negative")
mode = os.environ["TEST_KLT_MODE"]
if mode == "refuse":
    print("SDF time unit 1ps cannot be represented by annotation target 1ns", file=sys.stderr)
    sys.exit(1)
if mode == "pilot-failure":
    subprocess.run(["vvp", "0"], check=True)
    while not Path("pilot-sampling").exists():
        time.sleep(0.01)
    sys.exit(1)
if mode in ("pilot", "pilot-handoff", "pilot-short"):
    out.mkdir(parents=True)
    (out / "test_icarus.log").write_text(
        "running test\\nVPI error: Could not insert intermodpath!\\n"
        "\tport1 = Y, port1_has_index = 0, port1_bit_index = 0\\n"
        "\tport2 = B1, port2_has_index = 0, port2_bit_index = 0\\n")
    (out / "klt_sdf_safe.sdf").write_text(
        "    (INTERCONNECT a.Y b.B1 (0.008:0.008:0.008) (0.008:0.008:0.008))\\n"
        "      (INTERCONNECT c.Q d.A (0.000:0.000:0.000) (0.000:0.000:0.000))\\n")
    if mode == "pilot":
        os.execvp("vvp", ["vvp", "60"])
    if mode == "pilot-short":
        probe_env = dict(os.environ, COCOTB_TEST_MODULES="klt_python_runtime_probe")
        subprocess.run(["vvp", "0"], env=probe_env, check=True)
        time.sleep(1.2)  # The runtime probe must not start the one-second budget.
    subprocess.run(["vvp", "0" if mode == "pilot-short" else "1"], check=True)
    (out / "vvp-exited").touch()
    if mode == "pilot-short":
        time.sleep(3)
        print("{{}}")
        sys.exit(0)
    time.sleep(60)
out.mkdir(parents=True)
(out / "test_icarus.log").write_text(mode + " " + name + "\\n")
(out / "klt_sdf_annotate.v").write_text(mode + " " + name + "\\n")
if mode == "interrupt":
    Path("runner-started").write_text(name)
    time.sleep(60)
failed = name.endswith(".negative") or mode == "fail"
print(json.dumps({{"status": "fail" if failed else "pass",
                  "tests": [{{"name": test, "status": "failed" if failed else "passed"}}],
                  "environment": {{"sdf": None}}}}), flush=True)
if mode == "kill-worker" and name == "top_le1m_tx":
    os.kill(os.getppid(), signal.SIGTERM)
sys.exit(3 if failed else 0)
""")
    runner.chmod(0o755)
    (worker.ROOT / "bin" / "vvp").symlink_to("/bin/sleep")
    # Generate zero-delay requests for the same small suite the worker fixture
    # publishes. The stand-in engine exercises scheduling, not the HDL itself.
    _write(worker.ROOT, "verification/fv/suite.py", f"""import json
from pathlib import Path
POST_LAYOUT = [{{"name": name}} for name in {TESTS!r}]
def post_layout_request(bench, relative_to):
    return json.loads((Path({str(chk.REQUESTS)!r}) / (bench["name"] + ".json")).read_text())
""")
    monkeypatch.setenv("PYTHON", sys.executable)
    monkeypatch.setenv("POST_LAYOUT_JOBS", "1")
    monkeypatch.setenv("TEST_KLT_MODE", "complete")


def _new_attempt(worker):
    existing = set(worker.RECORDS.glob("*/attempt.json"))
    worker.main(incomplete=True)
    (path,) = set(worker.RECORDS.glob("*/attempt.json")) - existing
    return _load(path)


@pytest.mark.parametrize("kind", ["run", "control"])
def test_interrupted_retry_archives_only_started_requests(worker, monkeypatch, kind):
    _prepare_driver(worker, monkeypatch)
    driver = ["bash", "verification/fv/run_post_layout.sh", kind]
    subprocess.run(driver, check=True)
    previous = Path((worker.SCRATCH / f"latest-{kind}").read_text().strip())
    assert len(list((previous / "reports").glob("*.rc"))) > 1

    monkeypatch.setenv("TEST_KLT_MODE", "interrupt")
    process = subprocess.Popen(driver, start_new_session=True)
    try:
        deadline = time.monotonic() + 10
        while not Path("runner-started").exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert Path("runner-started").is_file()
        started = Path("runner-started").read_text()
        current = Path((worker.SCRATCH / f"latest-{kind}").read_text().strip())
        assert current != previous
        started_digest = chk.oracle_sha256(chk.oracle_digests())
        Path("verification/top/test_top.py").write_text("changed while the worker was running\n")
        attempt = _new_attempt(worker)
        if kind == "run":
            assert attempt["invocation"] == str(current)
            rows = attempt["runs"]
        else:
            assert attempt["control_invocation"] == str(current)
            rows = {row["test"]: row for row in attempt["zero_delay_controls"]}
        assert rows[started]["status"] == "incomplete"
        assert rows[started]["oracle_sha256"] == started_digest
        assert rows[started]["oracle_verified"] is False
        assert chk.sha256(Path(rows[started]["request_snapshot"])) == rows[started]["request_sha256"]
        assert all(row["status"] == "not_started" for name, row in rows.items() if name != started)
        assert all("raw_report_sha256" not in row for name, row in rows.items() if name != started)
        log = rows[started]["test_icarus.log"]
        assert gzip.decompress(Path(log["path"]).read_bytes()) == f"interrupt {started}\n".encode()
        if kind == "run":
            wrapper = rows[started]["klt_generated"]["klt_sdf_annotate.v"]
            assert wrapper["sha256"] == _sha(f"interrupt {started}\n".encode())
            assert all("klt_generated" not in row for name, row in rows.items() if name != started)
        assert len(list((previous / "reports").glob("*.rc"))) > 1
    finally:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        process.wait(timeout=10)


def test_attempt_compares_each_control_with_the_executed_bench(worker, monkeypatch):
    _prepare_driver(worker, monkeypatch)
    driver = ["bash", "verification/fv/run_post_layout.sh"]
    control_digest = chk.oracle_sha256(chk.oracle_digests())
    subprocess.run([*driver, "control"], check=True)
    # The fixture's completed annotated runs carry the old, end-confirmed digest.
    original = _new_attempt(worker)
    for control in original["zero_delay_controls"]:
        assert control["oracle_match"][control["test"]] == "matched"

    Path("verification/top/test_top.py").write_text("assert post_tx_state == 4\n")
    run_digest = chk.oracle_sha256(chk.oracle_digests())
    assert run_digest != control_digest
    monkeypatch.setenv("TEST_KLT_MODE", "fail")
    assert subprocess.run([*driver, "run"]).returncode != 0
    attempt = _new_attempt(worker)
    for control in attempt["zero_delay_controls"]:
        name = control["test"]
        assert control["oracle_sha256"] == control_digest
        assert _load(control["raw_report"])["status"] == "pass"
        requests = {name, name + ".negative"} if name in NEGATIVES else {name}
        assert control["oracle_match"] == dict.fromkeys(requests, "unmatched")
        for request in requests:
            run = attempt["runs"][request]
            assert run["oracle_sha256"] == run_digest
            assert _load(run["raw_report"])["status"] == "fail"

    # Controls from older drivers have no measured bench identity.
    reports = Path(attempt["control_invocation"]) / "reports"
    name = TESTS[0]
    for suffix in (".oracle.start", ".oracle"):
        (reports / (name + suffix)).unlink()
    legacy = next(c for c in _new_attempt(worker)["zero_delay_controls"] if c["test"] == name)
    assert legacy["oracle_sha256"] is None
    assert legacy["oracle_match"][name] == "unknown"
    assert _load(legacy["raw_report"])["status"] == "pass"


def test_control_fails_when_one_scheduled_worker_leaves_no_exit(worker, monkeypatch):
    _prepare_driver(worker, monkeypatch)
    monkeypatch.setenv("POST_LAYOUT_JOBS", "10")
    monkeypatch.setenv("TEST_KLT_MODE", "kill-worker")
    result = subprocess.run(["bash", "verification/fv/run_post_layout.sh", "control"],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert "top_le1m_tx exit status: missing" in result.stderr
    controls = {row["test"]: row for row in _new_attempt(worker)["zero_delay_controls"]}
    interrupted = controls.pop("top_le1m_tx")
    assert interrupted["status"] == "incomplete" and "exit_code" not in interrupted
    assert interrupted["oracle_sha256"] == chk.oracle_sha256(chk.oracle_digests())
    assert interrupted["oracle_match"]["top_le1m_tx"] == "unknown"
    assert _load(interrupted["raw_report"])["status"] == "pass"
    assert set(controls) == set(TESTS) - {"top_le1m_tx"}
    assert all(row["status"] == "reported" and row["exit_code"] == 0 for row in controls.values())


def test_reexport_excludes_reports_from_old_sdf(worker):
    previous = _new_attempt(worker)
    assert previous["runs"][TESTS[0]]["status"] == "reported"
    Path("engine.sdf").write_bytes(_sdf("(INTERCONNECT u2.Z out (3:4:5))"))
    subprocess.run(["bash", "verification/fv/run_post_layout.sh", "sdf"], check=True)
    attempt = _new_attempt(worker)
    assert attempt["sdf_export"]["sdf"]["sha256"] != previous["sdf_export"]["sdf"]["sha256"]
    assert attempt["invocation"] is None
    assert all(row["status"] == "not_started" for row in attempt["runs"].values())
    assert all("raw_report_sha256" not in row for row in attempt["runs"].values())


@pytest.mark.parametrize("kind", ["run", "control"])
def test_tool_refusal_preserves_exit_and_stderr(worker, monkeypatch, kind):
    _prepare_driver(worker, monkeypatch)
    monkeypatch.setenv("TEST_KLT_MODE", "refuse")
    result = subprocess.run(["bash", "verification/fv/run_post_layout.sh", kind])
    assert result.returncode != 0
    attempt = _new_attempt(worker)
    rows = attempt["runs"].values() if kind == "run" else attempt["zero_delay_controls"]
    for row in rows:
        assert row["status"] == "tool_failed"
        assert row["exit_code"] == 1
        assert chk.sha256(Path(row["request_snapshot"])) == row["request_sha256"]
        diagnostic = row["diagnostic"]
        assert b"SDF time unit 1ps cannot be represented" in Path(diagnostic["path"]).read_bytes()
        assert chk.sha256(Path(diagnostic["path"])) == diagnostic["sha256"]
        assert "test_icarus.log" not in row


def test_vpi_diagnostics_are_grouped_by_message_and_pin_pair(worker):
    text = ("VPI error: Could not insert intermodpath!\n"
            "\tport1 = Y, port1_has_index = 0, port1_bit_index = 0\n"
            "\tport2 = B1, port2_has_index = 0, port2_bit_index = 0\n"
            "0.00ns INFO cocotb Running tests\n"
            "VPI error: Could not insert intermodpath!\n"
            "\tport1 = Y, port1_has_index = 0, port1_bit_index = 0\n"
            "\tport2 = D, port2_has_index = 0, port2_bit_index = 0\n"
            "VPI error: Could not insert intermodpath!\n"
            "\tport1 = Y, port1_has_index = 0, port1_bit_index = 0\n"
            "\tport2 = D, port2_has_index = 0, port2_bit_index = 0\n")
    assert worker.vpi_diagnostics(text) == [
        {"message": "Could not insert intermodpath!", "port1": "Y", "port2": "B1", "count": 1},
        {"message": "Could not insert intermodpath!", "port1": "Y", "port2": "D", "count": 2}]
    assert worker.vpi_diagnostics("VPI error: something else\n") == []
    assert worker.vpi_diagnostics("") == []


def test_pilot_stops_the_simulator_at_its_budget_and_records_the_stages(worker, monkeypatch):
    _prepare_driver(worker, monkeypatch)
    driver = ["bash", "verification/fv/run_post_layout.sh", "pilot", f"{chk.REQUESTS}/top_le1m_tx.json"]
    assert subprocess.run([*driver, "3601"], capture_output=True).returncode == 1
    assert not list(worker.SCRATCH.glob("run.*/reports/*.pilot.json"))
    monkeypatch.setenv("TEST_KLT_MODE", "pilot")
    subprocess.run([*driver, "1"], check=True)
    current = Path((worker.SCRATCH / "latest-run").read_text().strip())
    pilot = _load(current / "reports/top_le1m_tx.pilot.json")
    assert pilot["outcome"] == "timeout" and pilot["exit_code"] is None and pilot["budget_s"] == 1
    assert pilot["request_sha256"] == chk.sha256(chk.REQUESTS / "top_le1m_tx.json")
    assert pilot["stages"]["simulator_first_seen"] is not None and pilot["stages"]["simulator_s"] < 3
    assert pilot["tools"]["klt"] == "klt 0.10.0"
    assert not (current / "reports/top_le1m_tx.rc").is_file()
    row = _new_attempt(worker)["runs"]["top_le1m_tx"]
    assert row["status"] == "incomplete" and row["vpi_errors"] == 1
    assert row["vpi_diagnostics"] == [
        {"message": "Could not insert intermodpath!", "port1": "Y", "port2": "B1", "count": 1}]
    assert row["klt_generated"]["klt_sdf_safe.sdf"]["interconnect"] == 2
    assert row["pilot"]["outcome"] == "timeout"
    assert chk.sha256(row["pilot"]["path"]) == row["pilot"]["sha256"]


def test_pilot_sample_names_the_sdf_the_simulator_is_reading(tmp_path):
    """$sdf_annotate prints nothing while it works; the read offset is the progress there is."""
    import pilot_post_layout as pilot

    sdf = tmp_path / "klt_sdf_safe.sdf"
    sdf.write_bytes(b"x" * 10000)
    reader = subprocess.Popen(
        [sys.executable, "-c", "import sys, time\nf = open(sys.argv[1], 'rb', buffering=0)\nf.read(4096)\n"
                               "print('reading', flush=True)\ntime.sleep(60)", str(sdf)],
        stdout=subprocess.PIPE)
    try:
        reader.stdout.readline()
        assert pilot.sdf_progress(reader.pid) == {"file": "klt_sdf_safe.sdf", "offset": 4096, "bytes": 10000}
    finally:
        reader.kill()
        reader.wait()
    assert pilot.sdf_progress(reader.pid) is None
    assert pilot.sdf_progress(os.getpid()) is None

    reading = {"file": "klt_sdf_safe.sdf", "offset": 1, "bytes": 2}
    stamp = "t{}".format
    assert pilot.annotation_stage([(1, "0", 1, None), (2, "0", 1, reading), (3, "0", 1, reading)], stamp) == {
        "annotation_first_seen": "t2", "annotation_last_seen": "t3", "annotation_finished": False}
    assert pilot.annotation_stage([(1, "0", 1, reading), (2, "0", 1, None)], stamp) == {
        "annotation_first_seen": "t1", "annotation_last_seen": "t1", "annotation_finished": True}
    assert pilot.annotation_stage([(1, "0", 1, None)], stamp) == {
        "annotation_first_seen": None, "annotation_last_seen": None, "annotation_finished": None}


def test_pilot_deadline_applies_after_vvp_exits(worker, monkeypatch):
    _prepare_driver(worker, monkeypatch)
    monkeypatch.setenv("TEST_KLT_MODE", "pilot-handoff")
    req = chk.REQUESTS / "top_le1m_tx.json"
    subprocess.run(["bash", "verification/fv/run_post_layout.sh", "pilot", req, "2"],
                   check=True, timeout=10)
    current = Path((worker.SCRATCH / "latest-run").read_text().strip())
    assert (current / "top_le1m_tx/vvp-exited").is_file()
    pilot = _load(current / "reports/top_le1m_tx.pilot.json")
    assert pilot["outcome"] == "timeout"
    assert 2 <= pilot["stages"]["simulator_s"] < 4


def test_pilot_times_out_when_vvp_exits_without_a_sample(worker, monkeypatch):
    _prepare_driver(worker, monkeypatch)
    monkeypatch.setenv("TEST_KLT_MODE", "pilot-short")
    # Force every process sample to miss the brief vvp invocations.
    ps = _write(worker.ROOT, "bin/ps", "#!/bin/sh\nexit 0\n")
    ps.chmod(0o755)
    req = chk.REQUESTS / "top_le1m_tx.json"
    subprocess.run(["bash", "verification/fv/run_post_layout.sh", "pilot", req, "1"],
                   check=True, timeout=10)
    current = Path((worker.SCRATCH / "latest-run").read_text().strip())
    assert (current / "top_le1m_tx/vvp-exited").is_file()
    pilot = _load(current / "reports/top_le1m_tx.pilot.json")
    assert pilot["outcome"] == "timeout" and pilot["exit_code"] is None
    assert pilot["stages"]["simulator_started"] is not None
    assert pilot["stages"]["simulator_first_seen"] is None
    assert 1 <= pilot["stages"]["simulator_s"] < 2
    assert not pilot["simulator_samples"]
    subprocess.run(["flock", "-x", "-w", "2", worker.SCRATCH / "inputs.lock", "true"], check=True)


def test_pilot_preserves_failure_when_next_poll_is_at_the_deadline(worker, monkeypatch):
    _prepare_driver(worker, monkeypatch)
    monkeypatch.setenv("TEST_KLT_MODE", "pilot-failure")
    budget = 2
    # Release the fixture worker during sampling and defer the next supervisor
    # poll until the deadline, after observing the worker's exit in budget.
    ps = _write(worker.ROOT, "bin/ps", f"""#!{sys.executable}
import sys, time
from pathlib import Path

status = Path("/proc", sys.argv[2], "stat")
Path("pilot-sampling").touch()
wait_until = time.monotonic() + 5
while time.monotonic() < wait_until:
    if status.read_text().rsplit(")", 1)[1].split()[0] == "Z":
        break
    time.sleep(0.01)
else:
    sys.exit("fixture worker did not exit")
finished = time.monotonic()
current = Path(Path({str(worker.SCRATCH / "latest-run")!r}).read_text().strip())
launch = current / "reports/top_le1m_tx.pilot.launch"
deadline = float(launch.read_text()) + {budget}
if finished < deadline:
    Path("pilot-exited-in-budget").touch()
time.sleep(max(0, deadline - time.monotonic()))
""")
    ps.chmod(0o755)
    req = chk.REQUESTS / "top_le1m_tx.json"
    result = subprocess.run(["bash", "verification/fv/run_post_layout.sh", "pilot", req, str(budget)],
                            capture_output=True, text=True, timeout=10)
    assert Path("pilot-exited-in-budget").is_file(), result.stdout + result.stderr
    current = Path((worker.SCRATCH / "latest-run").read_text().strip())
    pilot = _load(current / "reports/top_le1m_tx.pilot.json")
    assert pilot["outcome"] == "tool_failed" and pilot["exit_code"] == 1
    assert result.returncode == 1, result.stdout + result.stderr


def test_cancelled_pilot_releases_worker_and_archives_captured_request(worker, monkeypatch):
    _prepare_driver(worker, monkeypatch)
    monkeypatch.setenv("TEST_KLT_MODE", "pilot")
    req = chk.REQUESTS / "top_le1m_tx.json"
    initial_digest = chk.sha256(req)
    process = subprocess.Popen(["bash", "verification/fv/run_post_layout.sh", "pilot", req, "60"])
    try:
        deadline = time.monotonic() + 10
        pointer = worker.SCRATCH / "latest-run"
        while time.monotonic() < deadline and process.poll() is None:
            current = Path(pointer.read_text().strip())
            samples = current / "reports/top_le1m_tx.pilot.samples"
            if samples.is_file() and samples.stat().st_size:
                break
            time.sleep(0.02)
        else:
            pytest.fail("pilot never observed vvp")

        req.write_bytes(req.read_bytes() + b"\n")
        pilot_path = current / "reports/top_le1m_tx.pilot.json"
        assert not pilot_path.exists()
        pilot_path.write_text("")  # An incomplete record left by the old writer.
        row = _new_attempt(worker)["runs"]["top_le1m_tx"]
        assert "pilot" not in row and "test_icarus.log" in row
        process.terminate()
        assert process.wait(timeout=5) == 128 + signal.SIGTERM
        subprocess.run(["flock", "-x", "-w", "2", worker.SCRATCH / "inputs.lock", "true"], check=True)
        group = (current / "reports/top_le1m_tx.pilot.pid").read_text().strip()
        states = subprocess.run(["ps", "-s", group, "-o", "stat="], capture_output=True, text=True)
        assert all(state.startswith("Z") for state in states.stdout.split())
        row = _new_attempt(worker)["runs"]["top_le1m_tx"]
        assert row["pilot"]["outcome"] == "cancelled"
        assert row["pilot"]["request_sha256"] == row["request_sha256"] == initial_digest
        assert chk.sha256(row["request_snapshot"]) == initial_digest != chk.sha256(req)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)


@pytest.mark.parametrize(("mode", "name", "command_rc", "tool_rc", "outcome"), [
    ("refuse", "top_le1m_tx", 1, 1, "tool_failed"),
    ("complete", "top_le1m_tx.negative", 0, 3, "finished"),
])
def test_pilot_applies_request_exit_convention(worker, monkeypatch, mode, name, command_rc, tool_rc, outcome):
    _prepare_driver(worker, monkeypatch)
    monkeypatch.setenv("TEST_KLT_MODE", mode)
    req = chk.REQUESTS / f"{name}.json"
    result = subprocess.run(["bash", "verification/fv/run_post_layout.sh", "pilot", req],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == command_rc
    current = Path((worker.SCRATCH / "latest-run").read_text().strip())
    pilot = _load(current / "reports" / f"{name}.pilot.json")
    assert pilot["exit_code"] == tool_rc and pilot["outcome"] == outcome
    assert pilot["stages"]["simulator_first_seen"] is None


def test_control_runs_only_the_named_tests(worker, monkeypatch):
    _prepare_driver(worker, monkeypatch)
    driver = ["bash", "verification/fv/run_post_layout.sh", "control"]
    assert subprocess.run([*driver, "top_le1m_tx", "not_a_top_test"], capture_output=True).returncode == 1
    subprocess.run([*driver, "top_le1m_tx", "top_rx_phy_switch"], check=True)
    current = Path((worker.SCRATCH / "latest-control").read_text().strip())
    assert sorted(p.stem for p in (current / "requests").glob("*.json")) == ["top_le1m_tx", "top_rx_phy_switch"]
    assert sorted(p.name[:-3] for p in (current / "reports").glob("*.rc")) == ["top_le1m_tx", "top_rx_phy_switch"]
    assert all((current / "reports" / f"{name}.rc").read_text() == "0\n"
               for name in ("top_le1m_tx", "top_rx_phy_switch"))
    rows = {row["test"]: row for row in _new_attempt(worker)["zero_delay_controls"]}
    assert [name for name, row in rows.items() if row["status"] != "not_started"] == [
        "top_le1m_tx", "top_rx_phy_switch"]
