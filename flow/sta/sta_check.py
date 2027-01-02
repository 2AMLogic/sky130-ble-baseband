"""Read a `klt sta --format json` report against the request, the artifact receipt and the run that made it.

    flow/sta/sta_check.py REPORT --request REQUEST
    flow/sta/sta_check.py REPORT --request REQUEST --manifest MANIFEST
    flow/sta/sta_check.py REPORT --request REQUEST --record RECORD
    flow/sta/sta_check.py --committed MANIFEST

Fails when the request does not carry the section-2 policy
(`spec/timing-and-area.md`: the six Used corners, 31.25 ns, 0.25 ns setup
uncertainty), when the report was not made by the pinned klt and OpenROAD
builds on the pinned PDK, does not time the artifact its request names -- the
routed DEF or the as-built netlist, each bound by the SHA-256 the P&R
route-outputs receipt gives it -- at exactly those corners under exactly those
constraints, names a Liberty file `flow/sta/liberties.json` does not, or
embeds an absolute host path. `--manifest` also fails unless the block manifest
cites the report under item 5 with the artifact's digest and nothing else
under `manifests/reports/sta/`; a netlist estimate that closes timing is
refused there, because the routed-DEF report is the signoff artifact.
`--record` fails unless the committed run record names the request and report's own bytes.
`--committed` is what `flow/sta/run.sh check` runs, as one process from the
repository root: the report MANIFEST cites under item 5 against its own
request, that citation and its run record, then every other committed report
against its request alone, in `REQUESTS` order. A missing, unsupported or
failing citation fails; a report that is not cited may be absent.
Read-only and stdlib-only: the signoff CI job runs it without a PDK, klt or
OpenROAD.
"""

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "flow" / "pnr"), str(ROOT / "verification" / "fv"), str(ROOT / "verification")]
from envelope_check import host_path_problems  # noqa: E402
from pdk_check import check_identity  # noqa: E402
from tool_pins import read_klt_pin  # noqa: E402

#: The Used corners of `spec/timing-and-area.md` section 1, in its table's
#: order; `flow/pnr/request.json` sweeps the same list.
USED_CORNERS = ("ss_n40C_1v60", "ss_100C_1v60", "tt_025C_1v80", "tt_100C_1v80",
                "ff_n40C_1v95", "ff_100C_1v95")
PERIOD_NS = 31.25
UNCERTAINTY = {"setup_ns": 0.25}
#: The sky130_fd_sc_hd Liberty files declare these as their own
#: `default_wire_load` and `default_wire_load_mode`; the estimate names them
#: so its report says which wire model ran.
WIRE_LOAD = {"wire_load_model": "Small", "wire_load_mode": "top"}
LIBRARY = "sky130_fd_sc_hd"
TOP = "baseband_top"
#: Request geometry field -> the artifact's name in the route-outputs receipt,
#: its `provenance.input.role`, and the `geometry_source` klt reports for it.
SOURCES = {"def": ("flow/build/pnr/out/baseband_top.def", "layout", "routed"),
           "verilog": ("flow/build/pnr/out/baseband_top.v", "netlist", "netlist_estimate")}
REQUESTS = {"routed": Path("flow/sta/request.json"), "estimate": Path("flow/sta/estimate.json")}
RECEIPT = Path("flow/pnr/records/2026-12-20/attempt9-route-outputs-artifact.json")
LIBERTIES = Path("flow/sta/liberties.json")
REPORTS = Path("manifests/reports/sta")
RECORDS = Path("flow/sta/records")
#: OpenSTA reports 1e30 for a design it never timed; klt keeps the number.
SENTINEL = 1e30


def _fail(message):
    sys.exit(f"ERROR: STA report: {message}")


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


