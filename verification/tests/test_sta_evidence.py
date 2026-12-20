"""Controls for the STA evidence checker under flow/sta/.

`sta_check.py` is driven on a minimal `klt sta` response of each geometry
kind: the positive control passes, and each negative control changes one
thing a stale, mis-pinned or mis-cited report could carry and must be named
by the failure: the tool pins, the PDK identity, the artifact digest the
route-outputs receipt gives, the corner set and its order, the section-2
constraints the report must echo, the deck identities and an absolute host
path. The two committed requests are checked against the same policy so an
edited request cannot relax a constraint unnoticed, the citation rule is
driven on a manifest (a netlist estimate that closes timing is never
citable), and the record rule on the report's own bytes.
"""

import copy
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FLOW_STA = ROOT / "flow" / "sta"
sys.path.insert(0, str(FLOW_STA))
import sta_check  # noqa: E402

CORNERS = list(sta_check.USED_CORNERS)
DEF_SHA = "453883fc6456d8d50b7c3c55666d5f22328004bb7a7aa834a547fef6e197bb0f"
VERILOG_SHA = "11953b6029b9454f81386f546f5be4b225e026460eaee8613b36325431af905e"
LIBERTIES = {corner: "sha256:" + hashlib.sha256(corner.encode()).hexdigest() for corner in CORNERS}

REQUEST = {
    "schema": "klt.sta.request/1",
    "def": "../build/pnr/out/baseband_top.def",
    "hdl_toplevel": "baseband_top",
    "geometry_source": "routed",
    "pdk": {"cell_library": "sky130_fd_sc_hd", "corners": CORNERS},
    "constraints": {
        "clock_port": "clk",
        "clock_period_ns": 31.25,
        "clock_uncertainty_ns": {"setup_ns": 0.25},
        "propagated_clock": True,
    },
}
ESTIMATE = {
    "schema": "klt.sta.request/1",
    "verilog": "../build/pnr/out/baseband_top.v",
    "hdl_toplevel": "baseband_top",
    "geometry_source": "netlist_estimate",
    "pdk": {"cell_library": "sky130_fd_sc_hd", "corners": CORNERS},
    "constraints": {
        "clock_port": "clk",
        "clock_period_ns": 31.25,
        "clock_uncertainty_ns": {"setup_ns": 0.25},
        "wire_load_model": "Small",
        "wire_load_mode": "top",
    },
}


def _changed(obj, **path):
    """A deep copy of obj with each dotted path set to its value."""
    obj = copy.deepcopy(obj)
    for key, value in path.items():
        *parents, leaf = key.split(".")
        target = obj
        for name in parents:
            target = target[name]
        target[leaf] = value
    return obj


