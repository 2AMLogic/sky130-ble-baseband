"""Controls for the LVS evidence checker under flow/lvs/.

`lvs_check.py` is driven on the pinned tools' `klt lvs` response to the committed
request: the positive control passes, and each negative control changes one
thing a stale, mis-pinned, mis-bound or relaxed report or request could carry
and must be named by the failure: the tool pins, the PDK identity, the two
artifact digests (the stream the item-2 envelope binds, the netlist the
route-outputs receipt gives), either verdict, a declared supply pin left
unchecked or set aside, an error-severity mismatch, a warning the policy does
not list, an option that weakens the compare, and an absolute host path. The
committed request is checked against the same policy so an edited request
cannot drop a pin or add an option unnoticed, the citation rule is driven on a
manifest (a report bound to another stream is never citable) and the record
rule on the report's own bytes.

The publisher is then driven on a checkout of the fixture evidence whose
grader alone is a stub: two publications select their own records,
verdict-only mode regenerates the verdict of record from the tracked files
alone, both writers reject an unverified met claim, the driver's own
uncommitted inputs still reach the staged checker,
and a missing citation, a failing staged checker or a grader exit outside
0 and 3 is refused with the installed evidence and verdict byte-unchanged.
"""

import copy
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "flow" / "lvs"))
import lvs_check  # noqa: E402

FIXTURE = ROOT / "verification/tests/fixtures/lvs"
REFERENCE_SHA = hashlib.sha256((FIXTURE / "baseband_top.v").read_bytes()).hexdigest()
STREAM_SHA = hashlib.sha256((FIXTURE / "baseband_top.oas").read_bytes()).hexdigest()


def _write(root, path, document):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(document))


@pytest.fixture(scope="module")
def fixture_tree(tmp_path_factory):
    """Bind the unedited reduced report to its own layout, reference and receipts."""
    root = tmp_path_factory.mktemp("lvs")
    for name in [lvs_check.REQUEST, ".github/workflows/signoff.yml"]:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, root / name)
    (root / lvs_check.STREAM).parent.mkdir(parents=True)
    shutil.copy2(FIXTURE / "baseband_top.oas", root / lvs_check.STREAM)
    _write(root, lvs_check.ITEM2, {"provenance": {"input": {"content_hash": "sha256:" + STREAM_SHA}}})
    _write(root, lvs_check.PNR_REPORT, {"stream": {"sha256": STREAM_SHA}})
    _write(root, lvs_check.RECEIPT, {"entries": [{"name": lvs_check.REFERENCE.as_posix(),
           "sha256": REFERENCE_SHA, "size": (FIXTURE / "baseband_top.v").stat().st_size, "producer": "fixture"}]})
    return root


@pytest.fixture(autouse=True)
def use_fixture_receipts(fixture_tree, monkeypatch):
    monkeypatch.setattr(lvs_check, "ROOT", fixture_tree)


