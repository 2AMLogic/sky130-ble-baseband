"""Read a `klt place-and-route --format json` report against the run that made it.

    flow/pnr/report_check.py REPORT ROUTE_INPUT_SHA256 --request RUN_REQUEST --record-stream ROUTE_GDS
    flow/pnr/report_check.py REPORT ROUTE_INPUT_SHA256 --stream STREAM
    flow/pnr/report_check.py REPORT ROUTE_INPUT_SHA256 --compare COMMITTED --stream STREAM

Fails when the report did not reach the route stage, does not bind the given
route-input digest, was not made by the pinned klt and OpenROAD builds, or
lacks the power grid the power-delivery item grades. A completed route must
measure zero unwired multi-pin signal nets and have run the committed
global-route hook. --record-stream binds the request and just-produced GDS to
the report, and the hook once its banner is read in the route stage's stdout.
Verification checks the request against flow/pnr/request.json by default, and
--stream checks the GDS binding. With --compare it also fails when a field
other than `engine_logs` differs from the committed report, or the stream the
fresh run wrote is not byte-identical to STREAM.
"""

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

from pdk_check import check_identity

ROOT = Path(__file__).resolve().parents[2]
REQUEST = Path("flow/pnr/request.json")
VOLATILE = ("engine_logs",)  # per-run invocation ids, never verdict-bearing
HOOK = Path("flow/pnr/global_route_hook.tcl")
HOOK_MARK = "KLT_FLOW_GLOBAL_ROUTE_HOOK "  # the `puts` the hook makes before each global_route


def _fail(message):
    sys.exit(f"ERROR: place-and-route report: {message}")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hook_binding():
    return {"path": HOOK.as_posix(), "sha256": _sha256(ROOT / HOOK)}


def _hook_line():
    """The banner the committed hook prints, as it must appear in a route log."""
    lines = [line for line in (ROOT / HOOK).read_text().splitlines() if f'puts "{HOOK_MARK}' in line]
    if len(lines) != 1:
        _fail(f"{HOOK}: expected exactly one banner `puts \"{HOOK_MARK}…\", found {len(lines)}")
    return lines[0].split('"')[1]


def bind_hook(report):
    """The route stage's own stdout must show the committed hook ran before its global route."""
    logs = [entry for entry in report.get("engine_logs") or []
            if str(entry.get("script_name", "")).endswith("_route.tcl")]
    if len(logs) != 1:
        _fail(f"expected one route-stage engine log, found {len(logs)}")
    path = (logs[0].get("stdout_path") or {}).get("path")
    try:
        text = (ROOT / path).read_text() if path else ""
    except (OSError, TypeError, ValueError):
        text = ""
    if _hook_line() not in text.splitlines():
        _fail(f"route stage log {path!r} does not show the global-route hook banner")
    report["global_route_hook"] = _hook_binding()


def _pin(pattern, path):
    found = re.findall(pattern, (ROOT / path).read_text(), re.M)
    if len(found) != 1:
        _fail(f"{path}: expected exactly one {pattern!r} match, found {len(found)}")
    return found[0].strip()


def check(report, route_input_sha256, request=REQUEST, *, hook=True):
    if report.get("status") != "ok" or report.get("stage_reached") != "route":
        _fail(f"stage_reached is {report.get('stage_reached')!r} with status {report.get('status')!r}")
    completeness = (report.get("congestion") or {}).get("completeness") or {}
    total = completeness.get("signal_net_count")
    unrouted = completeness.get("unrouted_net_count")
    if type(total) is not int or total <= 0:
        _fail(f"expected a positive measured signal_net_count, got {total!r}")
    if type(unrouted) is not int or unrouted != 0:
        _fail(f"expected a measured unrouted_net_count of zero, got {unrouted!r}")
    if report.get("request_sha256") != _sha256(request):
        _fail(f"request_sha256 {report.get('request_sha256')!r} does not match {request}")
    if hook and report.get("global_route_hook") != _hook_binding():
        _fail(f"global_route_hook {report.get('global_route_hook')!r} is not the committed {HOOK}")
    provenance = report["provenance"]
    pdk = provenance.get("pdk")
    if not isinstance(pdk, dict):
        _fail("missing PDK identity in provenance.pdk")
    check_identity(pdk.get("name"), pdk.get("version"),
                   _pin(r"^PDK_VARIANT *:= *(\S+)", "flow/versions.mk"),
                   _pin(r"^PDK_REV *:= *(\S+)", "flow/versions.mk"))
    # KLT 0.9.2 omits compatibility on a matching installation.
    compatibility = pdk.get("compatibility", {"status": "match"})
    if not isinstance(compatibility, dict) or compatibility.get("status") != "match":
        _fail(f"PDK compatibility is {compatibility!r}")
    if provenance["input"]["content_hash"] != "sha256:" + route_input_sha256:
        _fail(f"provenance.input.content_hash {provenance['input']['content_hash']} is not the route input's")
    if provenance.get("klt_version") != _pin(r"pip install klayout-tools==(\S+)",
                                             ".github/workflows/signoff.yml"):
        _fail(f"produced by klt {provenance.get('klt_version')}, not the signoff pin")
    if report.get("engine_version") != _pin(r"^OPENROAD_VERSION *:= *(\S+)", "flow/versions.mk"):
        _fail(f"produced by openroad {report.get('engine_version')}, not the flow/versions.mk pin")
    if report.get("hdl_toplevel") != "baseband_top":
        _fail(f"hdl_toplevel is {report.get('hdl_toplevel')!r}")
    power = report.get("power") or {}
    if power.get("pdn") is not True or not isinstance(power.get("tapcell_master"), str) or not power["tapcell_master"]:
        _fail(f"no power grid to grade: pdn={power.get('pdn')} tapcell_master={power.get('tapcell_master')!r}")
    for metric in ("die_area_um2", "core_area_um2", "utilization_pct"):
        value = report.get(metric)
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            _fail(f"missing or invalid {metric}: {value!r}")
    for artifact in ("gds_path", "def_path", "verilog_path"):
        location = report.get(artifact)
        if not isinstance(location, dict) or location.get("scope") != "repo" or not location.get("path"):
            _fail(f"missing or non-portable {artifact}: {location!r}")
    return report