OPENROAD_PIN = _pin(r"^OPENROAD_VERSION *:= *(\S+)", "flow/versions.mk")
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


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def source_of(request):
    """The one geometry field a request names."""
    fields = [field for field in SOURCES if field in request]
    if len(fields) != 1:
        _fail(f"a request names exactly one of {sorted(SOURCES)}; found {fields}")
    return fields[0]


def check_request(request):
    """Fail unless the request is the section-2 policy on one receipt-bound artifact."""
    field = source_of(request)
    name, _, geometry = SOURCES[field]
    expected = "../" + name.removeprefix("flow/")
    if request[field] != expected:
        _fail(f"{field} is {request[field]!r}, not {expected} (the artifact {RECEIPT} names)")
    if request.get("hdl_toplevel") != TOP:
        _fail(f"hdl_toplevel is {request.get('hdl_toplevel')!r}, not {TOP}")
    pdk = request.get("pdk") or {}
    if pdk.get("cell_library") != LIBRARY:
        _fail(f"pdk.cell_library is {pdk.get('cell_library')!r}, not {LIBRARY}")
    if "corner" in pdk:
        _fail("pdk.corner narrows the run to one corner; a claim covers the six Used corners")
    corners = pdk.get("corners")
    if corners != list(USED_CORNERS):
        detail = "" if sorted(corners or []) != sorted(USED_CORNERS) else ", not in the spec's order"
        _fail(f"pdk.corners must be exactly the six Used corners, got {corners!r}{detail}")
    constraints = request.get("constraints") or {}
    if constraints.get("clock_port") != "clk":
        _fail(f"constraints.clock_port is {constraints.get('clock_port')!r}, not 'clk'")
    if constraints.get("clock_period_ns") != PERIOD_NS:
        _fail(f"constraints.clock_period_ns is {constraints.get('clock_period_ns')!r}, not {PERIOD_NS}")
    if constraints.get("clock_uncertainty_ns") != UNCERTAINTY:
        _fail(f"constraints.clock_uncertainty_ns is {constraints.get('clock_uncertainty_ns')!r}, "
              f"not {UNCERTAINTY}")
    if constraints.get("propagated_clock", False) is not (field == "def"):
        where = "only the routed-DEF request" if field == "def" else "no request on a netlist"
        _fail(f"constraints.propagated_clock belongs to {where}; the report's clock_mode depends on it")
    allowed = {"clock_port", "clock_period_ns", "clock_uncertainty_ns", "propagated_clock"}
    if field == "verilog":
        allowed.update(WIRE_LOAD)
    extra = sorted(constraints.keys() - allowed)
    if extra:
        _fail(f"constraints.{extra[0]} is not part of the section-2 constraints")
    if field == "verilog":
        for key, value in WIRE_LOAD.items():
            if constraints.get(key) != value:
                _fail(f"constraints.{key} is {constraints.get(key)!r}, not the Liberty's {value!r}")
    if request.get("geometry_source", geometry) != geometry:
        _fail(f"geometry_source is {request.get('geometry_source')!r}, not {geometry!r}")
    return field


def receipt_digest(name):
    """The SHA-256 the committed route-outputs receipt gives an artifact name."""
    entries = [entry for entry in _load(ROOT / RECEIPT)["entries"] if entry.get("name") == name]
    if len(entries) != 1:
        _fail(f"{RECEIPT} names {name} {len(entries)} times, expected once")
    return entries[0]["sha256"]


def committed_liberties():
    """{corner: sha256} of the six Used Liberty files, as committed."""
    return _load(ROOT / LIBERTIES)["liberties"]


