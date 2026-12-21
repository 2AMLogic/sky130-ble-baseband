"""Controls for the LVS evidence checker under flow/lvs/.

`lvs_check.py` is driven on a minimal `klt lvs` response of the committed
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
"""

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "flow" / "lvs"))
import lvs_check  # noqa: E402

REFERENCE_SHA = lvs_check.receipt_digest(lvs_check.REFERENCE.as_posix())
STREAM_SHA = hashlib.sha256((ROOT / lvs_check.STREAM).read_bytes()).hexdigest()
PIN_ORDER = f"$PDK_ROOT/{lvs_check.PDK_VARIANT}/libs.ref/{lvs_check.LIBRARY}/spice/{lvs_check.LIBRARY}.spice"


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
    "environment.extracted_netlist": "host path", "provenance.input": "provenance.input",
    "provenance.deck": "provenance.deck", "provenance.deck.released": "provenance.deck",
    "provenance.pin_order_sources": "pin_order_sources", "reference_conversion": "reference_conversion is",
    "reference_conversion.pdk_root": "reference_conversion is", "abstract_cells": "abstract_cells is",
    "def_net_names": "DEF names", "abstracted_cells": "abstracted no standard cell",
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
    """A `klt lvs --format json` response of the committed request."""
    pins = list(lvs_check.EXPECTED_NETS)
    entries = [{"category": category, "severity": "warning"} for category in lvs_check.WARNINGS]
    return {
        "schema_version": 3,
        "engine": "klayout",
        "layout": {"path": lvs_check.STREAM.as_posix(), "scope": "repo"},
        "reference": {"path": lvs_check.REFERENCE.as_posix(), "scope": "repo"},
        "reference_conversion": {"form": "gate-level-verilog", "library": lvs_check.LIBRARY,
                                 "pdk": lvs_check.PDK_VARIANT, "pdk_root": None, "pin_order_files": None},
        "abstract_cells": list(lvs_check.ABSTRACT_CELLS),
        "abstracted_cells": [{"cell": "sky130_fd_sc_hd__inv_1", "instance_count": 1411, "pin_count": 6,
                              "resolution_source": "in_cell_labels", "lef_path": None}],
        "top": lvs_check.TOP,
        "reference_top": lvs_check.TOP,
        "parameter_tolerance": None,
        "options": {"combine_devices": False, "combine_devices_max_attempts": 5,
                    "combine_devices_per_circuit": None, "flatten_layout": False, "flatten_reference": False,
                    "netgen_setup": None, "parameter_tolerance": None, "compare_parameters": None,
                    "power_connectivity": {"expected_nets": dict(lvs_check.EXPECTED_NETS)},
                    "anchor_top_level_pins": None},
        "hints_applied": None,
        "constant_nets_applied": None,
        "status": "match",
        "power_connectivity": {
            "status": "match", "reason": None, "power_pins": sorted(pins),
            "power_pins_derivation": {"rule": "declared-by-every-instantiated-master", "masters": ["A", "B"],
                                      "master_count": 2, "corroborated": True, "reason": None},
            "instance_count": 469446, "expected_nets": dict(sorted(lvs_check.EXPECTED_NETS.items())),
            "unchecked_expected_pins": [], "excluded_pins": [], "findings": [], "finding_count": 0,
        },
        "body_verification": {"status": "unchecked", "reason": "pre-extracted layout"},
        "device_parameter_coverage": [],
        "mismatch_count": len(entries),
        "error_count": 0,
        "category_counts": {category: 1 for category in lvs_check.WARNINGS},
        "category_error_counts": {},
        "counts": {"nets": {"layout": 7, "reference": 7, "matched": 7},
                   "devices": {"layout": 0, "reference": 0, "matched": 0},
                   "pins": {"layout": 148, "reference": 146, "matched": 146}},
        "device_classes": ["nfet", "pfet"],
        "environment": {"engine": "klayout", "engine_version": lvs_check.KLAYOUT_PIN,
                        "netgen_binary": None, "layout_sha256": STREAM_SHA, "reference_sha256": REFERENCE_SHA,
                        "extracted_netlist": None},
        "provenance": {"klt_version": lvs_check.klt_pin(), "klt_git_commit": "046ba746",
                       "klayout_version": lvs_check.KLAYOUT_PIN, "klayout_version_mismatch": False,
                       "pdk": {"name": lvs_check.PDK_VARIANT, "source": "$PDK_ROOT",
                               "version": "open_pdks " + lvs_check.PDK_REVISION},
                       "deck": {"name": lvs_check.DECK, "content_hash": "sha256:" + "0" * 64, "released": True},
                       "input": {"content_hash": "sha256:" + STREAM_SHA, "role": "layout"},
                       "pin_order_sources": [{"library": lvs_check.LIBRARY, "path": PIN_ORDER, "cells": 437}]},
        "mismatches": entries,
        "net_correspondence": [],
    }


def _fails(report, request=None, message=None):
    with pytest.raises(SystemExit) as caught:
        lvs_check.check(report, request or lvs_check.policy())
    assert str(caught.value).startswith("ERROR: "), str(caught.value)
    if message:
        assert message in str(caught.value), str(caught.value)


def test_positive_control_is_the_committed_request():
    report = lvs_check.check(_report(), lvs_check.policy())
    assert report["status"] == report["power_connectivity"]["status"] == "match"
    assert lvs_check.warning_categories(report) == lvs_check.WARNINGS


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
    for source in (None, "lef_abstract", "labels"):
        report = _report()
        report["abstracted_cells"][0]["resolution_source"] = source
        _fails(report, message="labels")
    report = _report()
    del report["abstracted_cells"][0]["resolution_source"]
    _fails(report, message="labels")


def test_an_absolute_host_path_fails():
    report = _report()
    report["mismatches"][0]["description"] = "removed sky130_fd_sc_hd__fill_1 from /home/me/flow/lvs/out"
    _fails(report, message="absolute host path at mismatches[0].description")


@pytest.mark.parametrize("key", ["VPWR", "VGND", "VPB", "VNB"])
def test_the_request_must_declare_every_supply_pin(key):
    request = lvs_check.policy()
    del request["options"]["power_connectivity"]["expected_nets"][key]
    _fails(_report(), request, message="request.options")


def test_the_request_must_not_relax_the_compare():
    policy = lvs_check.policy()
    for request in (
        _changed(policy, **{"options.power_connectivity": False}),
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
    record = {"request": {"path": lvs_check.REQUEST.as_posix(),
                          "sha256": hashlib.sha256((ROOT / lvs_check.REQUEST).read_bytes()).hexdigest()},
              "report": {"path": lvs_check.REPORT.as_posix(),
                         "sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
                         "bytes": report_path.stat().st_size},
              "warnings": list(lvs_check.WARNINGS)}
    lvs_check.check_record(report_path, report, record)
    for changed in ("request.sha256", "report.sha256", "report.bytes", "warnings"):
        with pytest.raises(SystemExit) as caught:
            lvs_check.check_record(report_path, report, _changed(record, **{changed: "0" * 64}))
        assert changed.split(".")[0] in str(caught.value)
