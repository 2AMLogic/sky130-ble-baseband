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
record names the request and the report's own bytes. Read-only and stdlib-only:
the signoff CI job runs it without a PDK or klt.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "flow" / "pnr"), str(ROOT / "verification" / "fv")]
from envelope_check import host_path_problems  # noqa: E402
from pdk_check import check_identity  # noqa: E402

#: The item-4 policy, as the committed request states it.
REQUEST = Path("flow/lvs/request.json")
REPORTS = Path("manifests/reports/lvs")
REPORT = REPORTS / "baseband_top.json"
RECORDS = Path("flow/lvs/records")
MANIFEST = Path("manifests/sky130-ble-baseband.json")
STREAM = Path("layout/baseband_top.oas")
ITEM2 = Path("manifests/item2-attestation.json")
PNR_REPORT = Path("manifests/reports/pnr.json")
#: The reference: the as-built netlist of the route, in the scratch the
#: requests address and under the name the route-outputs receipt gives it.
REFERENCE = Path("flow/build/pnr/out/baseband_top.v")
RECEIPT = Path("flow/pnr/records/2026-12-20/attempt9-route-outputs-artifact.json")
TOP = "baseband_top"
LIBRARY = "sky130_fd_sc_hd"
DECK = "sky130"
ABSTRACT_CELLS = ["sky130_fd_sc_hd__*"]
#: The library's supply pins and the net each must reach in the routed
#: layout (power_connectivity.expected_nets, upper-cased as klt echoes it).
EXPECTED_NETS = {"VPWR": "VDD,VPWR", "VGND": "VSS,VGND", "VPB": "VPB", "VNB": "VNB"}
#: The warning-only `mismatches[]` categories of the committed run, the
#: disclosures klt makes for a clean gate-level compare of this layout.
WARNINGS = ["topology.power_only_pruned", "topology.reference_port_alias_joined",
             "topology.top_level_pins_anchored"]


def _fail(message):
    sys.exit(f"ERROR: LVS report: {message}")


def _pin(pattern, path):
    found = re.findall(pattern, (ROOT / path).read_text(), re.M)
    if len(found) != 1:
        _fail(f"{path}: expected exactly one {pattern!r} match, found {len(found)}")
    return found[0].strip()


def klt_pin():
    """The klt build the signoff workflow installs."""
    return _pin(r"pip install klayout-tools==(\S+)", ".github/workflows/signoff.yml")


KLAYOUT_PIN = _pin(r'^KLAYOUT_PIN="([^"]+)"$', "flow/pnr/run.sh")
PDK_VARIANT = _pin(r"^PDK_VARIANT *:= *(\S+)", "flow/versions.mk")
PDK_REVISION = _pin(r"^PDK_REV *:= *(\S+)", "flow/versions.mk")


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
                   "abstract_cells": list(ABSTRACT_CELLS)},
        "reference": {"netlist": (Path("..") / REFERENCE.relative_to("flow")).as_posix(), "top": TOP,
                      "form": "gate-level-verilog", "library": LIBRARY, "pdk": PDK_VARIANT},
        "options": {"power_connectivity": {"expected_nets": dict(EXPECTED_NETS)}},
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