def check(report, request, liberties):
    """Fail unless the report is this request's run on the pinned tools and PDK; return it."""
    field = check_request(request)
    name, role, geometry = SOURCES[field]
    if report.get("schema_version") != 2 or report.get("engine") != "openroad" or report.get("status") != "ok":
        _fail(f"not a completed klt sta schema-2 response: schema_version "
              f"{report.get('schema_version')!r}, engine {report.get('engine')!r}, status {report.get('status')!r}")
    if report.get("hdl_toplevel") != TOP:
        _fail(f"hdl_toplevel is {report.get('hdl_toplevel')!r}, not {TOP}")
    provenance = report.get("provenance") or {}
    pin = klt_pin()
    if provenance.get("klt_version") != pin:
        _fail(f"produced by klt {provenance.get('klt_version')!r}, not the signoff pin {pin}")
    if report.get("engine_version") != OPENROAD_PIN:
        _fail(f"produced by openroad {report.get('engine_version')!r}, not the flow/versions.mk pin")
    pdk = provenance.get("pdk")
    if not isinstance(pdk, dict):
        _fail("missing PDK identity in provenance.pdk")
    check_identity(pdk.get("name"), pdk.get("version"), PDK_VARIANT, PDK_REVISION)
    compatibility = pdk.get("compatibility", {"status": "match"})
    if not isinstance(compatibility, dict) or compatibility.get("status") != "match":
        _fail(f"PDK compatibility is {compatibility!r}")
    if report.get("geometry_source") != geometry:
        _fail(f"geometry_source is {report.get('geometry_source')!r}, not {geometry!r}")
    for other in SOURCES:
        path = report.get(other + "_path")
        if other == field:
            if path != {"path": name, "scope": "repo"}:
                _fail(f"{other}_path is {path!r}, not the receipt's {name}")
        elif path is not None:
            _fail(f"{other}_path is {path!r}; a run on the {field} leaves it null")
    if provenance.get("deck") is not None:
        _fail(f"a multi-corner report carries its decks per corner, not {provenance.get('deck')!r}")
    bound = provenance.get("input") or {}
    if bound.get("role") != role:
        _fail(f"provenance.input.role is {bound.get('role')!r}, not {role!r}")
    if bound.get("content_hash") != "sha256:" + receipt_digest(name):
        _fail(f"provenance.input.content_hash {bound.get('content_hash')!r} is not the digest the "
              f"route-outputs receipt {RECEIPT} gives {name}")
    constraints = request["constraints"]
    targets = report.get("clock_targets") or {}
    if targets.get("clocks") != [{"port": constraints["clock_port"], "period_ns": PERIOD_NS}] \
            or targets.get("clock_groups") != []:
        _fail(f"clock_targets is {targets!r}, not one {PERIOD_NS} ns clock on {constraints['clock_port']}")
    mode = "propagated" if constraints.get("propagated_clock") else "ideal"
    if report.get("clock_mode") != mode:
        _fail(f"clock_mode is {report.get('clock_mode')!r}, not {mode!r}")
    applied = {"applied": True, "setup_ns": UNCERTAINTY["setup_ns"], "hold_ns": None, "clocks": ["clk"]}
    if report.get("clock_uncertainty") != applied:
        _fail(f"clock_uncertainty is {report.get('clock_uncertainty')!r}, not {applied!r}")
    if report.get("false_path_from") != constraints.get("false_path_from"):
        _fail(f"false_path_from {report.get('false_path_from')!r} differs from the request")
    if (report.get("spef_path") is not None) != ("spef" in request):
        _fail(f"spef_path is {report.get('spef_path')!r} for a request that "
              f"{'names' if 'spef' in request else 'names no'} SPEF")
    if field == "verilog":
        for key, value in WIRE_LOAD.items():
            if report.get(key) != value:
                _fail(f"{key} is {report.get(key)!r}, not the requested {value!r}")
    corners = report.get("corners")
    names = [corner.get("corner") for corner in corners] if isinstance(corners, list) else None
    if names != list(USED_CORNERS):
        detail = "" if names is None or sorted(names) != sorted(USED_CORNERS) else ", not in the request's order"
        _fail(f"the report declares {names!r}, not the six Used corners{detail}")
    for corner in corners:
        _check_corner(corner, liberties)
    for message in host_path_problems(report):
        _fail(message)
    return report