def summary(report, stream=None):
    corners = ", ".join(f"{c['name']} {c['setup_slack_ns']}/{c['hold_slack_ns']}" for c in report.get("corners") or [])
    placed = (report.get("power") or {}).get("placed") or {}
    lines = [
        f"stage {report['stage_reached']}, engine {report['engine_version']}, klt {report['provenance'].get('klt_version')}, "
        f"global-route hook {report['global_route_hook']['sha256'][:16]}",
        f"route input {report['provenance']['input']['content_hash']}, deck {report['provenance']['deck']['content_hash']}",
        f"die {report['die_area_um2']} um2, core {report['core_area_um2']} um2, utilization {report['utilization_pct']} %",
        f"wirelength {report.get('wirelength_um')} um, timing_status {report.get('timing_status')}, "
        f"worst slack {report.get('worst_slack_ns')} ns, hold {report.get('nominal_hold_slack_ns')} ns",
        f"corners (setup/hold ns): {corners}",
        f"route DRC {report.get('route_drc_violation_count')}, antenna {report.get('antenna_violation_count')}, "
        f"setup/hold violators {report.get('setup_violation_count')}/{report.get('hold_violation_count')}",
        f"power: pdn {report['power']['pdn']}, tapcell {report['power']['tapcell_master']}, "
        f"placed {placed.get('components')} components, {placed.get('tapcells')} tapcells, {placed.get('fillers')} fillers",
        f"stream {report['gds_path']}, sha256 {_sha256(stream or report['gds_path']['path'])}",
        f"def {report['def_path']}, netlist {report['verilog_path']}",
    ]
    return "\n".join(lines)


def compare(fresh, committed, stream):
    stable = [{k: v for k, v in r.items() if k not in VOLATILE} for r in (fresh, committed)]
    differing = sorted(k for k in stable[0].keys() | stable[1].keys() if stable[0].get(k) != stable[1].get(k))
    if differing:
        _fail(f"differs from the committed report in {differing}")
    fresh_sha = _sha256(fresh["gds_path"]["path"])
    if fresh_sha != _sha256(stream):
        _fail(f"stream sha256 {fresh_sha} is not the committed stream's {_sha256(stream)}")
    return f"reproduces the committed report and the stream sha256 {fresh_sha}"


def route_stream(report, stream):
    """The portable response must name the actual output of this run."""
    location = report.get("gds_path") or {}
    if location != {"scope": "repo", "path": Path(stream).as_posix()}:
        _fail(f"gds_path {location!r} does not name {stream}")
    if not Path(stream).is_file() or not Path(stream).stat().st_size:
        _fail(f"missing or empty route stream {stream}")
    return _sha256(stream)


def check_stream(report, stream):
    digest = _sha256(stream)
    if report.get("gds_sha256") != digest:
        _fail(f"{stream} sha256 {digest} does not match report gds_sha256 {report.get('gds_sha256')!r}")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("route_input_sha256")
    parser.add_argument("--request", type=Path, default=REQUEST)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--stream", type=Path)
    parser.add_argument("--record-stream", type=Path)
    args = parser.parse_args(argv)
    if args.compare and not args.stream:
        parser.error("--compare requires --stream")
    if args.record_stream and (args.compare or args.stream):
        parser.error("--record-stream is exclusive with --compare and --stream")

    report = json.loads(args.report.read_text())
    if args.record_stream:
        report.setdefault("request_sha256", _sha256(args.request))
        # An incomplete route is named before its log is read for the hook.
        check(report, args.route_input_sha256, args.request, hook=False)
        bind_hook(report)
    check(report, args.route_input_sha256, args.request)
    if args.record_stream:
        # The pinned KLT response contains a portable output path but no output
        # digest. Bind the bytes immediately after a successful route.
        report["gds_sha256"] = route_stream(report, args.record_stream)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    if args.compare:
        committed = check(json.loads(args.compare.read_text()), args.route_input_sha256, args.request)
        check_stream(report, report["gds_path"]["path"])
        check_stream(committed, args.stream)
        print(compare(report, committed, args.stream))
    elif args.stream:
        check_stream(report, args.stream)
    print(summary(report, args.stream))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _fail(str(exc))