#: What each negative control must be named by: a fragment of the failure.
NAMED = {
    "schema_version": "schema-3", "engine": "schema-3", "status": "status is", "top": "compared tops",
    "reference_top": "compared tops", "error_count": "error-severity", "category_error_counts": "category_error_counts",
    "power_connectivity": "no power_connectivity block", "power_connectivity.status": "power_connectivity.status",
    "power_connectivity.findings": "finding(s)", "power_connectivity.finding_count": "finding(s)",
    "power_connectivity.unchecked_expected_pins": "never exercised",
    "power_connectivity.excluded_pins": "set aside", "power_connectivity.power_pins": "power_connectivity checked",
    "power_connectivity.expected_nets": "expected_nets",
    "power_connectivity.power_pins_derivation.corroborated": "corroborated",
    "power_connectivity.instance_count": "checked 0 instances", "provenance.klt_version": "produced by klt",
    "provenance.klayout_version": "KLayout", "provenance.klayout_version_mismatch": "klayout_version_mismatch",
    "provenance.pdk": "PDK identity", "provenance.pdk.version": "PDK stamp", "layout": "layout is",
    "reference": "reference is", "environment.layout_sha256": "layout_sha256",
    "environment.reference_sha256": "reference_sha256", "environment.engine_version": "KLayout",
    "environment.extracted_netlist": "environment.extracted_netlist", "provenance.input": "provenance.input",
    "provenance.deck": "provenance.deck", "provenance.deck.released": "provenance.deck",
    "provenance.pin_order_sources": "pin_order_sources", "reference_conversion": "reference_conversion is",
    "reference_conversion.pdk_root": "reference_conversion is", "abstract_cells": "abstract_cells is",
    "def_net_names": "def_net_names", "abstracted_cells": "abstracted no standard cell",
    "options.power_connectivity": "options.power_connectivity", "options.anchor_top_level_pins": "anchor_top_level_pins",
    "options.flatten_reference": "options.flatten_reference", "options.combine_devices": "options.combine_devices",
    "options.supply_nets": "supply_nets",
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


def _removed(obj, key):
    """A deep copy of obj without the dotted path's leaf."""
    obj = copy.deepcopy(obj)
    *parents, leaf = key.split(".")
    target = obj
    for name in parents:
        target = target[name]
    del target[leaf]
    return obj


def _report():
    """Fresh copy of the real report for the three-cell routed fixture."""
    return json.loads((FIXTURE / "report.json").read_text())


def _resumed_report():
    """klt's report of the same fixture when it read the extraction from its checkpoint."""
    return json.loads((FIXTURE / "report-resumed.json").read_text())


def _fails(report, request=None, message=None):
    with pytest.raises(SystemExit) as caught:
        lvs_check.check(report, request or lvs_check.policy())
    assert str(caught.value).startswith("ERROR: "), str(caught.value)
    if message:
        assert message in str(caught.value), str(caught.value)


def test_resumed_control_report_passes():
    lvs_check.check(_resumed_report(), lvs_check.policy())


@pytest.mark.parametrize("path, value, message", [
    ("layout_checkpoint", None, "layout_checkpoint"),
    ("layout_checkpoint.requested", False, "layout_checkpoint"),
    ("layout_checkpoint.resumed", None, "layout_checkpoint.resumed"),
    ("layout_checkpoint.resumed", False, "did not resume but names a checkpoint"),
    ("layout_checkpoint.path", None, "layout_checkpoint.path"),
    ("layout_checkpoint.written_by", {"klt_version": "0.10.0", "klayout_version": "0.30.14"}, "pinned builds"),
    ("top", "baseband_top", "compared tops"),
    ("power_connectivity.status", "mismatch", "power_connectivity.status"),
])
def test_resumed_report_is_still_held_to_the_policy(path, value, message):
    _fails(_changed(_resumed_report(), **{path: value}), message=message)


def test_wrong_rail_control_is_rejected_although_signal_lvs_matches():
    """klt's own report of the fixture with VPB expected on VSS."""
    report = json.loads((FIXTURE / "report-wrong-rail.json").read_text())
    assert report["status"] == "match"
    assert [finding["rule"] for finding in report["power_connectivity"]["findings"]] == ["power.unexpected_pin_net"]
    _fails(report, message="power_connectivity.status")


def test_positive_control_is_the_committed_request():
    report = lvs_check.check(_report(), lvs_check.policy())
    assert report["status"] == report["power_connectivity"]["status"] == "match"
    assert report["power_connectivity"]["instance_count"] == 3
    assert lvs_check.warning_categories(report) == sorted(report["category_counts"])
    assert lvs_check.policy() == json.loads((ROOT / lvs_check.REQUEST).read_text())


def test_renamed_reference_clock_fails_even_when_both_verdicts_match():
    # Pin evidence emitted by klt for the three-cell fixture with clk renamed
    # to clock_typo on the Verilog side. Four other signal pins still anchor.
    report = _report()
    report["top_level_pin_anchoring"]["anchored_pin_count"] = 4
    report["pin_set_difference"].update(layout_only_pins=["clk", "VDD", "VSS"], layout_only_pins_count=3,
                                        reference_only_pins=["CLOCK_TYPO"], reference_only_pins_count=1)
    _fails(report, message="pin_set_difference")


@pytest.mark.parametrize(("field", "value"), [
    ("layout_only_pins", ["VDD", "clk"]), ("layout_only_pins", ["VDD", "VDD"]),
    ("layout_only_pins_count", 3), ("reference_only_pins_count", False),
    ("layout_only_pins_truncated", True), ("reference_only_pins_truncated", True),
    ("deck_synthesized_layout_pins", ["clk"]),
])
def test_pin_difference_must_be_complete_and_only_exempt_known_pins(field, value):
    report = _report()
    report["pin_set_difference"][field] = value
    _fails(report, message="pin_set_difference." + field)


def test_reference_only_port_is_rejected_independently():
    report = _report()
    report["pin_set_difference"].update(reference_only_pins=["CLOCK_TYPO"], reference_only_pins_count=1)
    _fails(report, message="pin_set_difference.reference_only_pins")


def test_ports_can_match_without_any_exceptions():
    report = _report()
    report["pin_set_difference"].update(layout_only_pins=[], layout_only_pins_count=0, deck_synthesized_layout_pins=[])
    lvs_check.check(report, lvs_check.policy())


@pytest.mark.parametrize("field", list(_report()["pin_set_difference"]))
def test_missing_pin_difference_field_is_rejected(field):
    _fails(_removed(_report(), "pin_set_difference." + field), message="pin_set_difference." + field)


@pytest.mark.parametrize(("section", "digest"), [("deck", "content_hash"), ("pin_order_sources", "sha256")])
@pytest.mark.parametrize("missing", [False, True], ids=["wrong", "missing"])
def test_deck_and_pin_order_digests_are_pinned(section, digest, missing):
    report = _report()
    source = report["provenance"][section]
    if section == "pin_order_sources":
        source = source[0]
    if missing:
        del source[digest]
    else:
        source[digest] = ("sha256:" if section == "deck" else "") + "0" * 64
    _fails(report, message=digest)


@pytest.mark.parametrize("path", [
    "schema_version", "engine", "status", "top", "reference_top", "error_count", "category_error_counts",
    "power_connectivity", "power_connectivity.status", "power_connectivity.findings", "power_connectivity.finding_count",
    "power_connectivity.unchecked_expected_pins", "power_connectivity.excluded_pins", "power_connectivity.power_pins",
    "power_connectivity.expected_nets", "power_connectivity.power_pins_derivation.corroborated",
    "power_connectivity.instance_count", "provenance.klt_version", "provenance.klayout_version",
    "provenance.klayout_version_mismatch", "provenance.pdk", "provenance.pdk.version", "layout", "reference",
    "environment.layout_sha256", "environment.reference_sha256", "environment.engine_version",
    "environment.extracted_netlist", "provenance.input", "provenance.deck", "provenance.deck.released",
    "provenance.pin_order_sources", "reference_conversion", "reference_conversion.pdk_root", "abstract_cells", "def_net_names",
    "abstracted_cells", "options.power_connectivity", "options.anchor_top_level_pins", "options.flatten_reference",
    "options.combine_devices", "options.supply_nets",
])
def test_each_pinned_field_is_read(path):
    value = {
        "schema_version": 2, "engine": "netgen", "status": "mismatch", "top": "other", "reference_top": "other",
        "error_count": 1, "category_error_counts": {"net.unmatched": 1}, "power_connectivity": None,
        "power_connectivity.status": "mismatch", "power_connectivity.findings": [{"rule": "power.unexpected_pin_net"}],
        "power_connectivity.finding_count": 1, "power_connectivity.unchecked_expected_pins": ["VNB"],
        "power_connectivity.excluded_pins": [{"pin": "VNB"}], "power_connectivity.power_pins": ["VGND", "VPWR"],
        "power_connectivity.expected_nets": {"VGND": "VSS", "VPWR": "VDD"},
        "power_connectivity.power_pins_derivation.corroborated": False, "power_connectivity.instance_count": 0,
        "provenance.klt_version": "0.8.0", "provenance.klayout_version": "0.30.12",
        "provenance.klayout_version_mismatch": True, "provenance.pdk": None,
        "provenance.pdk.version": "open_pdks 0000000000000000000000000000000000000000",
        "layout": {"path": None, "scope": "external"}, "reference": {"path": None, "scope": "external"},
        "environment.layout_sha256": "0" * 64, "environment.reference_sha256": "0" * 64,
        "environment.engine_version": "0.30.12", "environment.extracted_netlist": "/tmp/x.spice",
        "provenance.input": {"content_hash": "sha256:" + "0" * 64, "role": "netlist"},
        "provenance.deck": {"name": "gf180mcu", "content_hash": "x", "released": True},
        "provenance.deck.released": False,
        "provenance.pin_order_sources": [{"library": "other", "path": "/pdk/other.spice", "cells": 3}],
        "reference_conversion": {"form": "subckt-call"}, "reference_conversion.pdk_root": "/home/me/pdk",
        "abstract_cells": ["sky130_fd_sc_hd__inv_*"], "abstracted_cells": [],
        "def_net_names": True,
        "options.power_connectivity": False, "options.anchor_top_level_pins": False,
        "options.flatten_reference": True, "options.combine_devices": True, "options.supply_nets": [],
    }[path]
    _fails(_changed(_report(), **{path: value}), message=NAMED[path])


def test_reduced_report_cannot_attest_the_full_routed_layout(monkeypatch):
    monkeypatch.setattr(lvs_check, "ROOT", ROOT)
    _fails(_report(), message="environment.layout_sha256")


def test_an_error_severity_mismatch_fails_even_when_status_matches():
    report = _report()
    report["mismatches"].append({"category": "pin.unmatched", "severity": "error"})
    report["mismatch_count"] += 1
    _fails(report, message="error-severity")


def test_a_warning_outside_the_listed_ones_fails():
    report = _report()
    report["mismatches"].append({"category": "net.merged", "severity": "warning"})
    report["mismatch_count"] += 1
    _fails(report, message="warning categories")


def test_an_unresolved_or_missing_pin_source_fails():
    for source in (None, "unresolved", "labels"):
        report = _report()
        report["abstracted_cells"][0]["resolution_source"] = source
        _fails(report, message="labels")
    report = _report()
    del report["abstracted_cells"][0]["resolution_source"]
    _fails(report, message="labels")


def test_an_absolute_host_path_fails():
    report = _report()
    report["mismatches"][-1]["description"] = "removed sky130_fd_sc_hd__fill_1 from /home/me/flow/lvs/out"
    _fails(report, message="absolute host path at mismatches[")


@pytest.mark.parametrize("key", ["VPWR", "VGND", "VPB", "VNB"])
def test_the_request_must_declare_every_supply_pin(key):
    request = lvs_check.policy()
    del request["options"]["power_connectivity"]["expected_nets"][key]
    _fails(_report(), request, message="request.options")


def test_the_request_must_not_relax_the_compare():
    policy = lvs_check.policy()
    for request in (
        _changed(policy, **{"options.power_connectivity": False}),
        _removed(policy, "options.keep_extracted"),
        _changed(policy, **{"options.anchor_top_level_pins": False}),
        _changed(policy, **{"layout.abstract_cells": []}),
        _changed(policy, **{"layout.abstract_cell_lef": ["sky130_fd_sc_hd.lef"]}),
        _changed(policy, **{"reference.pdk_root": "/home/me/pdk"}),
        _changed(policy, **{"reference.pin_order_files": ["stub.spice"]}),
        _changed(policy, **{"options.supply_nets": []}),
        _changed(policy, **{"engine": "netgen"}),
        _removed(policy, "portable_paths"),
        _removed(policy, "options"),
    ):
        _fails(_report(), request, message="request.")


def _manifest():
    return {"evidence": {"2": {"file": lvs_check.ITEM2.as_posix(), "content_hash": "sha256:" + STREAM_SHA},
                         "4": {"file": lvs_check.REPORT.as_posix(), "content_hash": "sha256:" + STREAM_SHA}}}


def test_citation_binds_the_report_to_the_stream():
    lvs_check.check_citation(lvs_check.REPORT, _report(), _manifest())


def test_citation_refuses_another_binding():
    report = _report()
    for manifest in (_changed(_manifest(), **{"evidence.4.content_hash": "sha256:" + REFERENCE_SHA}),
                     _changed(_manifest(), **{"evidence.4.file": "manifests/reports/lvs/other.json"}),
                     _changed(_manifest(), **{"evidence.2.content_hash": "sha256:" + "1" * 64}),
                     _removed(_manifest(), "evidence.4")):
        with pytest.raises(SystemExit) as caught:
            lvs_check.check_citation(lvs_check.REPORT, report, manifest)
        assert "cites item 4 as" in str(caught.value) or "item 2 does not cite" in str(caught.value)
    with pytest.raises(SystemExit, match="not the cited"):
        lvs_check.check_citation("manifests/reports/lvs/other.json", report, _manifest())


def test_citation_refuses_a_second_report_beside_the_cited_one(tmp_path, monkeypatch):
    reports = tmp_path / "manifests" / "reports" / "lvs"
    reports.mkdir(parents=True)
    report = reports / "baseband_top.json"
    report.write_text("{}")
    monkeypatch.setattr(lvs_check, "REPORTS", reports)
    monkeypatch.setattr(lvs_check, "REPORT", report)
    lvs_check.check_citation(report, _report(), _manifest())
    (reports / "stale.json").write_text("{}")
    with pytest.raises(SystemExit, match="sit beside"):
        lvs_check.check_citation(report, _report(), _manifest())


def test_record_names_the_request_and_report_bytes(tmp_path):
    report_path = tmp_path / "scratch.json"
    report_path.write_text(json.dumps(_report()))
    report = _report()
    log = tmp_path / lvs_check.PROGRESS_LOG
    log.write_text("three-cell control\n")
    record = {"schema": lvs_check.RECORD_SCHEMA,
              "layout_checkpoint_resumed": report["layout_checkpoint"]["resumed"],
              "progress": {"path": log.name, "sha256": hashlib.sha256(log.read_bytes()).hexdigest()},
              "request": {"path": lvs_check.REQUEST.as_posix(),
                          "sha256": hashlib.sha256((ROOT / lvs_check.REQUEST).read_bytes()).hexdigest()},
              "report": {"path": lvs_check.REPORT.as_posix(),
                         "sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
                         "bytes": report_path.stat().st_size},
              "warnings": lvs_check.warning_categories(report), "warning_counts": report["category_counts"]}
    lvs_check.check_record(report_path, report, record, tmp_path)
    for changed in ("request.sha256", "report.sha256", "report.bytes", "warnings", "warning_counts",
                    "progress.path", "progress.sha256", "layout_checkpoint_resumed", "schema"):
        with pytest.raises(SystemExit) as caught:
            lvs_check.check_record(report_path, report, _changed(record, **{changed: "0" * 64}), tmp_path)
        assert changed.split(".")[0] in str(caught.value)
    del record["layout_checkpoint_resumed"]
    with pytest.raises(SystemExit, match="layout_checkpoint_resumed"):
        lvs_check.check_record(report_path, report, record, tmp_path)
    record["schema"] = "sky130-ble-baseband.lvs.record/1"
    lvs_check.check_record(report_path, report, record, tmp_path)
    log.write_text("progress from a different run\n")
    with pytest.raises(SystemExit, match="progress"):
        lvs_check.check_record(report_path, report, record, tmp_path)


@pytest.mark.parametrize(("path", "value"), [
    ("declared_pins", ["clock"]), ("top_cell_pins", True), ("pin_source_cells", ["standard_cell"]),
    ("rename_declared_pins", True), ("join_same_named_nets", True), ("same_nets_applied", [["x", "y"]]),
    ("label_layers", {"met1": [68, 5]}), ("layout_conversion", {"form": "subckt-call"}),
    ("parameter_tolerance", 0.5), ("constant_nets_applied", {"1": "vdd"}),
    ("hints_applied", {"cell": [["a", "b"]]}), ("options.ignore_mos_bulk", True),
    ("options.supply_nets", ["unused_rail"]), ("options.compare_parameters", {"nfet": []}),
    ("options.parameter_tolerance", 0.5), ("options.combine_devices_per_circuit", {"*": True}),
    ("options.normalize_stacks", True), ("options.flatten_layout", True), ("options.unknown", True),
    ("provenance.deck.options", {"unknown": True}), ("top_level_pin_anchoring.anchored_pin_count", 0),
    ("top_level_pin_anchoring.enabled", False), ("abstract_cell_lef", []),
    ("power_connectivity.well_pin_method", None), ("power_connectivity.substrate_pin_method", None),
    ("mismatches_omitted", True), ("warnings", ["unapproved extraction warning"]),
])
def test_rejects_changed_effective_comparison(path, value):
    _fails(_changed(_report(), **{path: value}), message=path.split(".")[0])


def test_unused_approved_warnings_are_optional():
    report = _changed(_report(), mismatches=[], mismatch_count=0, category_counts={})
    assert lvs_check.warning_categories(lvs_check.check(report, lvs_check.policy())) == []


def test_ambiguous_topology_is_not_an_unused_device_class():
    report = _report()
    report["mismatches"][0]["description"] = "nets were paired ambiguously"
    _fails(report, message="topology warning")


def test_only_the_declared_lef_can_supply_missing_pins():
    report = _report()
    for cell in report["abstracted_cells"]:
        cell["lef_path"] = None
    _fails(report, message="no abstracted cell used the library LEF")
    report["abstracted_cells"][0]["lef_path"] = {"scope": "repo", "path": "other.lef"}
    _fails(report, message="lef_path")


@pytest.fixture
def lvs_publication(tmp_path, fixture_tree, monkeypatch):
    """A git checkout of the fixture evidence with a completed run under it. The staged checker
    and the publisher run normally; the external grader alone is a stub, which touches
    flow/build/lvs/grader-ran when it runs and returns the `grade` below."""
    monkeypatch.syspath_prepend(ROOT)
    from flow.lvs import publish

    shutil.copytree(fixture_tree, tmp_path, dirs_exist_ok=True)
    for name in ("flow/lvs/run.sh", "flow/lvs/lvs_check.py", "flow/pnr/run.sh", "flow/pnr/pdk_check.py",
                 "flow/pnr/evidence_io.py", "flow/versions.mk", "verification/fv/envelope_check.py",
                 "verification/tool_pins.py", ".gitignore"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, tmp_path / name)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(lvs_check, "ROOT", tmp_path)
    monkeypatch.setattr(publish, "ROOT", tmp_path)
    _write(tmp_path, lvs_check.MANIFEST, _manifest())
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "."], check=True)
    completed = publish.COMPLETED
    completed.mkdir(parents=True)
    shutil.copy2(FIXTURE / "report.json", completed / "baseband_top.json")
    (completed / "baseband_top.stderr.log").write_text("fixture run\n")
    (completed / "elapsed_s").write_text("1\n")
    report = _report()
    execution = {"request_sha256": hashlib.sha256(lvs_check.REQUEST.read_bytes()).hexdigest(),
                 "tools": publish._tools(report), "flow": {}}
    grade = {"items": [{"tier": "T1", "id": 4, "status": "met",
                        "citation": {**_manifest()["evidence"]["4"], "input_verified": True}}]}
    ran = tmp_path / publish.SCRATCH / "grader-ran"
    grader = [sys.executable, "-c",
              f"import pathlib; pathlib.Path({str(ran)!r}).touch(); print({json.dumps(grade)!r})"]
    return SimpleNamespace(publish=publish, execution=execution, grade=grade, grader=grader, ran=ran, report=report)