def _check_corner(corner, liberties):
    name = corner["corner"]
    deck = corner.get("deck") or {}
    if deck.get("name") != f"{LIBRARY}__{name}":
        _fail(f"{name}: deck is {deck.get('name')!r}, not {LIBRARY}__{name}")
    if liberties.get(name) != deck.get("content_hash"):
        _fail(f"{name}: deck {deck.get('content_hash')!r} is not the Liberty {LIBERTIES} records "
              f"({liberties.get(name)!r})")
    status = corner.get("timing_status")
    if status not in ("constrained", "unconstrained", None):
        _fail(f"{name}: timing_status is {status!r}")
    for key in ("worst_slack_ns", "worst_hold_slack_ns", "total_negative_slack_ns", "total_negative_hold_slack_ns"):
        value = corner.get(key)
        if value is None:
            continue
        if not _number(value):
            _fail(f"{name}: {key} is {value!r}, not a number")
        if status == "constrained" and abs(value) >= SENTINEL:
            _fail(f"{name}: {key} is OpenSTA's unconstrained sentinel {value!r} under timing_status 'constrained'")
    completeness = corner.get("constraint_completeness")
    if not isinstance(completeness, dict) or completeness.get("status") not in ("complete", "incomplete", "unknown"):
        _fail(f"{name}: constraint_completeness is {completeness!r}")
    for key in ("setup_violation_count", "hold_violation_count"):
        if type(corner.get(key)) is not int or corner[key] < 0:
            _fail(f"{name}: {key} is {corner.get(key)!r}, not a count")


def closes_timing(report, *, allow_missing_hold=False):
    """Every corner needs measured, nonnegative setup and hold.

    The citation guard also checks the generic grader's missing-hold exception.
    """
    corners = report.get("corners") or []
    for corner in corners:
        if corner.get("timing_status") != "constrained":
            return False
        for key in ("worst_slack_ns", "worst_hold_slack_ns"):
            value = corner.get(key)
            if allow_missing_hold and key == "worst_hold_slack_ns" and value is None:
                continue
            if not _number(value) or abs(value) >= SENTINEL or value < 0:
                return False
    return bool(corners)


def check_citable_timing(report, report_path):
    """Prevent the generic grader from crediting incomplete timing on this sequential top."""
    if closes_timing(report, allow_missing_hold=True):
        if not closes_timing(report):
            _fail(f"{report_path} lacks measured hold slack at one or more corners")
        if report.get("geometry_source") != "routed":
            _fail(f"{report_path} is a {report.get('geometry_source')} report that closes timing; "
                  f"item 5 may cite only the routed-DEF report for that")


def sta_citation(manifest_path):
    """Return the sole supported STA citation in item 5."""
    citations = (_load(manifest_path).get("evidence") or {}).get("5")
    if not isinstance(citations, list):
        _fail(f"item 5 of {manifest_path} cites no evidence list")
    sta = [citation for citation in citations if isinstance(citation, dict)
           and str(citation.get("file", "")).startswith(REPORTS.as_posix() + "/")]
    if len(sta) != 1:
        _fail(f"item 5 of {manifest_path} must cite exactly one report under {REPORTS}/, found {len(sta)}")
    if sta[0]["file"] not in {f"{REPORTS}/{stem}.json" for stem in REQUESTS}:
        _fail(f"item 5 cites an unsupported STA report: {sta[0]['file']!r}")
    return sta[0]


def check_citation(report, report_path, manifest_path):
    """Fail unless the block manifest cites this report alone under item 5, bound to its artifact."""
    citation = sta_citation(manifest_path)
    if citation.get("file") != report_path:
        _fail(f"item 5 cites {citation.get('file')!r}, not {report_path}")
    bound = (report.get("provenance") or {}).get("input", {}).get("content_hash")
    if citation.get("content_hash") != bound:
        _fail(f"item 5 pins content_hash {citation.get('content_hash')!r}, not the artifact digest {bound}")
    check_citable_timing(report, report_path)