def _report(request=REQUEST, digest=DEF_SHA, slacks=None, liberties=LIBERTIES):
    """A multi-corner `klt sta` response of the request's geometry kind."""
    slacks = slacks or {corner: (4.5, 0.2) for corner in CORNERS}
    verilog = "verilog" in request
    report = {
        "schema_version": 2,
        "engine": "openroad",
        "engine_version": sta_check.OPENROAD_PIN,
        "hdl_toplevel": "baseband_top",
        "status": "ok",
        "def_path": None if verilog else {"path": "flow/build/pnr/out/baseband_top.def", "scope": "repo"},
        "verilog_path": {"path": "flow/build/pnr/out/baseband_top.v", "scope": "repo"} if verilog else None,
        "geometry_source": "netlist_estimate" if verilog else "routed",
        "wire_load_model": "Small" if verilog else None,
        "wire_load_mode": "top" if verilog else None,
        "macros": [],
        "clock_mode": "ideal" if verilog else "propagated",
        "clock_targets": {"clocks": [{"port": "clk", "period_ns": 31.25}], "clock_groups": []},
        "clock_uncertainty": {"applied": True, "setup_ns": 0.25, "hold_ns": None},
        "spef_path": None,
        "provenance": {
            "klt_version": sta_check.klt_pin(),
            "klt_git_commit": "046ba74652fc096bd97071fc3237f7159dd40183",
            "klt_reinstall_spec": "klayout-tools==" + sta_check.klt_pin(),
            "klayout_version": "0.30.14",
            "pdk": {
                "name": "sky130A",
                "source": "--pdk-root flag",
                "version": "open_pdks " + sta_check.PDK_REVISION,
            },
            "deck": None,
            "input": {"content_hash": "sha256:" + digest, "role": "netlist" if verilog else "layout"},
        },
        "corners": [],
    }
    for corner in CORNERS:
        setup, hold = slacks[corner]
        report["corners"].append({
            "corner": corner,
            "worst_slack_ns": setup,
            "total_negative_slack_ns": min(setup, 0.0),
            "worst_hold_slack_ns": hold,
            "total_negative_hold_slack_ns": min(hold or 0.0, 0.0),
            "timing_status": "constrained",
            "constraint_completeness": {
                "status": "complete",
                "unconstrained_endpoints": {"status": "ok", "count": 0, "sample": [], "truncated": False, "reason": None},
                "unclocked_registers": {"status": "ok", "count": 0, "sample": [], "truncated": False, "reason": None},
                "sample_limit": 20,
            },
            "fmax_mhz": 35.0,
            "setup_violation_count": 0,
            "hold_violation_count": 0,
            "clock_skew_ns": 0.2,
            "estimated_power_mw": 40.0,
            "spef_annotation": None,
            "worst_setup_path": {"status": "ok", "check_type": "setup", "engine_check_role": "setup",
                                 "startpoint": "a/Q", "endpoint": "b/D", "slack_ns": setup,
                                 "consistent_with_aggregate": True, "reason": None},
            "worst_hold_path": {"status": "ok", "check_type": "hold", "engine_check_role": "hold",
                                "startpoint": "a/CLK", "endpoint": "b/D", "slack_ns": hold,
                                "consistent_with_aggregate": True, "reason": None},
            "worst_paths_by_group": {"status": "ok", "reason": None,
                                     "setup": [{"check_type": "setup", "engine_check_role": "setup",
                                                "startpoint": "a/Q", "endpoint": "b/D", "slack_ns": setup}],
                                     "hold": [{"check_type": "hold", "engine_check_role": "hold",
                                               "startpoint": "a/CLK", "endpoint": "b/D", "slack_ns": hold}]},
            "power_basis": {"activity_source": "engine_default", "activity": None, "duty": None,
                            "parasitics": "estimate_only"},
            "deck": {"name": "sky130_fd_sc_hd__" + corner, "content_hash": liberties[corner],
                     "released": False, "path": {"path": None, "scope": "external"}},
        })
    return report


def _message(function, *args):
    with pytest.raises(SystemExit) as caught:
        function(*args)
    return str(caught.value)


def _problem(report, request=REQUEST, liberties=LIBERTIES):
    return _message(sta_check.check, report, request, liberties)


# ---- requests: the committed policy, so an edit cannot relax a constraint ----

@pytest.mark.parametrize("name, field, digest", [
    ("request.json", "def", DEF_SHA), ("estimate.json", "verilog", VERILOG_SHA)])
def test_committed_requests_carry_the_policy(name, field, digest):
    request = json.loads((FLOW_STA / name).read_text())
    assert sta_check.check_request(request) == field
    assert sta_check.receipt_digest(sta_check.SOURCES[field][0]) == digest
    liberties = sta_check.committed_liberties()
    sta_check.check(_report(request, digest, liberties=liberties), request, liberties)


def test_receipt_digests_are_named_once():
    assert "once" in _message(sta_check.receipt_digest, "flow/build/pnr/out/other.def")


def test_request_policy_violations_are_named():
    problem = lambda request: _message(sta_check.check_request, request)  # noqa: E731
    assert "six Used corners" in problem(_changed(REQUEST, **{"pdk.corners": CORNERS[:-1]}))
    assert "six Used corners" in problem(_changed(REQUEST, **{"pdk.corners": CORNERS + ["tt_025C_1v80"]}))
    assert "order" in problem(_changed(REQUEST, **{"pdk.corners": CORNERS[::-1]}))
    assert "31.25" in problem(_changed(REQUEST, **{"constraints.clock_period_ns": 62.5}))
    assert "uncertainty" in problem(_changed(REQUEST, **{"constraints.clock_uncertainty_ns": None}))
    assert "uncertainty" in problem(_changed(REQUEST, **{"constraints.clock_uncertainty_ns": {"setup_ns": 0.1}}))
    assert "clock_port" in problem(_changed(REQUEST, **{"constraints.clock_port": "clk2"}))
    assert "hdl_toplevel" in problem(_changed(REQUEST, hdl_toplevel="top"))
    assert "cell_library" in problem(_changed(REQUEST, **{"pdk.cell_library": "sky130_fd_sc_hd_ll"}))
    assert "exactly one" in problem(_changed(REQUEST, verilog=ESTIMATE["verilog"]))
    request = copy.deepcopy(REQUEST)
    del request["def"]
    assert "exactly one" in problem(request)
    assert "../build/pnr/out/baseband_top.def" in problem(
        _changed(REQUEST, **{"def": "../build/pnr/out/other.def"}))
    assert "routed" in problem(_changed(REQUEST, geometry_source="placement_estimate"))
    assert "propagated_clock" in problem(_changed(ESTIMATE, **{"constraints.propagated_clock": True}))
    request = copy.deepcopy(ESTIMATE)
    del request["constraints"]["wire_load_model"]
    assert "wire_load_model" in problem(request)
    assert "netlist_estimate" in problem(_changed(ESTIMATE, geometry_source="routed"))


