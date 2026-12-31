"""Read a `klt lvs --format json` report against its request, the receipts and the run that made it.

    flow/lvs/lvs_check.py REPORT --request REQUEST
    flow/lvs/lvs_check.py REPORT --request REQUEST --manifest MANIFEST
    flow/lvs/lvs_check.py REPORT --request REQUEST --record RECORD

Fails when the request is not the item-4 policy -- the committed OASIS against
the as-built netlist of the route that wrote it, every standard cell abstracted
to a pin-only black box, the library's four supply pins each declared with
`expected_nets` -- when the report was not made by the pinned klt and KLayout
builds on the pinned PDK, does not compare the two artifacts its request names
(the stream bound by the item-2 envelope, the netlist by the route-outputs
receipt), is not `match` on both the signal and the power/ground verdict, leaves
a declared supply pin unchecked, carries an error, a warning the policy does not
list, or an absolute host path. `--manifest` also fails unless the block
manifest cites the report under item 4 with the stream's digest and nothing
else under `manifests/reports/lvs/`. `--record` fails unless the committed run
record binds the request, report and progress log and agrees with the report
on warnings and checkpoint reuse. Read-only and stdlib-only:
the signoff CI job runs it without a PDK or klt.
"""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "flow" / "pnr"), str(ROOT / "verification" / "fv"), str(ROOT / "verification")]
from envelope_check import host_path_problems  # noqa: E402
from pdk_check import check_identity  # noqa: E402
from tool_pins import read_klt_pin  # noqa: E402

#: The item-4 policy, as the committed request states it.
REQUEST = Path("flow/lvs/request.json")
REPORTS = Path("manifests/reports/lvs")
REPORT = REPORTS / "baseband_top.json"
RECORDS = Path("flow/lvs/records")
CURRENT = RECORDS / "current.json"
RECORD_SCHEMA = "sky130-ble-baseband.lvs.record/2"
PROGRESS_LOG = "baseband_top.stderr.log"
MANIFEST = Path("manifests/sky130-ble-baseband.json")
STREAM = Path("layout/baseband_top.oas")
ITEM2 = Path("manifests/item2-attestation.json")
PNR_REPORT = Path("manifests/reports/pnr.json")
#: The reference: the as-built netlist of the route, in the scratch the
#: requests address and under the name the route-outputs receipt gives it.
REFERENCE = Path("flow/build/pnr/out/baseband_top.v")
RECEIPT = Path("flow/pnr/records/2026-12-20/attempt9-route-outputs-artifact.json")
TOP = "baseband_top"
#: Where klt keeps the extracted layout netlist and its checkpoint.
EXTRACTED = Path("flow/lvs/.klt/lvs/baseband_top.spice")
LIBRARY = "sky130_fd_sc_hd"
DECK = "sky130"
# Content hashes from the released klt deck and the open_pdks SPICE library
# used by the routed control. The offline publication check needs both.
DECK_CONTENT_HASH = "sha256:35f4e081620dbf5416ec0cdc3982552344c33d7a28a6c2027a001d6ff79a99e8"
PIN_ORDER_SHA256 = "6dec6626decd1ee15afacafab9925b1a336ab344b7b5e1bec9d7483f2a6badc3"
ABSTRACT_CELLS = ["sky130_fd_sc_hd__*"]
LEF_SHA256 = "3a3ea4e9d0973402702764d897659e52fe3d413eb48c306cd811de40a75264fa"
# Measured with the library LEF on a routed control (see README). The
# separate flat substrate check sees both the cell and parent ground labels.
EXPECTED_NETS = {"VPWR": "VDD", "VGND": "VSS", "VPB": "VDD", "VNB": "VGND,VSS"}
ALLOWED_WARNINGS = {"topology", "topology.power_only_pruned", "topology.reference_port_alias_joined",
                    "topology.top_level_pins_anchored"}
# The engine klt 0.10.15 was tested against, used to interpret its advisory
# mismatch flag. The actual run must still use the repository's exact pins.
KLT_TESTED_KLAYOUT = "0.30.14"


def _fail(message):
    sys.exit(f"ERROR: LVS report: {message}")