def _publish(lvs_publication, grader=None, day="2026-12-20"):
    """Publish the completed run as started on DAY, then track what it installed."""
    lvs_publication.execution["started_utc"] = day + "T01:02:03Z"
    _write(lvs_publication.publish.COMPLETED, "execution.json", lvs_publication.execution)
    lvs_publication.publish.publish(lvs_publication.grader if grader is None else grader)
    subprocess.run(["git", "add", "."], check=True)


def _installed():
    """The bytes of every file an LVS publication installs."""
    files = [lvs_check.REPORT, lvs_check.MANIFEST, lvs_check.CURRENT, *lvs_check.RECORDS.rglob("*"),
             Path("manifests/sky130-ble-baseband.signoff.json")]
    return {path: path.read_bytes() for path in files if path.is_file()}


def test_second_publication_selects_its_own_record(lvs_publication):
    for day, filename in (("2026-12-20", "report.json"), ("2026-12-21", "report-resumed.json")):
        shutil.copy2(FIXTURE / filename, lvs_publication.publish.COMPLETED / "baseband_top.json")
        report = json.loads((FIXTURE / filename).read_text())
        _publish(lvs_publication, day=day)
        subprocess.run(["bash", "flow/lvs/run.sh", "check"], check=True)
        assert json.loads(lvs_check.CURRENT.read_text()) == {"date": day}
        record = json.loads((lvs_check.RECORDS / day / "record.json").read_text())
        assert record["layout_checkpoint_resumed"] is report["layout_checkpoint"]["resumed"]
        assert record["warnings"] == sorted(report["category_counts"])
        assert record["warning_counts"] == report["category_counts"]
    assert len(list(lvs_check.RECORDS.glob("*/record.json"))) == 2