def test_used_corners_are_the_pnr_sweep_and_the_liberty_record():
    sweep = json.loads((ROOT / "flow/pnr/request.json").read_text())["pdk"]["sweep_corners"]
    assert list(sta_check.USED_CORNERS) == list(sweep)
    assert list(sta_check.committed_liberties()) == CORNERS


# ---- reports: the routed-DEF signoff run and the netlist estimate ----

def test_report_of_each_geometry_kind_passes():
    for request, digest in ((REQUEST, DEF_SHA), (ESTIMATE, VERILOG_SHA)):
        assert sta_check.check(_report(request, digest), request, LIBERTIES) is not None


def test_report_defects_are_named():
    assert "false_path_from" in _problem(_changed(_report(), false_path_from=["rst_n"]))
    assert "klt" in _problem(_changed(_report(), **{"provenance.klt_version": "0.10.0"}))
    assert "openroad" in _problem(_changed(_report(), engine_version="26Q3-9999-g000000000"))
    pdk = {"name": "sky130B", "source": "--pdk-root flag", "version": "open_pdks " + sta_check.PDK_REVISION}
    assert "PDK" in _problem(_changed(_report(), **{"provenance.pdk": pdk}))
    assert "receipt" in _problem(_report(digest="0" * 64))
    assert "def_path" in _problem(_changed(_report(), def_path={"path": "flow/build/pnr/out/other.def", "scope": "repo"}))
    assert "def_path" in _problem(_changed(_report(), def_path={"path": None, "scope": "external"}))
    assert "verilog_path" in _problem(_changed(_report(), verilog_path={"path": "x.v", "scope": "repo"}))
    assert "geometry_source" in _problem(_changed(_report(), geometry_source="netlist_estimate"))
    assert "hdl_toplevel" in _problem(_changed(_report(), hdl_toplevel="top"))
    assert "status" in _problem(_changed(_report(), status="error"))
    assert "schema_version" in _problem(_changed(_report(), schema_version=1))
    report = _report()
    del report["corners"][0]
    assert "six Used corners" in _problem(report)
    report = _report()
    report["corners"][1], report["corners"][2] = report["corners"][2], report["corners"][1]
    assert "order" in _problem(report)
    report = _report()
    report["corners"][0]["corner"] = "ss_n40C_1v76"
    assert "six Used corners" in _problem(report)
    report = _report()
    report["corners"][3]["deck"]["name"] = "sky130_fd_sc_hd__tt_025C_1v80"
    assert "deck" in _problem(report)
    report = _report()
    report["corners"][3]["deck"]["content_hash"] = "sha256:" + "1" * 64
    assert "Liberty" in _problem(report)
    report = _report()
    report["clock_targets"]["clocks"][0]["period_ns"] = 62.5
    assert "31.25" in _problem(report)
    report = _report()
    report["clock_uncertainty"] = {"applied": False}
    assert "uncertainty" in _problem(report)
    report = _report()
    report["clock_mode"] = "ideal"
    assert "propagated" in _problem(report)
    report = _report()
    report["corners"][0]["worst_slack_ns"] = 1e39
    assert "sentinel" in _problem(report)
    report = _report()
    report["corners"][0]["worst_hold_slack_ns"] = "0.2"
    assert "slack" in _problem(report)
    report = _report()
    report["engine_log"] = {"stdout_path": {"path": "/home/someone/run/stdout.log", "scope": "repo"}}
    assert "absolute host path" in _problem(report)
    report = _report()
    del report["corners"][5]["constraint_completeness"]
    assert "constraint_completeness" in _problem(report)
    estimate = _changed(_report(ESTIMATE, VERILOG_SHA), wire_load_model="Huge")
    assert "wire_load_model" in _problem(estimate, ESTIMATE)