def check_record(record_path, report_path, request_path, named_path=None):
    """Fail unless the run record names the request and report with their own bytes."""
    record = _load(record_path)
    request = record.get("request") or {}
    if request.get("path") != Path(request_path).as_posix():
        _fail(f"{record_path} names request {request.get('path')!r}, not {request_path}")
    if request.get("sha256") != _sha256(request_path):
        _fail(f"{record_path} names request sha256 {request.get('sha256')!r}, not the file's {_sha256(request_path)}")
    named = record.get("report") or {}
    named_path = named_path or Path(report_path).as_posix()
    if named.get("path") != named_path:
        _fail(f"{record_path} names the report {named.get('path')!r}, not {named_path}")
    if named.get("sha256") != _sha256(report_path):
        _fail(f"{record_path} names report sha256 {named.get('sha256')!r}, not the file's {_sha256(report_path)}")
    if named.get("bytes") != Path(report_path).stat().st_size:
        _fail(f"{record_path} names {named.get('bytes')!r} report bytes, not the file's "
              f"{Path(report_path).stat().st_size}")


def summary(report, report_path):
    corners = ", ".join(f"{c['corner']} {c.get('worst_slack_ns')}/{c.get('worst_hold_slack_ns')}"
                        for c in report.get("corners") or [])
    verdict = "closes timing" if closes_timing(report) else "does not close timing"
    return (f"{report_path}: {report.get('geometry_source')}, {report.get('clock_mode')} clock, "
            f"{len(report.get('corners') or [])} corners (setup/hold ns): {corners}; "
            f"{verdict} at {PERIOD_NS} ns")


def check_report(report_path, request_path, manifest_path=None, record_path=None):
    """Check one report file against its request, and its citation and run record when named; return its summary."""
    request = _load(request_path)
    report = check(_load(report_path), request, committed_liberties())
    if manifest_path:
        check_citation(report, Path(report_path).as_posix(), manifest_path)
    if record_path:
        check_record(record_path, report_path, request_path)
    return summary(report, report_path)


def check_committed(manifest_path):
    """Yield the summary of each committed report as it passes: the one MANIFEST cites first, held
    to its citation and run record, then any other report under REPORTS, in REQUESTS order."""
    cited = sta_citation(manifest_path)["file"]
    if not Path(cited).is_file():
        sys.exit(f"ERROR: missing cited STA report: {cited}")
    stem = Path(cited).stem
    yield check_report(cited, REQUESTS[stem].as_posix(), manifest_path, (RECORDS / stem / "record.json").as_posix())
    for stem, request in REQUESTS.items():
        report = (REPORTS / f"{stem}.json").as_posix()
        if report != cited and Path(report).is_file():
            yield check_report(report, request.as_posix())


def main(argv):
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        usage="%(prog)s REPORT --request REQUEST [--manifest MANIFEST] [--record RECORD]\n"
              "       %(prog)s --committed MANIFEST")
    parser.add_argument("report", nargs="?")
    parser.add_argument("--request")
    parser.add_argument("--manifest")
    parser.add_argument("--record")
    parser.add_argument("--committed", metavar="MANIFEST")
    args = parser.parse_args(argv)
    single = (args.report, args.request, args.manifest, args.record)
    if args.committed is not None:
        if any(value is not None for value in single):
            parser.error("--committed takes the manifest and nothing else")
    elif args.report is None or args.request is None:
        parser.error("REPORT and --request are required")
    try:
        if args.committed is not None:
            # Written as each report passes: a later report's failure then follows these
            # summaries in a merged log, whatever the interpreter buffers.
            for line in check_committed(args.committed):
                print(line, flush=True)
        else:
            print(check_report(*single))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _fail(str(exc))


if __name__ == "__main__":
    main(sys.argv[1:])