@pytest.mark.parametrize("command", ["record", "verdict"])
@pytest.mark.parametrize("override", [
    {"input_verified": False}, {"input_verified": None}, {"file": "other.json"}, {"content_hash": "sha256:" + "0" * 64},
])
def test_met_grade_must_verify_the_cited_report_and_stream(lvs_publication, command, override):
    _publish(lvs_publication)
    installed = _installed()
    grade = copy.deepcopy(lvs_publication.grade)
    grade["items"][0]["citation"].update(override)
    grader = [sys.executable, "-c", f"print({json.dumps(grade)!r})"]
    with pytest.raises(SystemExit, match="input_verified"):
        if command == "record":
            _publish(lvs_publication, grader=grader, day="2026-12-21")
        else:
            lvs_publication.publish.regenerate_verdict(grader)
    assert _installed() == installed
    assert not list(lvs_publication.publish.SCRATCH.glob("lvs-publish-*"))


def test_collected_run_is_published_despite_an_overlapping_local_run(lvs_publication):
    publish = lvs_publication.publish
    download = publish.SCRATCH.parent / "lvs-batch/group.x/completed"
    shutil.copytree(publish.COMPLETED, download)
    _write(download, "execution.json", {**lvs_publication.execution, "started_utc": "2026-12-27T01:02:03Z"})
    (download / "baseband_top.stderr.log").write_text("batch run\n")
    before = {path.name: path.read_bytes() for path in download.iterdir()}
    # A local run finishing after the collection writes its own completed/.
    (publish.COMPLETED / "baseband_top.stderr.log").write_text("local run\n")
    publish.publish(lvs_publication.grader, download)
    selected = json.loads(lvs_check.CURRENT.read_text())["date"]
    assert (lvs_check.RECORDS / selected / "baseband_top.stderr.log").read_text() == "batch run\n"
    assert {path.name: path.read_bytes() for path in download.iterdir()} == before