def test_closes_timing_is_the_graders_rule():
    assert sta_check.closes_timing(_report())
    slacks = {corner: (4.5, 0.2) for corner in CORNERS}
    slacks["ss_n40C_1v60"] = (-10.86, 0.18)
    assert not sta_check.closes_timing(_report(slacks=slacks))
    slacks["ss_n40C_1v60"] = (4.5, -0.01)
    assert not sta_check.closes_timing(_report(slacks=slacks))
    report = _report()
    report["corners"][0]["worst_hold_slack_ns"] = None
    assert sta_check.closes_timing(report)
    report = _report()
    report["corners"][0]["timing_status"] = "unconstrained"
    assert not sta_check.closes_timing(report)


@pytest.mark.parametrize("setup", [None, float("nan"), float("inf")])
def test_closure_requires_measured_setup_at_every_corner(setup):
    report = _report()
    report["corners"][-1]["worst_slack_ns"] = setup
    assert not sta_check.closes_timing(report)


# ---- the manifest citation and the run record ----

def _manifest(entry):
    fv = {"file": "manifests/reports/fv/top.json", "content_hash": "sha256:" + "2" * 64}
    return {"block": "sky130-ble-baseband", "kind": "digital", "evidence": {"5": [fv, entry] if entry else [fv]}}


def _entry(report, path="manifests/reports/sta/estimate.json"):
    return {"file": path, "content_hash": report["provenance"]["input"]["content_hash"]}


def test_citation_of_the_routed_report_is_accepted(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(_manifest(_entry(_report(), "manifests/reports/sta/routed.json"))))
    sta_check.check_citation(_report(), "manifests/reports/sta/routed.json", manifest)


def test_citation_defects_are_named(tmp_path):
    slacks = {corner: (4.5, 0.2) for corner in CORNERS}
    slacks["ss_n40C_1v60"] = (-10.86, 0.18)
    failing = _report(ESTIMATE, VERILOG_SHA, slacks)
    passing = _report(ESTIMATE, VERILOG_SHA)
    manifest = tmp_path / "manifest.json"

    def problem(report, entry, path="manifests/reports/sta/estimate.json"):
        manifest.write_text(json.dumps(_manifest(entry)))
        return _message(sta_check.check_citation, report, path, manifest)

    manifest.write_text(json.dumps(_manifest(_entry(failing))))
    sta_check.check_citation(failing, "manifests/reports/sta/estimate.json", manifest)
    assert "closes timing" in problem(passing, _entry(passing))
    wrong_hash = _changed(_entry(failing), content_hash="sha256:" + "3" * 64)
    assert "content_hash" in problem(failing, wrong_hash)
    assert "cite" in problem(failing, None)
    assert "cite" in problem(failing, _entry(failing, "manifests/reports/sta/other.json"))
    twice = _manifest(_entry(failing))
    twice["evidence"]["5"].append(_entry(passing, "manifests/reports/sta/routed.json"))
    manifest.write_text(json.dumps(twice))
    assert "one" in _message(sta_check.check_citation, failing, "manifests/reports/sta/estimate.json", manifest)


def test_record_names_the_report_bytes(tmp_path):
    report = tmp_path / "estimate.json"
    report.write_text("{}\n")
    record = tmp_path / "record.json"
    good = {"report": {"path": "manifests/reports/sta/estimate.json",
                       "sha256": hashlib.sha256(b"{}\n").hexdigest(), "bytes": 3}}
    record.write_text(json.dumps(good))
    named = good["report"]["path"]
    sta_check.check_record(record, report, named)
    assert "not x" in _message(sta_check.check_record, record, report, "x")
    record.write_text(json.dumps(_changed(good, **{"report.bytes": 4})))
    assert "bytes" in _message(sta_check.check_record, record, report, named)
    record.write_text(json.dumps(_changed(good, **{"report.sha256": "0" * 64})))
    assert "sha256" in _message(sta_check.check_record, record, report, named)


@pytest.fixture
def sta_checkout(tmp_path):
    """A writable copy of the driver's evidence, with the read-only dependencies linked."""
    shutil.copytree(FLOW_STA, tmp_path / "flow/sta", ignore=shutil.ignore_patterns(".klt", "__pycache__"))
    shutil.copytree(ROOT / sta_check.REPORTS, tmp_path / sta_check.REPORTS)
    manifest = Path("manifests/sky130-ble-baseband.json")
    shutil.copy2(ROOT / manifest, tmp_path / manifest)
    for path in ("flow/pnr", "flow/versions.mk", ".github", "verification", "Makefile"):
        (tmp_path / path).symlink_to(ROOT / path)
    return tmp_path