def _pin(pattern, path):
    found = re.findall(pattern, (ROOT / path).read_text(), re.M)
    if len(found) != 1:
        _fail(f"{path}: expected exactly one {pattern!r} match, found {len(found)}")
    return found[0].strip()


def klt_pin():
    """The klt build the signoff workflow installs."""
    try:
        return read_klt_pin(ROOT)
    except (OSError, ValueError) as exc:
        _fail(str(exc))


KLAYOUT_PIN = _pin(r'^KLAYOUT_PIN="([^"]+)"$', "flow/pnr/run.sh")
PDK_VARIANT = _pin(r"^PDK_VARIANT *:= *(\S+)", "flow/versions.mk")
PDK_REVISION = _pin(r"^PDK_REV *:= *(\S+)", "flow/versions.mk")
LEF = f"$PDK_ROOT/{PDK_VARIANT}/libs.ref/{LIBRARY}/lef/{LIBRARY}.lef"


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load(path):
    try:
        document = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        _fail(f"{path} is not readable JSON: {exc}")
    if not isinstance(document, dict):
        _fail(f"{path} is not a JSON object")
    return document


def policy():
    """The request the item-4 policy states, with the paths a request under
    flow/lvs/ uses to reach the stream and the reference."""
    return {
        "schema": "klt.lvs.request/1",
        "engine": "klayout",
        "portable_paths": True,
        "layout": {"file": "../../" + STREAM.as_posix(), "deck": DECK, "top": TOP,
                   "abstract_cells": list(ABSTRACT_CELLS),
                   "abstract_cell_lef": [LEF]},
        "reference": {"netlist": (Path("..") / REFERENCE.relative_to("flow")).as_posix(), "top": TOP,
                      "form": "gate-level-verilog", "library": LIBRARY, "pdk": PDK_VARIANT},
        "options": {"keep_extracted": True, "resume_extract": True,
                    "power_connectivity": {"expected_nets": dict(EXPECTED_NETS)}},
    }


def check_request(request):
    """Fail unless the request is exactly the item-4 policy: each field as
    stated and no other, so no option can weaken the compare unnoticed."""
    expected = policy()
    if request != expected:
        for key in sorted(expected):
            if request.get(key) != expected[key]:
                _fail(f"request.{key} is {json.dumps(request.get(key), sort_keys=True)}, not the policy's "
                      f"{json.dumps(expected[key], sort_keys=True)}")
        _fail("request is not the item-4 policy")
    return request


def receipt_digest(name):
    """The SHA-256 the committed route-outputs receipt gives an artifact name."""
    entries = [entry for entry in _load(ROOT / RECEIPT)["entries"] if entry.get("name") == name]
    if len(entries) != 1:
        _fail(f"{RECEIPT} names {name} {len(entries)} times, expected once")
    return entries[0]["sha256"]


def stream_digest():
    """The SHA-256 of the committed stream, as the item-2 envelope and the P&R
    response's conversion record bind it and as the bytes hash."""
    digest = _sha256(ROOT / STREAM)
    bound = _load(ROOT / ITEM2)["provenance"]["input"]["content_hash"]
    if bound != "sha256:" + digest:
        _fail(f"{STREAM} hashes to {digest} but {ITEM2} binds {bound}")
    record = (_load(ROOT / PNR_REPORT).get("stream") or {}).get("sha256")
    if record != digest:
        _fail(f"{PNR_REPORT} records stream sha256 {record}, not the stream's {digest}")
    return digest


def warning_categories(report):
    """The report's warning categories, sorted and without repeats."""
    return sorted({entry.get("category") for entry in report.get("mismatches") or []})


