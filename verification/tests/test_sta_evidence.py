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
citable), and the record rule on the report's own bytes. The driver's offline
`check` is held to one Python process that reads the cited report first, then
any other committed report.

The publisher is then driven end to end on a checkout whose klt and grader
are stubs: a publication installs the report, the record, the citation and
the verdict of record; verdict-only mode regenerates that verdict from the
tracked files alone; and a missing citation, a failing staged checker, a
checker input the index does not hold or a grader exit outside 0 and 3 is
refused with the installed evidence and verdict byte-unchanged.
"""

import copy
import fcntl
import hashlib
import json
import os
import select
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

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
        "clock_uncertainty": {"applied": True, "setup_ns": 0.25, "hold_ns": None, "clocks": ["clk"]},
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
    for key in ("output_load_pf", "input_transition_ns", "multicycle_paths", "timing_derate"):
        assert f"constraints.{key}" in problem(_changed(REQUEST, **{f"constraints.{key}": 5.0}))
    assert "wire_load_model" in problem(_changed(REQUEST, **{"constraints.wire_load_model": "Small"}))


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
    assert "klt" in _problem(_changed(_report(), **{"provenance.klt_version": "0.9.2"}))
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


def test_closes_timing_requires_setup_and_hold():
    assert sta_check.closes_timing(_report())
    slacks = {corner: (4.5, 0.2) for corner in CORNERS}
    slacks["ss_n40C_1v60"] = (-10.86, 0.18)
    assert not sta_check.closes_timing(_report(slacks=slacks))
    slacks["ss_n40C_1v60"] = (4.5, -0.01)
    assert not sta_check.closes_timing(_report(slacks=slacks))
    report = _report()
    report["corners"][0]["worst_hold_slack_ns"] = None
    assert not sta_check.closes_timing(report)
    report = _report()
    report["corners"][0]["timing_status"] = "unconstrained"
    assert not sta_check.closes_timing(report)


@pytest.mark.parametrize("slack", [None, float("nan"), float("inf")])
@pytest.mark.parametrize("field", ["worst_slack_ns", "worst_hold_slack_ns"])
def test_closure_requires_measured_slack_at_every_corner(field, slack):
    report = _report()
    report["corners"][-1][field] = slack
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


@pytest.mark.parametrize("sta_request,digest,stem", [(REQUEST, DEF_SHA, "routed"), (ESTIMATE, VERILOG_SHA, "estimate")])
def test_passing_citation_requires_measured_hold(tmp_path, sta_request, digest, stem):
    report = _report(sta_request, digest)
    report["corners"][-1]["worst_hold_slack_ns"] = None
    path = f"manifests/reports/sta/{stem}.json"
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(_manifest(_entry(report, path))))
    assert not sta_check.closes_timing(report)
    assert "measured hold slack" in _message(sta_check.check_citation, report, path, manifest)
    # A report that the grader will fail can still document a setup miss.
    report["corners"][0]["worst_slack_ns"] = -1.0
    sta_check.check_citation(report, path, manifest)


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


def test_record_names_the_request_and_report_bytes(tmp_path):
    report = tmp_path / "estimate.json"
    report.write_text("{}\n")
    request = tmp_path / "request.json"
    request.write_text(json.dumps(ESTIMATE))
    record = tmp_path / "record.json"
    good = {"report": {"path": "manifests/reports/sta/estimate.json",
                       "sha256": hashlib.sha256(b"{}\n").hexdigest(), "bytes": 3},
            "request": {"path": request.as_posix(), "sha256": hashlib.sha256(request.read_bytes()).hexdigest()}}
    record.write_text(json.dumps(good))
    named = good["report"]["path"]
    sta_check.check_record(record, report, request, named)
    assert "not x" in _message(sta_check.check_record, record, report, request, "x")
    record.write_text(json.dumps(_changed(good, **{"report.bytes": 4})))
    assert "bytes" in _message(sta_check.check_record, record, report, request, named)
    record.write_text(json.dumps(_changed(good, **{"report.sha256": "0" * 64})))
    assert "sha256" in _message(sta_check.check_record, record, report, request, named)
    record.write_text(json.dumps(good))
    request.write_text(request.read_text() + "\n")
    assert "request sha256" in _message(sta_check.check_record, record, report, request, named)


@pytest.fixture
def sta_checkout(tmp_path):
    """A writable copy of the driver's evidence, with the read-only dependencies linked."""
    shutil.copytree(FLOW_STA, tmp_path / "flow/sta", ignore=shutil.ignore_patterns(".klt", "__pycache__"))
    shutil.copytree(ROOT / sta_check.REPORTS, tmp_path / sta_check.REPORTS)
    manifest = Path("manifests/sky130-ble-baseband.json")
    shutil.copy2(ROOT / manifest, tmp_path / manifest)
    for path in ("flow/pnr", "flow/route_artifact.sh", "flow/versions.mk", "flow/declare_inputs.sh", ".github",
                 "verification", "Makefile"):
        (tmp_path / path).symlink_to(ROOT / path)
    return tmp_path