def test_record_requires_a_stem(sta_checkout):
    for command in (["make", "sta-record"], [sys.executable, "flow/sta/publish.py", "klayout-tools"]):
        done = subprocess.run(command, cwd=sta_checkout, text=True, capture_output=True)
        assert done.returncode and "usage:" in done.stderr
        assert "Traceback" not in done.stderr


def test_shell_check_requires_the_cited_report(sta_checkout):
    def check():
        return subprocess.run(["flow/sta/run.sh", "check"], cwd=sta_checkout, text=True, capture_output=True)

    done = check()
    assert done.returncode == 0, done.stderr
    assert "6 corners" in done.stdout
    manifest = sta_checkout / "manifests/sky130-ble-baseband.json"
    document = json.loads(manifest.read_text())
    citation = next(c for c in document["evidence"]["5"] if c["file"].startswith("manifests/reports/sta/"))
    report = sta_checkout / citation["file"]
    renamed = report.with_name("estimate-dec20.json")
    report.rename(renamed)
    done = check()
    assert done.returncode and "missing cited STA report" in done.stderr
    citation["file"] = renamed.relative_to(sta_checkout).as_posix()
    manifest.write_text(json.dumps(document))
    done = check()
    assert done.returncode and "unsupported STA report" in done.stderr


def test_failed_record_uses_only_the_archived_sessions(sta_checkout):
    scratch = sta_checkout / "flow/build/sta"
    scratch.mkdir(parents=True)
    (scratch / "routed.json").touch()
    (scratch / "routed.error.json").write_text("routed run failed\n")
    logs = Path("flow/sta/.klt/sta")
    session = Path("openroad-logs/test-invocation")
    script = f"sta_baseband_top__{CORNERS[0]}.tcl"
    shared = sta_checkout / logs
    (shared / session).mkdir(parents=True)
    invocation = {"script_name": script, "invocation_id": session.name, "returncode": 0,
                  "script_path": {"path": str(logs / script)},
                  "stdout_path": {"path": str(logs / session / "stdout.log")},
                  "stderr_path": {"path": str(logs / session / "stderr.log")}}
    (shared / session / "invocation.json").write_text(json.dumps(invocation))
    (shared / session / "stdout.log").write_text("routed transcript\n")
    (shared / session / "stderr.log").touch()
    (shared / script).write_text("read_def routed.def\n")
    command = ["flow/sta/run.sh", "record", "routed", "--failed", "failed-run"]
    output = sta_checkout / "flow/sta/records/failed-run"
    done = subprocess.run(command, cwd=sta_checkout, capture_output=True, text=True)
    assert done.returncode and not output.exists()

    archive = scratch / "routed.failed"
    shutil.copytree(shared, archive)
    (archive / "request.sha256").write_text(hashlib.sha256((FLOW_STA / "request.json").read_bytes()).hexdigest())
    (shared / script).write_text("read_verilog estimate.v\n")
    (shared / session / "stdout.log").write_text("estimate transcript\n")
    done = subprocess.run(command, cwd=sta_checkout, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    attempt = json.loads((output / "attempt.json").read_text())
    recorded, = attempt["sessions"]
    assert attempt["request"]["path"] == "flow/sta/request.json"
    assert (sta_checkout / recorded["script"]["path"]).read_text() == "read_def routed.def\n"
    assert (sta_checkout / recorded["stdout"]["path"]).read_text() == "routed transcript\n"


def test_cli_exit_codes_and_messages(tmp_path):
    report = tmp_path / "routed.json"
    request = tmp_path / "request.json"
    request.write_text(json.dumps(REQUEST))
    report.write_text(json.dumps(_report(liberties=sta_check.committed_liberties())))
    command = [sys.executable, str(FLOW_STA / "sta_check.py"), str(report), "--request", str(request)]
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert "6 corners" in done.stdout
    report.write_text(json.dumps(_changed(_report(liberties=sta_check.committed_liberties()),
                                          hdl_toplevel="top")))
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 1
    assert done.stderr.startswith("ERROR: STA report: hdl_toplevel")
    report.write_text("{")
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 1
    assert done.stderr.startswith("ERROR: STA report:")
    assert "Traceback" not in done.stderr