def test_verdict_of_record_regenerates_from_the_tracked_files(lvs_publication):
    publish = lvs_publication.publish
    _publish(lvs_publication)
    installed = _installed()
    publish.VERDICT.unlink()
    lvs_publication.ran.unlink()
    publish.regenerate_verdict(lvs_publication.grader)
    assert json.loads(publish.VERDICT.read_text()) == lvs_publication.grade
    # The committed record is the one the tracked files reproduce; the evidence did not move.
    assert {path: path.read_bytes() for path in installed} == installed
    assert lvs_publication.ran.exists()
    assert not list(publish.SCRATCH.glob("lvs-publish-*"))


def test_verdict_regeneration_can_record_an_unmet_item(lvs_publication):
    publish = lvs_publication.publish
    _publish(lvs_publication)
    installed = _installed()
    grade = {"items": [{"tier": "T1", "id": 4, "status": "unmet", "reason": "check_failed", "citation": None}]}
    grader = [sys.executable, "-c", f"print({json.dumps(grade)!r}); raise SystemExit(3)"]
    with pytest.raises(SystemExit, match="expected T1 item 4 to grade met"):
        _publish(lvs_publication, grader=grader, day="2026-12-21")
    assert _installed() == installed
    publish.regenerate_verdict(grader)
    assert json.loads(publish.VERDICT.read_text()) == grade
    assert _installed() == {**installed, publish.VERDICT: publish.VERDICT.read_bytes()}