@pytest.fixture(params=["estimate", "routed"])
def cited_checkout(sta_checkout, request):
    """Both supported citation states, retaining the other geometry's report."""
    manifest = sta_checkout / "manifests/sky130-ble-baseband.json"
    document = json.loads(manifest.read_text())
    old_citation = sta_check.sta_citation(manifest)
    citations = document["evidence"]["5"]
    citations.remove(old_citation)
    for stem, sta_request, digest in (("estimate", ESTIMATE, VERILOG_SHA), ("routed", REQUEST, DEF_SHA)):
        slacks = {corner: (-1.0, 0.2) for corner in CORNERS} if stem == "estimate" else None
        report = _report(sta_request, digest, slacks, sta_check.committed_liberties())
        path = sta_check.REPORTS / f"{stem}.json"
        report_file = sta_checkout / path
        report_file.write_text(json.dumps(report))
        request_path = sta_check.REQUESTS[stem]
        record_file = sta_checkout / f"flow/sta/records/{stem}/record.json"
        record_file.parent.mkdir(parents=True, exist_ok=True)
        record_file.write_text(json.dumps({
            "request": {"path": request_path.as_posix(),
                        "sha256": hashlib.sha256((sta_checkout / request_path).read_bytes()).hexdigest()},
            "report": {"path": path.as_posix(), "bytes": report_file.stat().st_size,
                       "sha256": hashlib.sha256(report_file.read_bytes()).hexdigest()},
        }))
        if stem == request.param:
            citations.append(_entry(report, path.as_posix()))
    manifest.write_text(json.dumps(document))
    return sta_checkout


def test_record_requires_a_stem(sta_checkout):
    for command in (["make", "sta-record"], [sys.executable, "flow/sta/publish.py", "klayout-tools"]):
        done = subprocess.run(command, cwd=sta_checkout, text=True, capture_output=True)
        assert done.returncode and "usage:" in done.stderr
        assert "Traceback" not in done.stderr


def test_shell_check_requires_the_cited_report(cited_checkout):

    def check():
        return subprocess.run(["flow/sta/run.sh", "check"], cwd=cited_checkout, text=True, capture_output=True)

    done = check()
    assert done.returncode == 0, done.stderr
    assert "6 corners" in done.stdout
    manifest = cited_checkout / "manifests/sky130-ble-baseband.json"
    document = json.loads(manifest.read_text())
    cited = sta_check.sta_citation(manifest)
    citation = next(c for c in document["evidence"]["5"] if c == cited)
    report = cited_checkout / citation["file"]
    renamed = report.with_name(f"{report.stem}-dec20.json")
    report.rename(renamed)
    done = check()
    assert done.returncode and "missing cited STA report" in done.stderr
    citation["file"] = renamed.relative_to(cited_checkout).as_posix()
    manifest.write_text(json.dumps(document))
    done = check()
    assert done.returncode and "unsupported STA report" in done.stderr


def test_shell_check_requires_the_recorded_request(cited_checkout):
    citation = sta_check.sta_citation(cited_checkout / "manifests/sky130-ble-baseband.json")
    request = cited_checkout / sta_check.REQUESTS[Path(citation["file"]).stem]
    request.write_text(request.read_text() + "\n")
    done = subprocess.run(["make", "sta-check"], cwd=cited_checkout, text=True, capture_output=True)
    assert done.returncode and "request sha256" in done.stderr
    edited = _changed(json.loads(request.read_text()), **{"constraints.output_load_pf": 5.0})
    request.write_text(json.dumps(edited))
    done = subprocess.run(["make", "sta-check"], cwd=cited_checkout, text=True, capture_output=True)
    assert done.returncode and "constraints.output_load_pf" in done.stderr