def check(report, request):
    """Fail unless the report is this request's `match` run on the pinned tools and PDK; return it."""
    check_request(request)
    if report.get("schema_version") != 3 or report.get("engine") != "klayout":
        _fail(f"not a klt lvs schema-3 response of the klayout engine: schema_version "
              f"{report.get('schema_version')!r}, engine {report.get('engine')!r}")
    if report.get("status") != "match":
        _fail(f"status is {report.get('status')!r}, not 'match'")
    if report.get("top") != TOP or report.get("reference_top") != TOP:
        _fail(f"compared tops are {report.get('top')!r} and {report.get('reference_top')!r}, not {TOP}")
    entries = report.get("mismatches")
    if not isinstance(entries, list) or report.get("mismatch_count") != len(entries):
        _fail("mismatches is not a list of mismatch_count entries")
    errors = [entry for entry in entries if entry.get("severity") != "warning"]
    if errors or report.get("error_count") != 0:
        _fail(f"{len(errors) or report.get('error_count')} error-severity mismatch(es)")
    categories = warning_categories(report)
    if categories != WARNINGS:
        _fail(f"warning categories are {categories}, not the listed {WARNINGS}")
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
    if power.get("expected_nets") != dict(sorted(EXPECTED_NETS.items())):
        _fail(f"power_connectivity.expected_nets is {power.get('expected_nets')!r}, not {EXPECTED_NETS!r}")
    if (power.get("power_pins_derivation") or {}).get("corroborated") is not True:
        _fail("power_connectivity's power-pin universe is not corroborated")
    if type(power.get("instance_count")) is not int or power["instance_count"] <= 0:
        _fail(f"power_connectivity checked {power.get('instance_count')!r} instances")
    provenance = report.get("provenance") or {}
    environment = report.get("environment") or {}
    if provenance.get("klt_version") != klt_pin():
        _fail(f"produced by klt {provenance.get('klt_version')!r}, not the signoff pin {klt_pin()}")
    if provenance.get("klayout_version") != KLAYOUT_PIN or environment.get("engine_version") != KLAYOUT_PIN:
        _fail(f"produced by KLayout {provenance.get('klayout_version')!r} / "
              f"{environment.get('engine_version')!r}, not the pin {KLAYOUT_PIN}")
    if provenance.get("klayout_version_mismatch") is not False:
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
    if environment.get("extracted_netlist") is not None or environment.get("netgen_binary") is not None:
        _fail(f"names a host path: {environment!r}")
    if provenance.get("input") != {"content_hash": "sha256:" + environment["layout_sha256"], "role": "layout"}:
        _fail(f"provenance.input is {provenance.get('input')!r}, not the stream's digest in the layout role")
    deck = provenance.get("deck") or {}
    if deck.get("name") != DECK or deck.get("released") is not True:
        _fail(f"provenance.deck is {deck!r}, not the released {DECK} deck")
    sources = provenance.get("pin_order_sources")
    if (not isinstance(sources, list) or len(sources) != 1
            or {key: sources[0].get(key) for key in ("library", "path")} != {
                "library": LIBRARY,
                "path": f"$PDK_ROOT/{PDK_VARIANT}/libs.ref/{LIBRARY}/spice/{LIBRARY}.spice"}
            or type(sources[0].get("cells")) is not int or sources[0]["cells"] <= 0):
        _fail(f"provenance.pin_order_sources is {sources!r}, not the {LIBRARY} library alone")
    if report.get("reference_conversion") != {"form": "gate-level-verilog", "library": LIBRARY,
                                              "pdk": PDK_VARIANT, "pdk_root": None, "pin_order_files": None}:
        _fail(f"reference_conversion is {report.get('reference_conversion')!r}")
    if report.get("abstract_cells") != ABSTRACT_CELLS or "def_net_names" in report or "def_pins" in report:
        _fail(f"abstract_cells is {report.get('abstract_cells')!r}; the request recovers no DEF names")
    abstracted = report.get("abstracted_cells")
    if not abstracted:
        _fail("abstracted no standard cell")
    unlabelled = sorted(cell.get("cell") for cell in abstracted
                        if cell.get("resolution_source") != "in_cell_labels")
    if unlabelled:
        _fail(f"cells whose pins did not resolve from their own labels: {unlabelled[:3]!r}")
    if sum(cell.get("instance_count") or 0 for cell in abstracted) <= 0:
        _fail("abstracted no instance")
    options = report.get("options") or {}
    if options.get("power_connectivity") != {"expected_nets": dict(EXPECTED_NETS)}:
        _fail(f"options.power_connectivity is {options.get('power_connectivity')!r}, not the declared {EXPECTED_NETS!r}")
    if options.get("anchor_top_level_pins") is False:
        _fail("options.anchor_top_level_pins is false: boundary pins were not anchored")
    for key in ("flatten_layout", "flatten_reference", "combine_devices"):
        if options.get(key):
            _fail(f"options.{key} is {options[key]!r}; the compare is of the netlists as written")
    if options.get("supply_nets") == []:
        _fail("options.supply_nets is []: the supply-fragmentation finding was disabled")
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


def check_record(report_path, report, record):
    """Fail unless the record names the request and the report's own bytes and lists its warnings."""
    if record.get("request") != {"path": REQUEST.as_posix(), "sha256": _sha256(ROOT / REQUEST)}:
        _fail(f"the record's request is {record.get('request')!r}, not the committed request's bytes")
    own = {"path": REPORT.as_posix(), "sha256": _sha256(ROOT / report_path),
           "bytes": (ROOT / report_path).stat().st_size}
    if record.get("report") != own:
        _fail(f"the record's report is {record.get('report')!r}, not the committed report's bytes {own!r}")
    if record.get("warnings") != warning_categories(report):
        _fail(f"the record lists warnings {record.get('warnings')!r}, the report carries "
              f"{warning_categories(report)!r}")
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
            records = sorted((ROOT / args.record).glob("*/record.json"))
            if len(records) != 1:
                _fail(f"{args.record} holds {len(records)} record.json files, expected the one run of record")
            check_record(args.report, report, _load(records[0]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        _fail(str(exc))
    power = report["power_connectivity"]
    print(f"LVS evidence OK: {args.report} status {report['status']}, power_connectivity {power['status']} over "
          f"{power['instance_count']} instances, {report['counts']['nets']['matched']} nets matched; "
          f"warnings {warning_categories(report)}")


if __name__ == "__main__":
    main()