def test_untracked_driver_inputs_reach_the_staged_checker(lvs_publication):
    publish, grade = lvs_publication.publish, lvs_publication.grade
    # A run recorded before its driver is committed: the index holds none of the driver's inputs.
    inputs = [path.as_posix() for path in publish.DRIVER]
    assert {"flow/pnr/evidence_io.py", "verification/tool_pins.py"} <= set(inputs)
    subprocess.run(["git", "rm", "-q", "--cached", *inputs], check=True)
    tracked = set(subprocess.check_output(["git", "ls-files"], text=True).split())
    assert tracked.isdisjoint(inputs)
    # The grader runs in the stage, so it can report which driver inputs stood beside the evidence.
    grader = [sys.executable, "-c", f"import json, os; grade = {grade!r}\n"
              f"grade['staged'] = [path for path in {inputs!r} if os.path.isfile(path)]\nprint(json.dumps(grade))"]
    _publish(lvs_publication, grader=grader)
    assert json.loads(publish.VERDICT.read_text())["staged"] == inputs
    subprocess.run(["bash", "flow/lvs/run.sh", "check"], check=True)


@pytest.mark.parametrize("failure", ["missing_citation", "failing_checker", "grader_exit"])
def test_refused_publication_leaves_installed_evidence_intact(lvs_publication, failure):
    publish, grader = lvs_publication.publish, lvs_publication.grader
    _publish(lvs_publication)
    exception, message, graded = subprocess.CalledProcessError, "exit status 2", True
    if failure == "missing_citation":
        # The publisher rewrites item 4 alone; a citation under another item reaches the stage as cited.
        _write(lvs_check.ROOT, lvs_check.MANIFEST, _changed(_manifest(), **{"evidence.5": [
            {"file": "manifests/reports/sta/routed.json", "content_hash": "sha256:" + "0" * 64}]}))
        exception, message, graded = SystemExit, "cites files the index does not track", False
    elif failure == "failing_checker":
        # The item-2 citation is the staged checker's to verify, not the publisher's.
        _write(lvs_check.ROOT, lvs_check.MANIFEST,
               _changed(_manifest(), **{"evidence.2.content_hash": "sha256:" + "1" * 64}))
        exception, message, graded = subprocess.CalledProcessError, "flow/lvs/run.sh', 'check", False
    else:
        code = f"import pathlib; pathlib.Path({str(lvs_publication.ran)!r}).touch(); raise SystemExit(2)"
        grader = [sys.executable, "-c", code]
    installed = _installed()
    lvs_publication.ran.unlink()
    with pytest.raises(exception, match=message):
        publish.publish(grader)
    assert lvs_publication.ran.exists() is graded
    assert {path: path.read_bytes() for path in installed} == installed