def resumed_extraction(report):
    """Whether klt read the layout netlist from its retained checkpoint; fail on an unreadable block.

    A resumed run reads SPICE back, which uppercases the layout's names."""
    checkpoint = report.get("layout_checkpoint")
    if not isinstance(checkpoint, dict) or checkpoint.get("requested") is not True:
        _fail(f"layout_checkpoint is {checkpoint!r}, not the requested resume_extract block")
    resumed = checkpoint.get("resumed")
    if resumed is False:
        if checkpoint.get("path") is not None or checkpoint.get("written_by") is not None:
            _fail(f"layout_checkpoint did not resume but names a checkpoint: {checkpoint!r}")
    elif resumed is True:
        if checkpoint.get("path") != {"path": EXTRACTED.as_posix(), "scope": "repo"}:
            _fail(f"layout_checkpoint.path is {checkpoint.get('path')!r}, not {EXTRACTED}")
        if checkpoint.get("written_by") != {"klt_version": klt_pin(), "klayout_version": KLAYOUT_PIN}:
            _fail(f"layout_checkpoint was written by {checkpoint.get('written_by')!r}, not the pinned builds")
    else:
        _fail(f"layout_checkpoint.resumed is {resumed!r}")
    return resumed


def check_pin_difference(difference, resumed=False):
    """Require signal ports to agree after klt accounts for the substrate pin."""
    if not isinstance(difference, dict):
        _fail("missing pin_set_difference object")
    synthesized = difference.get("deck_synthesized_layout_pins")
    if synthesized not in ([], ["VSUBS" if resumed else "vsubs"]):
        _fail(f"pin_set_difference.deck_synthesized_layout_pins is {synthesized!r}, expected only the sky130 substrate")
    for field, allowed in (("layout_only_pins", ("VDD", "VSS")), ("reference_only_pins", ())):
        pins = difference.get(field)
        if not isinstance(pins, list) or any(pin not in allowed for pin in pins):
            _fail(f"pin_set_difference.{field} is {pins!r}, allowed pins are {list(allowed)!r}")
        if len(pins) != len(set(pins)):
            _fail(f"pin_set_difference.{field} contains duplicate pins: {pins!r}")
        count = difference.get(field + "_count")
        if type(count) is not int or count != len(pins):
            _fail(f"pin_set_difference.{field}_count is {count!r}, expected {len(pins)}")
        if difference.get(field + "_truncated") is not False:
            _fail(f"pin_set_difference.{field}_truncated must be false")


def check_settings(report, request):
    """Compare klt's effective options and extraction echoes to the full-top request."""
    expected = {
        "combine_devices": False, "combine_devices_max_attempts": 25, "combine_devices_per_circuit": None,
        "flatten_layout": False, "flatten_reference": False, "netgen_setup": None,
        "parameter_tolerance": None, "compare_parameters": None,
        "power_connectivity": request["options"]["power_connectivity"], "anchor_top_level_pins": None,
        "strict_top_level_pin_count": False, "compare_mos_flavour": False, "ignore_mos_bulk": False,
        "supply_nets": ["GND", "VCC", "VDD", "VGND", "VPWR", "VSS"],
        "finfet_bulk": None, "normalize_stacks": False,
    }
    options = report.get("options")
    if not isinstance(options, dict):
        _fail("missing effective options")
    for key in sorted(options.keys() | expected.keys()):
        if (key not in expected or key not in options
                or type(options[key]) is not type(expected[key]) or options[key] != expected[key]):
            _fail(f"options.{key} differs from the effective request")
    for key in ("declared_pins", "top_cell_pins", "pin_source_cells", "rename_declared_pins",
                "join_same_named_nets", "def_pins", "def_net_names", "label_layers", "layout_conversion",
                "same_nets_applied"):
        if key in report:
            _fail(f"unexpected {key} on the full-top compare")
    for key in ("hints_applied", "constant_nets_applied", "parameter_tolerance"):
        if key not in report or report[key] is not None:
            _fail(f"expected null {key} on the full-top compare")
    anchoring = report.get("top_level_pin_anchoring") or {}
    count = anchoring.get("anchored_pin_count")
    if anchoring.get("enabled") is not True or type(count) is not int or count <= 0:
        _fail("top_level_pin_anchoring shows no anchored boundary pins")
    check_pin_difference(report.get("pin_set_difference"), resumed_extraction(report))