def test_shell_check_reads_the_evidence_in_one_python_process(cited_checkout, tmp_path_factory):
    """The driver's `check` is one interpreter start: the cited report with its citation and record,
    then the other committed report when there is one, each summary out before the next check."""
    shim = tmp_path_factory.mktemp("python-shim")
    launches = shim / "launches"
    # One NUL-terminated entry per interpreter start, whatever its arguments hold.
    (shim / "python3").write_text(
        f'#!/bin/sh\nprintf \'%s\\0\' "$*" >> {shlex.quote(str(launches))}\nexec {shlex.quote(sys.executable)} "$@"\n')
    (shim / "python3").chmod(0o755)
    env = dict(os.environ, PATH=f"{shim}:{os.environ['PATH']}")

    def check():
        launches.write_text("")
        done = subprocess.run(["flow/sta/run.sh", "check"], cwd=cited_checkout, env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout.splitlines(), launches.read_text().split("\0")[:-1]

    cited = sta_check.sta_citation(cited_checkout / "manifests/sky130-ble-baseband.json")["file"]
    other, = (f"{sta_check.REPORTS}/{stem}.json" for stem in sta_check.REQUESTS
              if f"{sta_check.REPORTS}/{stem}.json" != cited)
    code, lines, started = check()
    assert code == 0, lines
    assert started == ["flow/sta/sta_check.py --committed manifests/sky130-ble-baseband.json"]
    assert [line.split(": ")[0] for line in lines] == [cited, other]
    # A stale uncited report fails the gate after the cited report's summary, not instead of it.
    (cited_checkout / other).write_text("{}")
    code, lines, started = check()
    assert code == 1 and len(started) == 1
    assert lines[0].startswith(f"{cited}: ") and lines[1].startswith("ERROR: STA report: not a completed klt sta")
    # The uncited report is optional: absent, it is skipped.
    (cited_checkout / other).unlink()
    code, lines, started = check()
    assert code == 0 and len(started) == 1
    assert [line.split(": ")[0] for line in lines] == [cited]


def _routed_session(directory):
    """A partial engine session with the paths klt records before it fails."""
    logs = Path("flow/sta/.klt/sta")
    session = Path("openroad-logs/test-invocation")
    script = f"sta_baseband_top__{CORNERS[0]}.tcl"
    (directory / session).mkdir(parents=True)
    invocation = {"script_name": script, "invocation_id": session.name, "returncode": 0,
                  "script_path": {"path": str(logs / script)},
                  "stdout_path": {"path": str(logs / session / "stdout.log")},
                  "stderr_path": {"path": str(logs / session / "stderr.log")}}
    (directory / session / "invocation.json").write_text(json.dumps(invocation))
    (directory / session / "stdout.log").write_text("routed transcript\n")
    (directory / session / "stderr.log").touch()
    (directory / script).write_text("read_def routed.def\n")
    return script, session


def test_failed_record_uses_only_the_archived_sessions(sta_checkout):
    scratch = sta_checkout / "flow/build/sta"
    scratch.mkdir(parents=True)
    (scratch / "routed.json").touch()
    (scratch / "routed.error.json").write_text("routed run failed\n")
    shared = sta_checkout / "flow/sta/.klt/sta"
    script, session = _routed_session(shared)
    command = ["flow/sta/run.sh", "record", "routed", "--failed", "failed-run"]
    output = sta_checkout / "flow/sta/records/failed-run"
    done = subprocess.run(command, cwd=sta_checkout, capture_output=True, text=True)
    assert done.returncode and not output.exists()

    archive = scratch / "routed.failed"
    shutil.copytree(shared, archive)
    (archive / "request.sha256").write_text(hashlib.sha256((FLOW_STA / "request.json").read_bytes()).hexdigest())
    execution = {"started_utc": "2026-12-20T20:00:00Z", "flow": {"head": "a" * 40},
                 "tools": {"klt": sta_check.klt_pin(), "openroad": sta_check.OPENROAD_PIN}}
    (archive / "execution.json").write_text(json.dumps(execution))
    (shared / script).write_text("read_verilog estimate.v\n")
    (shared / session / "stdout.log").write_text("estimate transcript\n")
    done = subprocess.run(command, cwd=sta_checkout, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    attempt = json.loads((output / "attempt.json").read_text())
    recorded, = attempt["sessions"]
    assert attempt["request"]["path"] == "flow/sta/request.json"
    for key, value in execution.items():
        assert attempt[key] == value
    assert (sta_checkout / recorded["script"]["path"]).read_text() == "read_def routed.def\n"
    assert (sta_checkout / recorded["stdout"]["path"]).read_text() == "routed transcript\n"


@pytest.fixture
def sta_replay_checkout(sta_checkout):
    """The real driver and publisher on writable evidence, with tiny receipt-bound inputs,
    pinned fixture Liberties and replayed engine sessions: the staged checker and the publisher
    run normally, and only klt and the external grader are stubs. The stub grader leaves
    replay/grader-ran behind and exits STA_SIGNOFF_EXIT, 3 unless set."""
    checkout = sta_checkout
    for path in ("flow/pnr", ".github", "verification"):
        link = checkout / path
        link.unlink()
        shutil.copytree(ROOT / path, link, ignore=shutil.ignore_patterns("__pycache__"))
    for path in ("flow/route_artifact.sh", "flow/versions.mk", "flow/declare_inputs.sh", "Makefile"):
        link = checkout / path
        link.unlink()
        shutil.copy2(ROOT / path, link)
    receipt_path = checkout / sta_check.RECEIPT
    receipt = json.loads(receipt_path.read_text())
    for entry in receipt["entries"]:
        artifact = checkout / entry["name"]
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text(entry["name"])
        entry["sha256"] = hashlib.sha256(artifact.read_bytes()).hexdigest()
        entry["size"] = artifact.stat().st_size
    receipt_path.write_text(json.dumps(receipt))
    pdk_root = checkout / "fixture-pdk"
    variant = pdk_root / sta_check.PDK_VARIANT
    (variant / ".config").mkdir(parents=True)
    (variant / ".config/nodeinfo.json").write_text(json.dumps({"node": sta_check.PDK_VARIANT}))
    (variant / "SOURCES").write_text(f"open_pdks {sta_check.PDK_REVISION}\n")
    liberty_dir = variant / "libs.ref" / sta_check.LIBRARY / "lib"
    liberty_dir.mkdir(parents=True)
    for corner in CORNERS:
        (liberty_dir / f"{sta_check.LIBRARY}__{corner}.lib").write_text(corner)
    liberty_record = subprocess.check_output(
        [sys.executable, "flow/sta/liberties.py", str(variant), sta_check.PDK_REVISION], cwd=checkout)
    (checkout / sta_check.LIBERTIES).write_bytes(liberty_record)

    replay = checkout / "replay"
    replay.mkdir()
    # Reports copied from the real checkout time different artifacts than this
    # replay. Build the fixture's evidence independently of the live citation.
    shutil.rmtree(checkout / sta_check.REPORTS)
    (checkout / sta_check.REPORTS).mkdir()
    digest = next(entry["sha256"] for entry in receipt["entries"]
                  if entry["name"] == sta_check.SOURCES["verilog"][0])
    slacks = {corner: (-1.0, 0.2) for corner in CORNERS}
    report = _report(ESTIMATE, digest, slacks)
    logs = Path("flow/sta/.klt/sta")
    for corner in report["corners"]:
        name = corner["corner"]
        log = corner["engine_log"] = {"returncode": 0}
        for key, filename, content in (("script_path", f"{name}.tcl", "read_verilog estimate.v\n"),
                                       ("stdout_path", f"{name}.stdout.log", f"{name} estimate transcript\n"),
                                       ("stderr_path", f"{name}.stderr.log", "")):
            log[key] = {"path": (logs / filename).as_posix()}
            dest = replay / "estimate" / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content)
        log["script_sha256"] = hashlib.sha256((replay / "estimate" / f"{name}.tcl").read_bytes()).hexdigest()
    _routed_session(replay / "routed")
    (replay / "report.json").write_text(json.dumps(report))
    manifest = checkout / "manifests/sky130-ble-baseband.json"
    manifest.write_text(json.dumps({"evidence": {"5": [_entry(report)]}}))
    grade = {"items": [{"tier": "T1", "id": 5, "status": "unmet", "citations_graded": [
        {"citation": _entry(report)["file"], "status": "unmet", "reason": "check_failed"}]}]}
    (replay / "grade.json").write_text(json.dumps(grade))
    tools = checkout / "bin"
    tools.mkdir()
    (tools / "openroad").write_text(f"#!/bin/sh\necho {sta_check.OPENROAD_PIN}\n")
    (tools / "uvx").write_text(
        """#!/bin/sh
set -eu
case "$4" in
    sta)
        mkdir -p flow/sta/.klt
        if [ "$5" = flow/sta/estimate.json ]; then
            cp -R "$STA_REPLAY/estimate" flow/sta/.klt/sta
            cat "$STA_REPLAY/report.json"
        else
            cp -R "$STA_REPLAY/routed" flow/sta/.klt/sta
            echo "routed run failed" >&2
            exit 1
        fi ;;
    signoff) touch "$STA_REPLAY/grader-ran"; cat "$STA_REPLAY/grade.json"; exit "${STA_SIGNOFF_EXIT:-3}" ;;
    *) exit 2 ;;
esac
""")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    base_env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", PDK_ROOT=str(pdk_root), STA_REPLAY=str(replay))
    subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
    subprocess.run(["git", "add", "flow/sta", "flow/pnr", "flow/route_artifact.sh", "flow/versions.mk",
                    "flow/declare_inputs.sh", ".github",
                    "verification", "Makefile", "manifests"], cwd=checkout, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                    "commit", "-qm", "fixture"], cwd=checkout, check=True)

    def run(*command, env=None):
        return subprocess.run(command, cwd=checkout, env=env or base_env, text=True, capture_output=True)

    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                                        *args], cwd=checkout, text=True).strip()

    return SimpleNamespace(checkout=checkout, run=run, git=git, env=base_env, replay=replay, report=report)