def check(report, request):
    """Fail unless the report is this request's `match` run on the pinned tools and PDK; return it."""
    check_request(request)
    if report.get("schema_version") != 3 or report.get("engine") != "klayout":
        _fail(f"not a klt lvs schema-3 response of the klayout engine: schema_version "
              f"{report.get('schema_version')!r}, engine {report.get('engine')!r}")
    if report.get("status") != "match":
        _fail(f"status is {report.get('status')!r}, not 'match'")
    # The Verilog-to-SPICE conversion uppercases the reference circuit.
    layout_top = TOP.upper() if resumed_extraction(report) else TOP
    if report.get("top") != layout_top or report.get("reference_top") != TOP.upper():
        _fail(f"compared tops are {report.get('top')!r} and {report.get('reference_top')!r}, "
              f"expected {layout_top!r} and {TOP.upper()!r}")
    entries = report.get("mismatches")
    if not isinstance(entries, list) or report.get("mismatch_count") != len(entries):
        _fail("mismatches is not a list of mismatch_count entries")
    errors = [entry for entry in entries if entry.get("severity") != "warning"]
    if errors or report.get("error_count") != 0:
        _fail(f"{len(errors) or report.get('error_count')} error-severity mismatch(es)")
    unexpected = set(warning_categories(report)) - ALLOWED_WARNINGS
    if unexpected:
        _fail(f"unapproved warning categories: {sorted(unexpected)!r}")
    for entry in entries:
        if entry["category"] == "topology":
            # klt also uses this broad category for ambiguous pairings.
            name = (entry.get("device") or {}).get("class")
            if not name or entry.get("description") != (
                    "device class has no counterpart on the other side, but no devices of this class "
                    f"were extracted either -- not a real topology mismatch: '{name}'"):
                _fail("unapproved topology warning")
    if report.get("mismatches_omitted") is not False:
        _fail("mismatches_omitted must be false")
    if report.get("category_counts") != dict(Counter(entry["category"] for entry in entries)):
        _fail("category_counts disagrees with mismatches")
    if report.get("warnings") != []:
        _fail(f"unapproved extraction warnings: {report.get('warnings')!r}")
    if report.get("category_error_counts"):
        _fail(f"category_error_counts is {report['category_error_counts']!r}, not empty")
    power = report.get("power_connectivity")
    if not isinstance(power, dict):
        _fail("carries no power_connectivity block")
    if power.get("status") != "match":
        _fail(f"power_connectivity.status is {power.get('status')!r} ({power.get('reason')!r}), not 'match'")
    if power.get("findings") != [] or power.get("finding_count") != 0:
        _fail(f"power_connectivity reports {len(power.get('findings') or [])} finding(s)")
    if power.get("unchecked_expected_pins") != []:
        _fail(f"power_connectivity never exercised {power['unchecked_expected_pins']!r}")
    if power.get("excluded_pins") != []:
        _fail(f"power_connectivity set aside {power['excluded_pins']!r}")
    if power.get("power_pins") != sorted(EXPECTED_NETS):
        _fail(f"power_connectivity checked {power.get('power_pins')!r}, not {sorted(EXPECTED_NETS)!r}")
    for field, method, pin in (("well_pin_method", "abstract-well-conductor", "VPB"),
                               ("substrate_pin_method", "flat-device-bulk", "VNB")):
        if power.get(field) != {"method": method, "pins": [pin]}:
            _fail(f"power_connectivity.{field} does not verify {pin} by {method}")
    if power.get("expected_nets") != dict(sorted(EXPECTED_NETS.items())):
        _fail(f"power_connectivity.expected_nets is {power.get('expected_nets')!r}, not {EXPECTED_NETS!r}")
    if (power.get("power_pins_derivation") or {}).get("corroborated") is not True:
        _fail("power_connectivity's power-pin universe is not corroborated")
    if type(power.get("instance_count")) is not int or power["instance_count"] <= 0:
        _fail(f"power_connectivity checked {power.get('instance_count')!r} instances")
    provenance = report.get("provenance") or {}
    environment = report.get("environment") or {}
    pin = klt_pin()
    if provenance.get("klt_version") != pin:
        _fail(f"produced by klt {provenance.get('klt_version')!r}, not the signoff pin {pin}")
    if provenance.get("klayout_version") != KLAYOUT_PIN or environment.get("engine_version") != KLAYOUT_PIN:
        _fail(f"produced by KLayout {provenance.get('klayout_version')!r} / "
              f"{environment.get('engine_version')!r}, not the pin {KLAYOUT_PIN}")
    if provenance.get("klayout_version_mismatch") is not (KLAYOUT_PIN != KLT_TESTED_KLAYOUT):
        _fail(f"klayout_version_mismatch is {provenance.get('klayout_version_mismatch')!r}")
    pdk = provenance.get("pdk")
    if not isinstance(pdk, dict):
        _fail("missing PDK identity in provenance.pdk")
    check_identity(pdk.get("name"), pdk.get("version"), PDK_VARIANT, PDK_REVISION)
    if report.get("layout") != {"path": STREAM.as_posix(), "scope": "repo"}:
        _fail(f"layout is {report.get('layout')!r}, not the committed {STREAM}")
    if report.get("reference") != {"path": REFERENCE.as_posix(), "scope": "repo"}:
        _fail(f"reference is {report.get('reference')!r}, not the receipt's {REFERENCE}")
    if environment.get("layout_sha256") != stream_digest():
        _fail(f"environment.layout_sha256 is {environment.get('layout_sha256')!r}, not the stream's")
    if environment.get("reference_sha256") != receipt_digest(REFERENCE.as_posix()):
        _fail(f"environment.reference_sha256 is {environment.get('reference_sha256')!r}, not the receipt's")
    if environment.get("extracted_netlist") != {"path": EXTRACTED.as_posix(), "scope": "repo"}:
        _fail("environment.extracted_netlist does not name the retained layout netlist")
    if environment.get("netgen_binary") is not None:
        _fail(f"names a host path: {environment!r}")
    if provenance.get("input") != {"content_hash": "sha256:" + environment["layout_sha256"], "role": "layout"}:
        _fail(f"provenance.input is {provenance.get('input')!r}, not the stream's digest in the layout role")
    deck = provenance.get("deck") or {}
    if deck.get("name") != DECK or deck.get("released") is not True:
        _fail(f"provenance.deck is {deck!r}, not the released {DECK} deck")
    if deck.get("content_hash") != DECK_CONTENT_HASH:
        _fail(f"provenance.deck.content_hash differs from the pinned {DECK} deck")
    if any(key in deck for key in ("options", "options_explicit", "options_hash")):
        _fail("unexpected provenance.deck options for the sky130 request")
    sources = provenance.get("pin_order_sources")
    if (not isinstance(sources, list) or len(sources) != 1 or not isinstance(sources[0], dict)
            or {key: sources[0].get(key) for key in ("library", "path")} != {
                "library": LIBRARY,
                "path": f"$PDK_ROOT/{PDK_VARIANT}/libs.ref/{LIBRARY}/spice/{LIBRARY}.spice"}
            or type(sources[0].get("cells")) is not int or sources[0]["cells"] <= 0):
        _fail(f"provenance.pin_order_sources is {sources!r}, not the {LIBRARY} library alone")
    if sources[0].get("sha256") != PIN_ORDER_SHA256:
        _fail(f"provenance.pin_order_sources[0].sha256 differs from the pinned {LIBRARY} SPICE file")
    if report.get("reference_conversion") != {"form": "gate-level-verilog", "library": LIBRARY,
                                              "pdk": PDK_VARIANT, "pdk_root": None, "pin_order_files": None}:
        _fail(f"reference_conversion is {report.get('reference_conversion')!r}")
    for key in ("abstract_cells", "abstract_cell_lef"):
        if report.get(key) != request["layout"][key]:
            _fail(f"{key} is {report.get(key)!r}, not the committed request's")
    abstracted = report.get("abstracted_cells")
    if not abstracted:
        _fail("abstracted no standard cell")
    for cell in abstracted:
        source = cell.get("resolution_source")
        if source not in ("in_cell_labels", "lef_abstract"):
            _fail(f"{cell.get('cell')}: pins unresolved by labels or LEF")
        if cell.get("lef_path") != LEF and (source == "lef_abstract" or cell.get("lef_path") is not None):
            _fail(f"{cell.get('cell')}: unexpected lef_path")
    if not any(cell.get("lef_path") == LEF for cell in abstracted):
        _fail("no abstracted cell used the library LEF")
    if sum(cell.get("instance_count") or 0 for cell in abstracted) <= 0:
        _fail("abstracted no instance")
    check_settings(report, request)
    leaks = host_path_problems(report)
    if leaks:
        _fail(leaks[0])
    return report