def test_execution_records_the_helper_loaded_after_lock(sta_replay_checkout):
    sta = sta_replay_checkout
    helper = Path("flow/declare_inputs.sh")
    original = (sta.checkout / helper).read_bytes()
    updated = original.replace(b"declare_inputs() {\n", b'declare_inputs() {\n    touch "$STA_REPLAY/helper-ran"\n')
    assert updated != original

    # Signal at the lock call so the checkout changes before acquisition.
    flock = sta.checkout / "bin/flock"
    flock.write_text(f'#!/bin/sh\necho waiting-for-lock\nexec {shlex.quote(shutil.which("flock"))} "$@"\n')
    flock.chmod(0o755)
    scratch = sta.checkout / "flow/build/sta"
    scratch.mkdir()
    with (scratch / "publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with subprocess.Popen(["flow/sta/run.sh", "estimate"], cwd=sta.checkout, env=sta.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as driver:
            try:
                assert select.select([driver.stdout], [], [], 10)[0]
                assert driver.stdout.readline() == "waiting-for-lock\n"
                (sta.checkout / helper).write_bytes(updated)
                sta.git("add", str(helper))
                sta.git("commit", "-qm", "change helper while driver waits")
                fcntl.flock(lock, fcntl.LOCK_UN)
                _, stderr = driver.communicate(timeout=30)
                assert driver.returncode == 0, stderr
            finally:
                if driver.poll() is None:
                    driver.kill()

    execution = json.loads((scratch / "estimate.completed/execution.json").read_text())
    assert (sta.replay / "helper-ran").is_file(), "the driver ran the helper loaded before taking the lock"
    assert execution["flow"]["files"][str(helper)] == hashlib.sha256(updated).hexdigest()


@pytest.fixture
def published_sta_checkout(sta_replay_checkout):
    """sta_replay_checkout with its estimate run published and every installed file tracked: the
    evidence a later publication must leave intact when it is refused."""
    sta = sta_replay_checkout
    done = sta.run("flow/sta/run.sh", "estimate")
    assert done.returncode == 0, done.stderr
    done = sta.run("make", "sta-record", "STEM=estimate")
    assert done.returncode == 0, done.stderr
    sta.git("add", "manifests", "flow/sta/records")
    (sta.replay / "grader-ran").unlink(missing_ok=True)
    return sta


def _published(checkout):
    """The bytes of every file an estimate publication installs."""
    record = checkout / "flow/sta/records/estimate"
    files = [checkout / sta_check.REPORTS / "estimate.json", checkout / "manifests/sky130-ble-baseband.json",
             checkout / "manifests/sky130-ble-baseband.signoff.json", *sorted(record.rglob("*"))]
    return {path: path.read_bytes() for path in files if path.is_file()}


def test_successful_record_survives_other_geometry_failure(sta_replay_checkout):
    sta = sta_replay_checkout
    checkout, run, git, replay, report = sta.checkout, sta.run, sta.git, sta.replay, sta.report
    run_head = git("rev-parse", "HEAD")
    done = run("flow/sta/run.sh", "estimate")
    assert done.returncode == 0, done.stderr
    request = checkout / "flow/sta/estimate.json"
    original = request.read_bytes()
    request.write_bytes(original + b"\n")
    done = run("make", "sta-record", "STEM=estimate")
    assert done.returncode and "changed since the completed estimate run" in done.stderr
    request.write_text(json.dumps(_changed(ESTIMATE, **{"constraints.output_load_pf": 5.0})))
    done = run("make", "sta-record", "STEM=estimate")
    assert done.returncode and "changed since the completed estimate run" in done.stderr
    request.write_bytes(original)
    done = run("flow/sta/run.sh", "sta")
    assert done.returncode and "routed run failed" in done.stderr
    scratch = checkout / "flow/build/sta"
    success_execution = json.loads((scratch / "estimate.completed/execution.json").read_text())
    failed_execution = json.loads((scratch / "routed.failed/execution.json").read_text())
    driver = checkout / "flow/sta/run.sh"
    driver_bytes = driver.read_bytes()
    # Move the checkout and driver after the runs. Neither publication should
    # attribute the run to the new HEAD or new driver bytes.
    driver.write_bytes(driver_bytes + b"\n# fixture publication checkout\n")
    git("add", "flow/sta/run.sh")
    git("commit", "-qm", "publication checkout")
    assert git("rev-parse", "HEAD") != run_head
    done = run("make", "sta-record", "STEM=estimate")
    assert done.returncode == 0, done.stderr
    record_dir = checkout / "flow/sta/records/estimate"
    record = json.loads((record_dir / "record.json").read_text())
    assert record["request"]["sha256"] == hashlib.sha256(original).hexdigest()
    assert record["flow"] == success_execution["flow"]
    assert record["flow"]["head"] == run_head
    assert record["flow"]["files"]["flow/sta/run.sh"] == hashlib.sha256(driver_bytes).hexdigest()
    assert record["flow"]["files"]["flow/declare_inputs.sh"] == hashlib.sha256(
        (checkout / "flow/declare_inputs.sh").read_bytes()).hexdigest()
    helper = (checkout / "flow/route_artifact.sh").read_bytes()
    assert record["flow"]["files"]["flow/route_artifact.sh"] == hashlib.sha256(helper).hexdigest()
    assert record["started_utc"] == success_execution["started_utc"]
    for corner in record["corners"]:
        for file in corner["engine_log"].values():
            assert (checkout / file["path"]).read_bytes() == (replay / "estimate" / Path(file["path"]).name).read_bytes()

    # Record the routed failure after changing the tool pins in the current
    # checkout. The archived execution metadata must remain authoritative.
    versions = checkout / "flow/versions.mk"
    versions_text = versions.read_text()
    new_pin = "99.0.0"
    driver.write_text(driver.read_text().replace(f"klayout-tools=={sta_check.klt_pin()}", f"klayout-tools=={new_pin}"))
    versions.write_text(versions_text.replace(sta_check.OPENROAD_PIN, "fixture-new-openroad"))
    done = run("flow/sta/run.sh", "record", "routed", "--failed", "delayed-failure")
    assert done.returncode == 0, done.stderr
    attempt = json.loads((checkout / "flow/sta/records/delayed-failure/attempt.json").read_text())
    for key, value in failed_execution.items():
        assert attempt[key] == value
    assert attempt["flow"]["head"] == run_head
    assert attempt["tools"]["klt"] == sta_check.klt_pin()
    assert attempt["tools"]["openroad"] == sta_check.OPENROAD_PIN
    driver.write_bytes(driver_bytes)
    versions.write_text(versions_text)
    scratch_report = checkout / "flow/build/sta/estimate.json"
    scratch_report.write_bytes(scratch_report.read_bytes() + b"\n")
    done = run("make", "sta-record", "STEM=estimate")
    assert done.returncode and "changed since the completed estimate run" in done.stderr
    # Even a freshly executed estimate cannot use missing hold to get past
    # the guard against claims of timing closure.
    for corner in report["corners"]:
        corner["worst_slack_ns"] = abs(corner["worst_slack_ns"])
    report["corners"][-1]["worst_hold_slack_ns"] = None
    (replay / "report.json").write_text(json.dumps(report))
    done = run("flow/sta/run.sh", "estimate")
    assert done.returncode == 0, done.stderr
    done = run("make", "sta-record", "STEM=estimate")
    assert done.returncode and "measured hold slack" in done.stderr


def test_verdict_of_record_regenerates_from_the_tracked_files(published_sta_checkout):
    sta = published_sta_checkout
    checkout = sta.checkout
    verdict = checkout / "manifests/sky130-ble-baseband.signoff.json"
    installed = _published(checkout)
    verdict.unlink()
    done = sta.run("flow/sta/run.sh", "verdict")
    assert done.returncode == 0, done.stderr
    assert "verdict of record regenerated (klt signoff exit 3); T1 items met: []" in done.stdout
    # Item 5 grades the citation unmet, and the committed record is the one the tracked files reproduce.
    assert {path: path.read_bytes() for path in installed} == installed
    assert (sta.replay / "grader-ran").exists()
    assert not list((checkout / "flow/build/sta").glob("sta-publish-*"))


@pytest.mark.parametrize("failure", ["missing_citation", "failing_checker", "untracked_request", "grader_exit"])
def test_refused_publication_leaves_installed_evidence_intact(published_sta_checkout, failure):
    sta = published_sta_checkout
    checkout = sta.checkout
    env, expected = sta.env, "'check']' returned non-zero exit status"
    if failure == "missing_citation":
        # The publisher rewrites item 5 alone; a citation under another item reaches the stage as cited.
        manifest = checkout / "manifests/sky130-ble-baseband.json"
        document = json.loads(manifest.read_text())
        document["evidence"]["4"] = [{"file": "manifests/reports/lvs/baseband_top.json",
                                      "content_hash": "sha256:" + "0" * 64}]
        manifest.write_text(json.dumps(document))
        expected = ("the manifest cites files the index does not track: "
                    "['manifests/reports/lvs/baseband_top.json']; git add them first")
    elif failure == "failing_checker":
        # A stale report beside the cited one: `check` holds it to the routed request.
        (checkout / "manifests/reports/sta/routed.json").write_text("{}")
        sta.git("add", "manifests/reports/sta/routed.json")
    elif failure == "untracked_request":
        # The stage holds the index alone: a checker input only the working tree has does not reach it.
        sta.git("rm", "-q", "--cached", "flow/sta/estimate.json")
        expected = "No such file or directory: 'flow/sta/estimate.json'"
    else:
        env = dict(env, STA_SIGNOFF_EXIT="2")
        expected = "returned non-zero exit status 2"
    installed = _published(checkout)
    (sta.replay / "grader-ran").unlink(missing_ok=True)
    done = sta.run("make", "sta-record", "STEM=estimate", env=env)
    assert done.returncode and expected in done.stderr, done.stderr
    assert "Traceback" not in done.stderr
    # A missing citation and a failing checker are refused before the grader runs.
    assert (sta.replay / "grader-ran").exists() is (failure == "grader_exit")
    assert {path: path.read_bytes() for path in installed} == installed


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
    # The two forms do not mix: --committed takes the manifest alone, a report needs its request.
    for arguments in (command[2:] + ["--committed", "manifest.json"], ["--committed", "manifest.json", "--record", "r"],
                      [str(report)], ["--request", str(request)], []):
        done = subprocess.run(command[:2] + arguments, capture_output=True, text=True)
        assert done.returncode == 2 and done.stderr.startswith("usage: "), arguments
        assert "--committed MANIFEST" in done.stderr and "Traceback" not in done.stderr