def check_citation(report_path, report, manifest):
    """Fail unless the manifest cites exactly this report under item 4, bound to the stream."""
    citations = manifest.get("evidence", {}).get("4")
    bound = "sha256:" + report["environment"]["layout_sha256"]
    if citations != {"file": REPORT.as_posix(), "content_hash": bound}:
        _fail(f"the manifest cites item 4 as {citations!r}, not {REPORT} bound to {bound}")
    if Path(report_path) != REPORT:
        _fail(f"{report_path} is not the cited {REPORT}")
    if manifest["evidence"].get("2", {}).get("content_hash") != bound:
        _fail("item 2 does not cite the stream this report compared")
    beside = sorted(path.name for path in (ROOT / REPORTS).glob("*.json") if path.name != REPORT.name)
    if beside:
        _fail(f"{beside} sit beside the cited report; item 4 cites one report of the full top")
    return report


def check_record(report_path, report, record, record_dir):
    """Check the current run's report, progress log and recorded observations."""
    schema = record.get("schema")
    if schema not in ("sky130-ble-baseband.lvs.record/1", RECORD_SCHEMA):
        _fail(f"unknown run record schema {schema!r}")
    if schema == RECORD_SCHEMA or "layout_checkpoint_resumed" in record:
        if record.get("layout_checkpoint_resumed") is not report["layout_checkpoint"]["resumed"]:
            _fail("the record's layout_checkpoint_resumed differs from the report")
    if record.get("progress") != {"path": PROGRESS_LOG, "sha256": _sha256(record_dir / PROGRESS_LOG)}:
        _fail("the record's progress digest or path differs from the archived log")
    if record.get("request") != {"path": REQUEST.as_posix(), "sha256": _sha256(ROOT / REQUEST)}:
        _fail(f"the record's request is {record.get('request')!r}, not the committed request's bytes")
    own = {"path": REPORT.as_posix(), "sha256": _sha256(ROOT / report_path),
           "bytes": (ROOT / report_path).stat().st_size}
    if record.get("report") != own:
        _fail(f"the record's report is {record.get('report')!r}, not the committed report's bytes {own!r}")
    if record.get("warnings") != warning_categories(report):
        _fail(f"the record lists warnings {record.get('warnings')!r}, the report carries "
              f"{warning_categories(report)!r}")
    if record.get("warning_counts") != report["category_counts"]:
        _fail("the record's warning_counts differ from the report")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("report")
    parser.add_argument("--request", default=REQUEST.as_posix())
    parser.add_argument("--manifest", nargs="?", const=MANIFEST.as_posix())
    parser.add_argument("--record", nargs="?", const=RECORDS.as_posix())
    args = parser.parse_args()
    try:
        request = check_request(_load(args.request))
        report = check(_load(args.report), request)
        if args.manifest:
            check_citation(args.report, report, _load(args.manifest))
        if args.record:
            records = ROOT / args.record
            day = _load(records / CURRENT.name)["date"]
            if date.fromisoformat(day).isoformat() != day:
                _fail(f"invalid current record date {day!r}")
            record = _load(records / day / "record.json")
            if record["started_utc"][:10] != day:
                _fail("current record date differs from started_utc")
            check_record(args.report, report, record, records / day)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        _fail(str(exc))
    power = report["power_connectivity"]
    print(f"LVS evidence OK: {args.report} status {report['status']}, power_connectivity {power['status']} over "
          f"{power['instance_count']} instances, {report['counts']['nets']['matched']} nets matched; "
          f"warnings {warning_categories(report)}")


if __name__ == "__main__":
    main()
