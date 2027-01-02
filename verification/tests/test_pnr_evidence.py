"""Controls for the place-and-route evidence checkers under flow/pnr/.

`check_route_input.py` is driven on a tiny netlist pair built the way Yosys
leaves one: constants in `assign`s and on a cell input, a `signed` wire, and
after `hilomap` a tie cell per constant bit with new internal wires and
renamed connections. The positive control passes; each negative control
changes one thing a broken preparation could do and must be named by the
failure.

`report_check.py` is driven on a minimal `klt place-and-route` response: the
route-input digest, the two tool pins, the power grid and the bound
global-route hook are each wrong in turn, the hook is bound only when the
route stage's own log names the executed snapshot, and the compare step must ignore
`engine_logs` but nothing else. The one committed historical report (#372),
made by the klt build before the signoff pin moved, verifies offline at that
recorded build only at its own path: every other binding still applies to it,
the same bytes anywhere else, a `--record-stream` route and an attest are all
held to the signoff pin, and a reproduction at another build is named. The
committed stream is the OASIS that
`to_oasis.py` converts from the run's GDS: its record must bind the run's GDS
digest and the pinned KLayout, and the bytes on disk. The conversion itself
stands in for the converter through `KLAYOUT_PYTHON`, and runs for real in the
pinned KLayout where `uvx` can provide it. `to_oasis.py` is driven on a small
GDS holding each kind of shape, an exact repeat and a rotated, sized text:
what OASIS keeps must be named, and a shape it lost must fail the comparison.

The OpenROAD shim is driven on fake engines: one shaped like the container
wrappers dispatch workers install (standard input only, no extra descriptor,
no `KLT_*` variable), one whose stage fails, and one interrupted mid-stage.
"""

import copy
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

FLOW_PNR = Path(__file__).resolve().parents[2] / "flow" / "pnr"
REPO_ROOT = FLOW_PNR.parents[1]
sys.path.insert(0, str(FLOW_PNR))
import check_route_input  # noqa: E402
import evidence_io  # noqa: E402
import report_check  # noqa: E402
import attest  # noqa: E402

ITEM1 = """module top(a, y, k);
  input a;
  wire a;
  output y;
  wire y;
  output [1:0] k;
  wire [1:0] k;
  wire signed [1:0] w;
  sky130_fd_sc_hd__inv_1 _1_ (
    .A(a),
    .Y(w[0])
  );
  sky130_fd_sc_hd__buf_2 _2_ (
    .A(1'h1),
    .X(y)
  );
  assign k = { w[1], 1'h0 };
  assign w[1] = 1'h1;
endmodule
"""

ROUTE_INPUT = """module top(a, y, k);
  input a;
  wire a;
  output y;
  wire y;
  output [1:0] k;
  wire [1:0] k;
  wire [1:0] w;
  wire t0;
  wire t1;
  wire t2;
  wire _w0_;
  sky130_fd_sc_hd__conb_1 _c0_ (
    .HI(t0)
  );
  sky130_fd_sc_hd__conb_1 _c1_ (
    .LO(t1)
  );
  sky130_fd_sc_hd__conb_1 _c2_ (
    .HI(t2)
  );
  sky130_fd_sc_hd__inv_1 _1_ (
    .A(a),
    .Y(_w0_)
  );
  assign w[0] = _w0_;
  sky130_fd_sc_hd__buf_2 _2_ (
    .A(t0),
    .X(y)
  );
  assign k = { w[1], t1 };
  assign w[1] = t2;
endmodule
"""

STAT = """=== design hierarchy ===
{cells:8d} {area:6.2f} baseband_top

   Chip area for top module '\\baseband_top': {area:.6f}
"""


def _write(tmp_path, route_input=ROUTE_INPUT, item1=ITEM1):
    paths = [tmp_path / name for name in ("item1.v", "route.v", "stat1.txt", "stat2.txt", "cell_ports.json")]
    paths[0].write_text(item1)
    paths[1].write_text(route_input)
    paths[2].write_text(STAT.format(cells=3, area=20.0))
    paths[3].write_text(STAT.format(cells=6, area=31.26))
    directions = {
        "sky130_fd_sc_hd__inv_1": {"A": "input", "Y": "output"},
        "sky130_fd_sc_hd__buf_2": {"A": "input", "X": "output"},
    }
    paths[4].write_text(json.dumps({"modules": {
        name: {"ports": {pin: {"direction": direction} for pin, direction in pins.items()}}
        for name, pins in directions.items()
    }}))
    return paths


def test_route_input_is_item1_plus_tie_cells(tmp_path):
    summary = check_route_input.main(*_write(tmp_path))
    assert summary["tie_cells"] == 3
    assert summary["constant_bits_in_item1"] == summary["constant_bits_on_ties"] == 3
    assert summary["signed_declarations_stripped"] == 1
    assert summary["item1_cells"] == 3 and summary["route_input_cells"] == 6
    assert summary["item1_area_um2"] == 20.0 and summary["route_input_area_um2"] == 31.26
    assert len(summary["item1_sha256"]) == len(summary["route_input_sha256"]) == 64


@pytest.mark.parametrize("needle, replacement, reason", [
    ("    .A(t0),\n    .X(y)", "    .A(a),\n    .X(y)", "connectivity differs"),
    ("    .A(t0),\n    .X(y)", "    .A(1'h1),\n    .X(y)",
     "still connected without a tie cell"),
    ("  assign w[1] = t2;", "  assign w[1] = t1;", "connectivity differs"),
    ("  assign w[1] = t2;", "  assign t2 = w[1];", "connectivity differs"),
    ("module top(a, y, k);", "module top(y, a, k);", "port list differs"),
    ("    .HI(t0)", "    .HI(1'h1)", "tie cell pin HI"),
    ("    .HI(t0)", "    .LO(t0)", "connectivity differs"),
    ("  assign k = { w[1], t1 };", "  assign k = { w[1], 1'h0 };",
     "still connected without a tie cell"),
    ("  wire [1:0] w;", "  wire signed [1:0] w;", "`signed` qualifier"),
    ("  wire [1:0] w;", "  wire [0:0] w;", "outside declared range"),
    (".Y(_w0_)", ".Y(w[2])", "outside declared range"),
    (".X(y)", ".X(w[2:1])", "outside declared range"),
    ("assign w[1] = t2", "assign w[2:2] = t2", "outside declared range"),
    ("{ w[1], t1 }", "{ w[1:2], t1 }", "outside declared range"),
    (".X(y)", ".X(y[0])", "select on scalar"),
    ("  output [1:0] k;", "  input [1:0] k;", "port list differs"),
])
def test_route_input_drift_is_named(tmp_path, needle, replacement, reason):
    paths = _write(tmp_path, ROUTE_INPUT.replace(needle, replacement))
    with pytest.raises(SystemExit) as exc:
        check_route_input.main(*paths)
    assert reason in str(exc.value.code)


def test_cell_output_alias_must_drive_towards_the_port(tmp_path):
    route_input = ROUTE_INPUT.replace("  wire t0;", "  wire t0;\n  wire y_driver;")
    route_input = route_input.replace("    .X(y)", "    .X(y_driver)")
    route_input = route_input.replace("  assign k =", "  assign y = y_driver;\n  assign k =")
    check_route_input.main(*_write(tmp_path, route_input))
    reversed_assign = route_input.replace("assign y = y_driver;", "assign y_driver = y;")
    with pytest.raises(SystemExit, match="connectivity differs"):
        check_route_input.main(*_write(tmp_path, reversed_assign))


@pytest.mark.parametrize("bounds", ["3:2", "2:3"])
def test_part_selects_follow_the_declared_direction(bounds):
    first, last = map(int, bounds.split(":"))
    widths = {"w": (first, last)}
    assert check_route_input._bits(f"w[{bounds}]", widths) == [("net", "w", first), ("net", "w", last)]
    with pytest.raises(SystemExit, match="reverses declared range"):
        check_route_input._bits(f"w[{last}:{first}]", widths)


def test_a_tie_cell_driving_both_values_is_a_conflict(tmp_path):
    route_input = ROUTE_INPUT.replace("    .HI(t0)", "    .HI(t1)")
    with pytest.raises(SystemExit) as exc:
        check_route_input.main(*_write(tmp_path, route_input))
    assert "tie conflict" in str(exc.value.code)


DIGEST = "0" * 64
REQUEST = FLOW_PNR / "request.json"


def _pin(pattern):
    """A flow/versions.mk pin, read the way the gate reads it."""
    return evidence_io.read_pin(REPO_ROOT, pattern, "flow/versions.mk", report_check._fail)


VARIANT = _pin(r"^PDK_VARIANT *:= *(\S+)")
REVISION = _pin(r"^PDK_REV *:= *(\S+)")
REPORT = {
    "status": "ok",
    "stage_reached": "route",
    "engine_version": _pin(r"^OPENROAD_VERSION *:= *(\S+)"),
    "hdl_toplevel": "baseband_top",
    "request_sha256": hashlib.sha256(REQUEST.read_bytes()).hexdigest(),
    "congestion": {"completeness": {"signal_net_count": 2, "unrouted_net_count": 0}},
    "power": {"pdn": True, "tapcell_master": "sky130_fd_sc_hd__tapvpwrvgnd_1", "placed": {}},
    "provenance": {
        "pdk": {"name": VARIANT, "version": f"open_pdks {REVISION}", "source": "explicit"},
        "klt_version": report_check._signoff_pin(),
        "input": {"content_hash": "sha256:" + DIGEST, "role": "netlist"},
        "deck": {"content_hash": "sha256:" + "1" * 64},
    },
    "die_area_um2": 3050300.0,
    "core_area_um2": 2977110.0,
    "utilization_pct": 41.7208,
    "wirelength_um": 6315218.0,
    "timing_status": "constrained",
    "worst_slack_ns": 1.5,
    "nominal_hold_slack_ns": 0.2,
    "corners": [],
    "gds_path": {"path": "run.gds", "scope": "repo"},
    "def_path": {"path": "run.def", "scope": "repo"},
    "verilog_path": {"path": "run.v", "scope": "repo"},
    "global_route_hook": report_check._hook_binding(),
    "engine_logs": [{"invocation_id": "one"}],
}
STREAM_BYTES = b"stream bytes"


def _conversion(data, source=STREAM_BYTES):
    """The record to_oasis.py prints for the OASIS bytes DATA, converted from the GDS bytes SOURCE."""
    return {
        "path": "out/baseband_top.oas", "format": "oasis", "tool": "klayout",
        "version": report_check.KLAYOUT_PIN,
        "options": {"strict_mode": True, "compression_level": 2, "standard_properties": True},
        "source_sha256": hashlib.sha256(source).hexdigest(), "source_bytes": len(source),
        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
        "dbu_um": 0.001, "top_cells": ["baseband_top"], "cells": 134, "instances": 1602060,
        "shapes": {"box": 15702, "path": 1089843, "polygon": 1370, "text": 1689},
        "texts_without_size_or_orientation": 1552, "exact_repeats_collapsed": 26,
    }


REPORT["gds_sha256"] = hashlib.sha256(STREAM_BYTES).hexdigest()
REPORT["stream"] = _conversion(STREAM_BYTES)
KLT_PIN = REPORT["provenance"]["klt_version"]


def test_report_binds_the_route_input_and_the_pins():
    report = copy.deepcopy(REPORT)
    assert report_check.check(report, DIGEST, REQUEST) is report


@pytest.mark.parametrize("mutate, reason", [
    (lambda r: r["provenance"]["input"].__setitem__("content_hash", "sha256:" + "9" * 64),
     "is not the route input's"),
    (lambda r: r["provenance"].__setitem__("klt_version", "0.8.0"), "not the signoff pin"),
    (lambda r: r["provenance"].pop("pdk"), "PDK"),
    (lambda r: r["provenance"]["pdk"].update(name="sky130B"), "sky130B"),
    (lambda r: r["provenance"]["pdk"].update(version=f"open_pdks {REVISION[:7]}"), "open_pdks"),
    (lambda r: r["provenance"]["pdk"].update(compatibility={"status": "mismatch"}), "mismatch"),
    (lambda r: r.__setitem__("engine_version", "26Q3-0000-g000000000"),
     "not the flow/versions.mk pin"),
    (lambda r: r["power"].__setitem__("pdn", False), "no power grid"),
    (lambda r: r["power"].__setitem__("tapcell_master", None), "no power grid"),
    (lambda r: r.__setitem__("stage_reached", "cts"), "stage_reached is 'cts'"),
    (lambda r: r.pop("core_area_um2"), "missing or invalid core_area_um2"),
    (lambda r: r.__setitem__("def_path", None), "missing or non-portable def_path"),
    (lambda r: r.pop("request_sha256"), "request_sha256"),
    (lambda r: r.pop("global_route_hook"), "global_route_hook"),
    (lambda r: r["global_route_hook"].__setitem__("sha256", "0" * 64), "not the committed"),
    (lambda r: r.pop("congestion"), "signal_net_count"),
    (lambda r: r["congestion"].pop("completeness"), "signal_net_count"),
])
def test_report_failures_are_named(mutate, reason):
    report = copy.deepcopy(REPORT)
    mutate(report)
    with pytest.raises(SystemExit) as exc:
        report_check.check(report, DIGEST, REQUEST)
    assert reason in str(exc.value)


@pytest.mark.parametrize("field,value", [
    ("signal_net_count", None), ("signal_net_count", 0), ("signal_net_count", True),
    ("unrouted_net_count", None), ("unrouted_net_count", 1), ("unrouted_net_count", -1),
    ("unrouted_net_count", False), ("unrouted_net_count", 0.0),
])
def test_report_requires_measured_signal_net_counts(field, value):
    report = copy.deepcopy(REPORT)
    counts = report["congestion"]["completeness"]
    if value is None:
        del counts[field]
    else:
        counts[field] = value
    with pytest.raises(SystemExit, match=field):
        report_check.check(report, DIGEST, REQUEST)


@pytest.mark.parametrize("mutate, reason", [
    (lambda r: r.pop("stream"), "no OASIS conversion record"),
    (lambda r: r["stream"].__setitem__("version", "0.30.12"), "not OASIS from the pinned KLayout"),
    (lambda r: r["stream"].__setitem__("format", "gds"), "not OASIS from the pinned KLayout"),
    (lambda r: r["stream"].__setitem__("source_sha256", "9" * 64), "is not the run's gds_sha256"),
])
def test_stream_record_failures_are_named(tmp_path, mutate, reason):
    report = copy.deepcopy(REPORT)
    mutate(report)
    (tmp_path / "layout.oas").write_bytes(STREAM_BYTES)
    with pytest.raises(SystemExit) as exc:
        report_check.check_stream(report, tmp_path / "layout.oas")
    assert reason in str(exc.value)


@pytest.mark.parametrize("field", ["gds_sha256", "source_sha256"])
@pytest.mark.parametrize("value", [None, "", "a" * 63, "g" * 64, 123])
def test_offline_stream_requires_valid_source_digests(tmp_path, field, value):
    report = copy.deepcopy(REPORT)
    target = report if field == "gds_sha256" else report["stream"]
    target[field] = value
    stream = tmp_path / "layout.oas"
    stream.write_bytes(STREAM_BYTES)
    with pytest.raises(SystemExit, match=f"invalid {field}"):
        report_check.check_stream(report, stream)

    # Matching missing or malformed hashes cannot establish provenance either.
    report["gds_sha256"] = value
    report["stream"]["source_sha256"] = value
    if value is None:
        del report["stream"]["source_sha256"]
    with pytest.raises(SystemExit, match="invalid gds_sha256"):
        report_check.check_stream(report, stream)


def test_stream_bytes_are_bound_to_the_record(tmp_path):
    stream = tmp_path / "layout.oas"
    stream.write_bytes(STREAM_BYTES)
    report_check.check_stream(copy.deepcopy(REPORT), stream)
    report = copy.deepcopy(REPORT)
    report["stream"]["path"] = "layout/baseband_top.oas"  # the committed path is not the scratch one
    report_check.check_stream(report, stream)
    for data in (b"stream bytes edited", STREAM_BYTES + b"\0"):
        stream.write_bytes(data)
        with pytest.raises(SystemExit, match="does not match report stream sha256"):
            report_check.check_stream(report, stream)
    stream.write_bytes(STREAM_BYTES)
    report["stream"]["bytes"] += 1
    with pytest.raises(SystemExit, match="bytes, not the recorded"):
        report_check.check_stream(report, stream)


def test_hook_is_bound_only_from_the_route_log(tmp_path):
    banner = f"KLT_FLOW_GLOBAL_ROUTE_HOOK sha256={REPORT['global_route_hook']['sha256']}"
    log = tmp_path / "stdout.log"
    route_log = {"script_name": "pnr_baseband_top_route.tcl",
                 "stdout_path": {"path": str(log), "scope": "host"}}
    log.write_text(f"[INFO GRT-0020]\n{banner}\n[INFO GRT-0018]\n")
    report = copy.deepcopy(REPORT)
    del report["global_route_hook"]
    report["engine_logs"] = [{"invocation_id": "one", "script_name": "pnr_baseband_top_cts.tcl"}, route_log]
    report_check.bind_hook(report)
    assert report["global_route_hook"] == REPORT["global_route_hook"]
    for text, reason in (
        ("banner never printed\n", "does not show the global-route hook banner"),
        (f"prefix {banner}\n", "does not show the global-route hook banner"),
        (f"{banner}\nKLT_FLOW_GLOBAL_ROUTE_HOOK sha256=wrong\n", "does not match"),
    ):
        log.write_text(text)
        with pytest.raises(SystemExit) as exc:
            report_check.bind_hook(report)
        assert reason in str(exc.value)
    report["engine_logs"] = [{"invocation_id": "one", "script_name": "pnr_baseband_top_cts.tcl"}]
    with pytest.raises(SystemExit, match="one route-stage engine log"):
        report_check.bind_hook(report)


@pytest.mark.parametrize("signal_layers", ["met1-met5", "met2-met5"])
def test_shim_preserves_requested_signal_layers_at_global_route(tmp_path, signal_layers):
    # KLT sets the signal range before calling global_route (attempts 1 and 2).
    stage = tmp_path / "route.tcl"
    stage.write_text(f"set_routing_layers -signal {signal_layers}\nglobal_route\n")
    engine = tmp_path / "engine"
    engine.write_text("""#!/usr/bin/env tclsh
proc set_routing_layers {args} {array set ::layers $args}
proc pin_access {} {}
proc set_global_routing_layer_adjustment {layers adjustment} {}
proc global_route {} {puts "routing signals=$::layers(-signal) clocks=$::layers(-clock)"}
eval [read stdin]
""")
    engine.chmod(0o755)
    result = subprocess.run([FLOW_PNR / "bin/openroad", stage], text=True, capture_output=True,
                            check=True, env={**os.environ, "OPENROAD_REAL": str(engine)})
    assert f"routing signals={signal_layers} clocks=met3-met5" in result.stdout.splitlines()


@pytest.mark.parametrize("stage_name", ["stage with $spaces.tcl", "revision{1.tcl"])
def test_shim_sources_and_records_the_same_hook_snapshot(tmp_path, monkeypatch, stage_name):
    root = tmp_path / "checkout with [brackets]"
    pnr = root / "flow/pnr"
    (pnr / "bin").mkdir(parents=True)
    shim = pnr / "bin/openroad"
    for name in ("bin/openroad", "global_route_hook.tcl"):
        shutil.copy2(FLOW_PNR / name, pnr / name)
    hook = root / report_check.HOOK
    original = hook.read_bytes()
    changed = original.replace(b"adjustment met1-met5 0.2", b"adjustment met1-met5 0.4")
    assert changed != original
    # Edit the checkout after the shim takes its snapshot, before Tcl sources it.
    replacement = tmp_path / "changed.tcl"
    replacement.write_bytes(changed)
    engine = tmp_path / "engine"
    engine.write_text("""#!/usr/bin/env tclsh
file copy -force $::env(REPLACEMENT) $::env(CHECKOUT_HOOK)
proc pin_access {} {}
proc set_global_routing_layer_adjustment {layers adjustment} {puts "adjustment=$adjustment"}
proc set_routing_layers {args} {}
proc global_route {option path} {puts "route called: $option $path"}
eval [read stdin]
""")
    engine.chmod(0o755)
    stage = tmp_path / stage_name
    stage.write_text("global_route -congestion_report_file {report with spaces.rpt}\n")
    result = subprocess.run([shim, "-no_init", "-exit", stage], text=True, capture_output=True, check=True,
                            env={**os.environ, "OPENROAD_REAL": str(engine), "CHECKOUT_HOOK": str(hook),
                                 "REPLACEMENT": str(replacement)})
    digest = hashlib.sha256(original).hexdigest()
    assert result.stdout.splitlines() == [
        f"KLT_FLOW_GLOBAL_ROUTE_HOOK sha256={digest}", "adjustment=0.2",
        "route called: -congestion_report_file report with spaces.rpt",
    ]
    log = tmp_path / "route.log"
    log.write_text(result.stdout)
    report = {"engine_logs": [{"script_name": "stage_route.tcl", "stdout_path": {"path": str(log)}}]}
    monkeypatch.setattr(report_check, "ROOT", root)
    assert hook.read_bytes() == changed
    with pytest.raises(SystemExit, match="does not match"):
        report_check.bind_hook(report)
    assert "global_route_hook" not in report
    hook.write_bytes(original)
    report_check.bind_hook(report)
    assert report["global_route_hook"]["sha256"] == digest


@pytest.mark.parametrize(("args", "expected"), [
    ([], ["-threads", "3"]),
    (["-version"], ["-version"]),
    (["-help"], ["-help"]),
    (["-metrics", "metrics.json"], ["-threads", "3", "-metrics", "metrics.json"]),
])
def test_shim_passes_engine_arguments_and_status(tmp_path, args, expected):
    engine = tmp_path / "engine"
    engine.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 17\n')
    engine.chmod(0o755)
    result = subprocess.run([FLOW_PNR / "bin/openroad", *args], capture_output=True, text=True, check=False,
                            env={**os.environ, "OPENROAD_REAL": str(engine), "OPENROAD_THREADS": "3"})
    assert result.returncode == 17
    assert result.stdout.splitlines() == expected


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_interrupt_running_openroad_stage(tmp_path, sig):
    engine = tmp_path / "engine"
    engine.write_text("#!/bin/sh\necho ready\nexec sleep 60\n")
    engine.chmod(0o755)
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    with subprocess.Popen([FLOW_PNR / "bin/openroad", "stage.tcl"], start_new_session=True, stdout=subprocess.PIPE, text=True,
                          env={**os.environ, "OPENROAD_REAL": str(engine), "TMPDIR": str(scratch)}) as proc:
        try:
            assert proc.stdout.readline() == "ready\n"
            proc.send_signal(sig)
            assert proc.wait(timeout=5) == -sig
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
    assert list(scratch.iterdir()) == []


def test_shim_reaches_an_engine_that_gets_only_standard_input(tmp_path):
    # An `openroad` that is a container wrapper hands its engine descriptors
    # 0-2 and the OPENROAD_* variables and nothing else, so a snapshot on
    # /dev/fd and a KLT_* variable never arrive: the first run on such a
    # worker stopped with "cannot open '/dev/fd/4'".
    stage = tmp_path / "route.tcl"
    stage.write_text("global_route -verbose\n")
    engine = tmp_path / "engine"
    engine.write_text("""#!/bin/sh
exec 3>&- 4>&- 5>&- 6>&- 7>&- 8>&- 9>&-
exec env -i PATH="$PATH" tclsh "$0.tcl"
""")
    (tmp_path / "engine.tcl").write_text("""# The engine inside the container: no KLT_* variable, nothing above descriptor 2.
if {[array names env KLT_*] ne ""} {puts "leaked $env(KLT_PNR_HOOK)"; exit 3}
proc pin_access {} {}
proc set_global_routing_layer_adjustment {layers adjustment} {}
proc set_routing_layers {args} {}
proc klt_global_route {args} {puts "routed with [llength $args] option"}
eval [read stdin]
""")
    for path in (engine, tmp_path / "engine.tcl"):
        path.chmod(0o755)
    result = subprocess.run([FLOW_PNR / "bin/openroad", "-no_init", "-exit", stage], text=True, capture_output=True,
                            check=True, env={**os.environ, "OPENROAD_REAL": str(engine)})
    digest = hashlib.sha256((report_check.ROOT / report_check.HOOK).read_bytes()).hexdigest()
    assert result.stdout.splitlines() == [
        f"KLT_FLOW_GLOBAL_ROUTE_HOOK sha256={digest}", "routed with 1 option",
    ]


@pytest.mark.parametrize("closed_stdin", [False, True], ids=["open-stdin", "closed-stdin"])
def test_shim_stops_a_failing_stage_and_exits_nonzero(tmp_path, closed_stdin):
    # Read from standard input, a failing command neither ends the script
    # nor fails the run (the engine reads on and exits 0), so the stage is
    # sourced under catch: what follows the failure must not run.
    stage = tmp_path / "route.tcl"
    stage.write_text('puts "before the failure"\nerror "engine said no"\nputs "after the failure"\n')
    engine = tmp_path / "engine"
    # Tcl reading commands directly from stdin reports errors and continues.
    # A script that evaluates stdin would exit 1 on an uncaught error itself.
    engine.write_text("""#!/bin/sh
{ printf '%s\\n' 'proc global_route {} {}'; cat; } | tclsh
""")
    engine.chmod(0o755)
    command = [FLOW_PNR / "bin/openroad", "-no_init", "-exit", stage]
    if closed_stdin:
        command = ["sh", "-c", 'exec "$@" 0<&-', "sh", *command]
    result = subprocess.run(command, stdin=subprocess.DEVNULL, text=True, capture_output=True,
                            check=False, env={**os.environ, "OPENROAD_REAL": str(engine)})
    assert result.returncode == 1
    assert "before the failure" in result.stdout
    assert "after the failure" not in result.stdout
    assert "engine said no" in result.stderr


@pytest.mark.parametrize("engine_setup,hook_prefix,reason", [
    ("", "", 'can\'t rename "::global_route"'),
    ("proc global_route {} {}", 'error "hook initialization failed"\n', "hook initialization failed"),
])
def test_shim_stops_on_hook_initialization_failure(tmp_path, engine_setup, hook_prefix, reason):
    pnr = tmp_path / "flow/pnr"
    (pnr / "bin").mkdir(parents=True)
    shim = pnr / "bin/openroad"
    shutil.copy2(FLOW_PNR / "bin/openroad", shim)
    (pnr / "global_route_hook.tcl").write_bytes(
        hook_prefix.encode() + (FLOW_PNR / "global_route_hook.tcl").read_bytes()
    )
    stage = tmp_path / "route.tcl"
    stage.write_text('puts "STAGE_RAN"\n')
    engine = tmp_path / "engine"
    # Direct stdin has the same error-and-continue behavior as the stage test.
    engine.write_text(f"""#!/bin/sh
{{ printf '%s\\n' '{engine_setup}'; cat; }} | tclsh
""")
    engine.chmod(0o755)
    result = subprocess.run([shim, "-no_init", "-exit", stage], text=True, capture_output=True,
                            env={**os.environ, "OPENROAD_REAL": str(engine)})
    assert result.returncode == 1
    assert "STAGE_RAN" not in result.stdout
    assert reason in result.stderr


def test_leaf_reproduction_preserves_report_paths(tmp_path):
    checkout = tmp_path / "alternate checkout"
    checkout.mkdir()
    engine = tmp_path / "engine.tcl"
    engine.write_text("""# Record the detailed routing call; stub the remaining OpenROAD commands.
proc detailed_route {args} {foreach arg $args {puts $arg}}
proc unknown {args} {}
source [lindex $argv 0]
""")
    repro = FLOW_PNR / "records/2026-12-20/repro-le1m_rx_disc.tcl"
    result = subprocess.run(["tclsh", engine, repro], cwd=checkout, text=True, capture_output=True,
                            env={**os.environ, "PDK_ROOT": str(tmp_path / "pdk")})
    out = checkout / "flow/build/pnr/repro-le1m_rx_disc"
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "-output_drc", str(out / "drc.rpt"), "-output_maze", str(out / "maze.log"),
        "-or_seed", "1", "-droute_end_iter", "64", "REPRO_DONE",
    ]


def test_abutment_counts_each_cell_once_per_row(tmp_path):
    lef = tmp_path / "cell.lef"
    lef.write_text("MACRO cell\n  SIZE 1 BY 2 ;\nEND cell\n")
    placed = tmp_path / "placed.def"
    placed.write_text("""COMPONENTS 4 ;
- first cell + PLACED ( 0 0 ) N ;
- second cell + PLACED ( 1000 0 ) N ;
- third cell + PLACED ( 4000 0 ) N ;
- fourth cell + PLACED ( 0 2000 ) N ;
END COMPONENTS
""")
    result = _cli("abutment_stats.py", placed, lef, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert "isolated 50.0%" in result.stdout
    assert "runs of 1-1 cells: 2 runs, 50.0% of cells" in result.stdout
    assert "runs of 2-4 cells: 1 runs, 50.0% of cells" in result.stdout


def test_compare_ignores_only_engine_logs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stream = tmp_path / "layout.oas"
    stream.write_bytes(STREAM_BYTES)
    (tmp_path / "run.gds").write_bytes(STREAM_BYTES)
    fresh = copy.deepcopy(REPORT)
    committed = copy.deepcopy(REPORT)
    committed["engine_logs"] = [{"invocation_id": "two"}]
    assert "reproduces the committed report" in report_check.compare(fresh, committed, stream)
    summary = report_check.summary(fresh)
    assert "41.7208" in summary and REPORT["stream"]["sha256"] in summary
    assert "gds sha256 " + REPORT["gds_sha256"] in summary
    # The same route, converted to a stream that is not the committed bytes.
    committed["wirelength_um"] = 1.0
    with pytest.raises(SystemExit) as exc:
        report_check.compare(fresh, committed, stream)
    assert "['wirelength_um']" in str(exc.value)
    committed["wirelength_um"] = fresh["wirelength_um"]
    committed["stream"]["sha256"] = "0" * 64
    with pytest.raises(SystemExit) as exc:
        report_check.compare(fresh, committed, stream)
    assert "['stream']" in str(exc.value)
    committed["stream"] = copy.deepcopy(fresh["stream"])
    stream.write_bytes(b"edited")
    with pytest.raises(SystemExit) as exc:
        report_check.compare(fresh, committed, stream)
    assert "is not the committed stream's" in str(exc.value)


# ------------------------------------- the committed historical report (#372)
# The committed P&R report records klt 0.9.2 while the signoff pin has moved.
# Offline verification of that report, at its path, accepts the build it
# records; a route and an attest never do, and nothing else about it relaxes.

def _recorded_report(version=report_check.RECORDED_KLT):
    report = copy.deepcopy(REPORT)
    report["provenance"]["klt_version"] = version
    return report


def test_recorded_report_passes_only_with_the_recorded_build():
    assert report_check.RECORDED_KLT != report_check._signoff_pin()
    assert report_check.check(_recorded_report(), DIGEST, REQUEST, recorded=True)
    # Without the flag it is an ordinary off-pin report.
    with pytest.raises(SystemExit, match="not the signoff pin"):
        report_check.check(_recorded_report(), DIGEST, REQUEST)
    # The flag admits the one recorded build, not any older one.
    with pytest.raises(SystemExit) as exc:
        report_check.check(_recorded_report("0.8.0"), DIGEST, REQUEST, recorded=True)
    assert "produced by klt 0.8.0, not the signoff pin" in str(exc.value)
    assert f"nor the recorded {report_check.RECORDED_KLT}" in str(exc.value)


@pytest.mark.parametrize("mutate, reason", [
    (lambda r: r["provenance"]["input"].__setitem__("content_hash", "sha256:" + "9" * 64),
     "is not the route input's"),
    (lambda r: r["provenance"].pop("pdk"), "PDK"),
    (lambda r: r.__setitem__("engine_version", "26Q3-0000-g000000000"),
     "not the flow/versions.mk pin"),
    (lambda r: r.pop("global_route_hook"), "global_route_hook"),
    (lambda r: r.pop("request_sha256"), "request_sha256"),
    (lambda r: r["congestion"]["completeness"].__setitem__("unrouted_net_count", 1),
     "unrouted_net_count"),
])
def test_recorded_report_keeps_every_other_binding(mutate, reason):
    # Only the klt build is accepted as recorded; the request, route input,
    # hook, PDK, engine and completeness checks all still apply to it.
    report = _recorded_report()
    mutate(report)
    with pytest.raises(SystemExit, match=reason):
        report_check.check(report, DIGEST, REQUEST, recorded=True)


def test_cross_version_reproduction_is_named(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stream = tmp_path / "layout.oas"
    stream.write_bytes(STREAM_BYTES)
    (tmp_path / "run.gds").write_bytes(STREAM_BYTES)
    fresh = copy.deepcopy(REPORT)  # the signoff pin
    committed = _recorded_report()
    with pytest.raises(SystemExit) as exc:
        report_check.compare(fresh, committed, stream)
    text = str(exc.value)
    assert "['provenance']" in text
    assert f"this run is klt {KLT_PIN} and the committed report records klt {report_check.RECORDED_KLT}" in text
    assert f"Reproduce at the recorded revision, klayout-tools=={report_check.RECORDED_KLT}" in text
    # A provenance difference within one build is an ordinary mismatch.
    committed["provenance"]["deck"] = {"content_hash": "sha256:" + "2" * 64}
    with pytest.raises(SystemExit) as exc:
        report_check.compare(_recorded_report(), committed, stream)
    assert str(exc.value) == "ERROR: place-and-route report: differs from the committed report in ['provenance']"


def test_main_binds_the_recorded_build_to_the_committed_report_path(tmp_path, monkeypatch, capsys):
    # A checkout of this repo's pin files, so the checker resolves them there.
    for name in ("flow/versions.mk", ".github/workflows/signoff.yml", "flow/pnr/global_route_hook.tcl"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / name, tmp_path / name)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(report_check, "ROOT", tmp_path)
    request = tmp_path / "flow/pnr/request.json"
    request.write_bytes(REQUEST.read_bytes())
    committed = tmp_path / report_check.RECORDED_REPORT
    committed.parent.mkdir(parents=True)
    committed.write_text(json.dumps(_recorded_report()))
    report_check.main([str(committed), DIGEST, "--request", str(request)])
    assert f"klt {report_check.RECORDED_KLT}" in capsys.readouterr().out
    # The same bytes anywhere else are a new report, held to the signoff pin.
    elsewhere = tmp_path / "flow/build/pnr/pnr.json"
    elsewhere.parent.mkdir(parents=True)
    elsewhere.write_bytes(committed.read_bytes())
    with pytest.raises(SystemExit, match="not the signoff pin"):
        report_check.main([str(elsewhere), DIGEST, "--request", str(request)])
    # A route at that path is still a route: --record-stream never opts in.
    raw = _recorded_report()
    for bound in ("request_sha256", "global_route_hook", "gds_sha256", "stream"):
        del raw[bound]
    route_log = tmp_path / "route.stdout.log"
    route_log.write_text(f"KLT_FLOW_GLOBAL_ROUTE_HOOK sha256={REPORT['global_route_hook']['sha256']}\n")
    raw["engine_logs"] = [{"invocation_id": "one", "script_name": "pnr_baseband_top_route.tcl",
                           "stdout_path": {"path": str(route_log), "scope": "host"}}]
    committed.write_text(json.dumps(raw))
    (tmp_path / "run.gds").write_bytes(b"route stream")
    raw_on_disk = committed.read_text()
    with pytest.raises(SystemExit, match="not the signoff pin"):
        report_check.main([str(committed), DIGEST, "--request", str(request),
                           "--record-stream", "run.gds"])
    assert committed.read_text() == raw_on_disk  # nothing bound to an off-pin route


def test_attest_never_accepts_an_off_pin_route(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "pnr.json").write_text(json.dumps(_recorded_report()))
    paths = [scratch] + [tmp_path / name for name in
                         ("pnr.json", "layout.oas", "item2.json", "block.json", "verdict.json")]
    with pytest.raises(SystemExit, match="not the signoff pin"):
        attest.attest([], DIGEST, *paths)


def _cli(script, *args, cwd, env=None):
    return subprocess.run([sys.executable, str(FLOW_PNR / script), *map(str, args)],
                          cwd=cwd, capture_output=True, text=True,
                          env={**os.environ, **env} if env else None)


FAKE_CONVERTER = """import hashlib, json, sys
from pathlib import Path
gds, oasis = Path(sys.argv[2]), Path(sys.argv[3])
if gds.read_bytes() == b"unconvertible":
    sys.exit("ERROR: OASIS conversion: unsupported shape")
data = b"oasis " + gds.read_bytes()
oasis.write_bytes(data)
print(json.dumps({
    "format": "oasis", "tool": "klayout", "version": VERSION, "options": {},
    "source_sha256": hashlib.sha256(gds.read_bytes()).hexdigest(), "source_bytes": gds.stat().st_size,
    "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
    "dbu_um": 0.001, "top_cells": ["baseband_top"], "cells": 1, "instances": 0, "shapes": {},
    "texts_without_size_or_orientation": 0, "exact_repeats_collapsed": 0}))
"""


def _converter_env(tmp_path, version=report_check.KLAYOUT_PIN):
    """KLAYOUT_PYTHON as a stand-in for the pinned KLayout running to_oasis.py."""
    fake = tmp_path / "fake_to_oasis.py"
    fake.write_text(FAKE_CONVERTER.replace("VERSION", repr(version)))
    return {"KLAYOUT_PYTHON": f"{sys.executable} {fake}"}


def test_default_klayout_python_pins_the_dependency(monkeypatch):
    monkeypatch.delenv("KLAYOUT_PYTHON", raising=False)
    assert report_check.klayout_python(KLT_PIN) == [
        "uvx", "--from", f"klayout-tools=={KLT_PIN}",
        "--with", f"klayout=={report_check.KLAYOUT_PIN}", "python",
    ]


def test_installed_pdk_identity_with_identical_liberty(tmp_path):
    # Exercise the driver's attest entry point with prior evidence in place.
    flow = tmp_path / "flow"
    (flow / "pnr").mkdir(parents=True)
    for script in ("pdk_check.py", "run.sh"):
        shutil.copy2(FLOW_PNR / script, flow / "pnr")
    shutil.copy2(FLOW_PNR.parent / "versions.mk", flow)
    (flow / "build/pnr/out").mkdir(parents=True)
    (flow / "build/pnr/out/baseband_top.gds").write_bytes(b"new stream")
    (flow / "build/pnr/pnr.json").write_text("{}")
    previous = {}
    for name in ("layout/baseband_top.oas", "manifests/reports/pnr.json", "manifests/item2-attestation.json",
                 "manifests/sky130-ble-baseband.json", "manifests/sky130-ble-baseband.signoff.json"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        previous[path] = f"previous {name}".encode()
        path.write_bytes(previous[path])
    liberty = b"identical Liberty bytes"
    (flow / "synth").mkdir()
    (flow / "synth/liberty_record.txt").write_text(f"liberty_sha256: {hashlib.sha256(liberty).hexdigest()}\n")
    for install, node, revision, valid in [
        ("pinned", VARIANT, REVISION, True),
        ("other-revision", VARIANT, "1" * 40, False),
        ("other-variant", "sky130B", REVISION, False),
    ]:
        tree = tmp_path / install / VARIANT
        (tree / ".config").mkdir(parents=True)
        (tree / ".config/nodeinfo.json").write_text(json.dumps({"node": node}))
        (tree / "SOURCES").write_text(f"open_pdks {revision}\n")
        lib = tree / "libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib"
        lib.parent.mkdir(parents=True)
        lib.write_bytes(liberty)
        if valid:
            result = _cli("pdk_check.py", tree, VARIANT, REVISION, cwd=tmp_path)
            assert result.returncode == 0, result.stderr
        else:
            result = subprocess.run(["bash", flow / "pnr/run.sh", "attest"], cwd=tmp_path, capture_output=True,
                                    text=True, env={**os.environ, "PDK_ROOT": str(tree.parent)})
            assert result.returncode != 0 and (node if node != VARIANT else revision) in result.stderr
            assert {p: p.read_bytes() for p in previous} == previous


@pytest.mark.parametrize("counts", [{"signal_net_count": 2, "unrouted_net_count": 1},
                                    {"signal_net_count": 2}])
def test_incomplete_route_cannot_record_stream(tmp_path, counts):
    report = copy.deepcopy(REPORT)
    report["congestion"]["completeness"] = counts
    del report["request_sha256"]
    path = tmp_path / "pnr.json"
    raw = json.dumps(report)
    path.write_text(raw)
    (tmp_path / "run.gds").write_bytes(b"stream bytes")
    result = _cli("report_check.py", path, DIGEST, "--request", REQUEST,
                  "--record-stream", "run.gds", cwd=tmp_path)
    assert result.returncode != 0 and "unrouted_net_count" in result.stderr
    assert path.read_text() == raw


def test_report_cli_records_and_compares_stream(tmp_path):
    request = tmp_path / "flow/pnr/request.json"
    request.parent.mkdir(parents=True)
    request.write_bytes(REQUEST.read_bytes())
    (tmp_path / "run.gds").write_bytes(b"route stream")
    (tmp_path / "baseband_top.oas").write_bytes(b"oasis route stream")
    (tmp_path / "layout.oas").write_bytes(b"oasis route stream")
    fresh = tmp_path / "fresh.json"
    raw = copy.deepcopy(REPORT)
    for bound in ("request_sha256", "global_route_hook", "gds_sha256", "stream"):
        del raw[bound]
    route_log = tmp_path / "route.stdout.log"
    route_log.write_text(f"KLT_FLOW_GLOBAL_ROUTE_HOOK sha256={REPORT['global_route_hook']['sha256']}\n")
    raw["engine_logs"] = [{"invocation_id": "one", "script_name": "pnr_baseband_top_route.tcl",
                           "stdout_path": {"path": str(route_log), "scope": "host"}}]
    fresh.write_text(json.dumps(raw))
    snapshot = tmp_path / "run-request.json"
    snapshot.write_bytes(request.read_bytes())
    wrong_converter = _converter_env(tmp_path, version="0.30.13")
    result = _cli("report_check.py", fresh, DIGEST, "--request", snapshot,
                  "--record-stream", "run.gds", cwd=tmp_path, env=wrong_converter)
    assert result.returncode != 0 and "not OASIS from the pinned KLayout" in result.stderr
    bound = json.loads(fresh.read_text())
    assert bound["gds_sha256"] == hashlib.sha256(b"route stream").hexdigest()
    assert "stream" not in bound
    # Retrying recording after a failed conversion cannot bind different GDS bytes.
    (tmp_path / "run.gds").write_bytes(b"changed GDS")
    converter = _converter_env(tmp_path)
    result = _cli("report_check.py", fresh, DIGEST, "--request", snapshot,
                  "--record-stream", "run.gds", cwd=tmp_path, env=converter)
    assert result.returncode != 0 and "route stream differs from the digest" in result.stderr
    assert json.loads(fresh.read_text()) == bound
    (tmp_path / "run.gds").write_bytes(b"route stream")
    result = _cli("report_check.py", fresh, DIGEST, "--request", snapshot,
                  "--record-stream", "run.gds", cwd=tmp_path, env=converter)
    assert result.returncode == 0, result.stderr
    recorded = json.loads(fresh.read_text())
    assert recorded["request_sha256"] == REPORT["request_sha256"]
    assert recorded["global_route_hook"] == REPORT["global_route_hook"]
    assert recorded["gds_sha256"] == hashlib.sha256(b"route stream").hexdigest()
    # The committed stream is bound as a conversion of the bound GDS bytes.
    assert recorded["stream"]["path"] == "baseband_top.oas"
    assert recorded["stream"]["source_sha256"] == recorded["gds_sha256"]
    assert recorded["stream"]["sha256"] == hashlib.sha256(b"oasis route stream").hexdigest()
    assert recorded["stream"]["version"] == report_check.KLAYOUT_PIN
    assert "sha256 " + recorded["stream"]["sha256"] in result.stdout
    route_log.write_text("no banner\n")
    fresh.write_text(json.dumps(raw))
    result = _cli("report_check.py", fresh, DIGEST, "--request", snapshot,
                  "--record-stream", "run.gds", cwd=tmp_path, env=converter)
    assert result.returncode != 0 and "does not show the global-route hook banner" in result.stderr
    assert json.loads(fresh.read_text()) == raw
    route_log.write_text(f"KLT_FLOW_GLOBAL_ROUTE_HOOK sha256={REPORT['global_route_hook']['sha256']}\n")
    fresh.write_text(json.dumps(raw))
    (tmp_path / "run.gds").write_bytes(b"unconvertible")
    result = _cli("report_check.py", fresh, DIGEST, "--request", snapshot,
                  "--record-stream", "run.gds", cwd=tmp_path, env=converter)
    # The GDS stays bound for a later conversion; nothing is bound to a stream.
    assert result.returncode != 0 and "unsupported shape" in result.stderr
    recorded = json.loads(fresh.read_text())
    assert recorded["gds_sha256"] == hashlib.sha256(b"unconvertible").hexdigest()
    assert "stream" not in recorded
    (tmp_path / "run.gds").write_bytes(b"route stream")
    fresh.write_text(json.dumps(raw))
    result = _cli("report_check.py", fresh, DIGEST, "--request", snapshot,
                  "--record-stream", "run.gds", cwd=tmp_path, env=converter)
    assert result.returncode == 0, result.stderr
    committed = tmp_path / "committed.json"
    committed.write_bytes(fresh.read_bytes())
    result = _cli("report_check.py", fresh, DIGEST, "--compare", committed,
                  "--stream", "layout.oas", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert "reproduces the committed report" in result.stdout
    # The portable report must still describe the actual GDS of the fresh run.
    gds = tmp_path / "run.gds"
    gds.write_bytes(b"changed GDS")
    result = _cli("report_check.py", fresh, DIGEST, "--compare", committed,
                  "--stream", "layout.oas", cwd=tmp_path)
    assert result.returncode != 0 and "route stream differs from the digest" in result.stderr
    gds.unlink()
    result = _cli("report_check.py", fresh, DIGEST, "--compare", committed,
                  "--stream", "layout.oas", cwd=tmp_path)
    assert result.returncode != 0 and "missing or empty route stream" in result.stderr
    # Offline verification needs the digests and OASIS, without the scratch GDS.
    result = _cli("report_check.py", committed, DIGEST, "--stream", "layout.oas", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    gds.write_bytes(b"route stream")
    (tmp_path / "layout.oas").write_bytes(b"changed stream")
    result = _cli("report_check.py", fresh, DIGEST, "--compare", committed,
                  "--stream", "layout.oas", cwd=tmp_path)
    assert result.returncode != 0
    assert "does not match report stream sha256" in result.stderr
    (tmp_path / "layout.oas").write_bytes(b"oasis route stream")
    # The fresh run's own stream is what --compare holds against the committed one.
    (tmp_path / "baseband_top.oas").write_bytes(b"edited")
    result = _cli("report_check.py", fresh, DIGEST, "--compare", committed,
                  "--stream", "layout.oas", cwd=tmp_path)
    assert result.returncode != 0 and "baseband_top.oas" in result.stderr
    (tmp_path / "baseband_top.oas").write_bytes(b"oasis route stream")
    changed = json.loads(request.read_text())
    changed["seed"] += 1
    request.write_text(json.dumps(changed))
    result = _cli("report_check.py", committed, DIGEST, "--stream", "layout.oas", cwd=tmp_path)
    assert result.returncode != 0 and "request_sha256" in result.stderr


def _envelope(stream, data, top="baseband_top"):
    bound = "sha256:" + hashlib.sha256(data).hexdigest()
    return {
        "status": "pass", "t1_item": 2,
        "provenance": {"input": {"path": {"path": str(stream), "scope": "repo"}, "content_hash": bound}},
        "attestation": {"checks": [{"check": "top_cell_non_empty", "passed": True, "top_cells": [top]}]},
    }


def test_evidence_checker_cli(tmp_path):
    data = b"stream bytes"
    (tmp_path / "layout.oas").write_bytes(data)
    envelope = _envelope("layout.oas", data)
    (tmp_path / "envelope.json").write_text(json.dumps(envelope))
    (tmp_path / "manifest.json").write_text(json.dumps({"evidence": {"2": {
        "file": "envelope.json", "content_hash": envelope["provenance"]["input"]["content_hash"],
    }}}))
    report = tmp_path / "pnr.json"
    report.write_text(json.dumps({"stream": {"sha256": hashlib.sha256(data).hexdigest()}}))
    result = _cli("evidence_check.py", "layout.oas", "envelope.json", "manifest.json", report, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    (tmp_path / "layout.oas").write_bytes(b"changed stream")
    result = _cli("evidence_check.py", "layout.oas", "envelope.json", "manifest.json", report, cwd=tmp_path)
    assert result.returncode != 0 and "hashes to" in result.stderr
    # A stream that matches the envelope but not the report's conversion record.
    (tmp_path / "layout.oas").write_bytes(data)
    report.write_text(json.dumps({"stream": {"sha256": "0" * 64}}))
    result = _cli("evidence_check.py", "layout.oas", "envelope.json", "manifest.json", report, cwd=tmp_path)
    assert result.returncode != 0 and "records stream sha256" in result.stderr
    # Without the report the stream is held against the envelope and manifest alone.
    result = _cli("evidence_check.py", "layout.oas", "envelope.json", "manifest.json", cwd=tmp_path)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("failure", ["empty_report", "input_digest", "stream_path", "changed_stream",
                                     "unrouted", "missing_count", "changed_seed", "changed_floorplan",
                                     "wrong_pdk_revision", "pdk_mismatch", "wrong_top", "grade_unmet",
                                     "changed_oasis", "missing_oasis", "unbound_oasis", "success"])
def test_attest_validates_before_publication(tmp_path, monkeypatch, failure):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    scratch = Path("scratch")
    (scratch / "out").mkdir(parents=True)
    scratch_stream = scratch / "out/baseband_top.gds"
    data = b"route stream"
    scratch_stream.write_bytes(data)
    oasis = b"oasis " + data
    scratch_oasis = scratch / "out/baseband_top.oas"
    scratch_oasis.write_bytes(oasis)
    report = copy.deepcopy(REPORT)
    request = Path("flow/pnr/request.json")
    request.parent.mkdir(parents=True)
    request.write_bytes(REQUEST.read_bytes())
    report["gds_path"]["path"] = str(scratch_stream)
    report["gds_sha256"] = hashlib.sha256(data).hexdigest()
    report["stream"] = {**_conversion(oasis, data), "path": "scratch/out/baseband_top.oas"}
    if failure == "changed_oasis":
        scratch_oasis.write_bytes(b"edited after the conversion")
    elif failure == "missing_oasis":
        scratch_oasis.unlink()
    elif failure == "unbound_oasis":
        report["stream"]["source_sha256"] = hashlib.sha256(b"another route").hexdigest()
    if failure == "input_digest":
        report["provenance"]["input"]["content_hash"] = "sha256:" + "1" * 64
    elif failure == "stream_path":
        report["gds_path"]["path"] = "other.gds"
    elif failure == "changed_stream":
        scratch_stream.write_bytes(b"changed")
    elif failure == "unrouted":
        report["congestion"]["completeness"]["unrouted_net_count"] = 1
    elif failure == "missing_count":
        del report["congestion"]["completeness"]["unrouted_net_count"]
    elif failure == "wrong_pdk_revision":
        report["provenance"]["pdk"]["version"] = "open_pdks " + "1" * 40
    elif failure == "pdk_mismatch":
        report["provenance"]["pdk"]["compatibility"] = {"status": "mismatch"}
    elif failure in ("changed_seed", "changed_floorplan"):
        changed = json.loads(request.read_text())
        if failure == "changed_seed":
            changed["seed"] += 1
        else:
            changed["floorplan"]["utilization_pct"] -= 10
        request.write_text(json.dumps(changed))
    (scratch / "pnr.json").write_text("" if failure == "empty_report" else json.dumps(report))
    report_path, stream, envelope, manifest, verdict = map(Path, (
        "report.json", "layout.oas", "envelope.json", "manifest.json", "verdict.json"))
    manifest.write_text('{"evidence": {}}')
    for path in (report_path, stream, envelope, verdict):
        path.write_bytes(b"older evidence")
    files = (report_path, stream, envelope, manifest, verdict)
    previous = {p: p.read_bytes() for p in files}

    # Simulate KLT's two responses; its actual stream/grade contract is also
    # exercised with the pinned tool in the attended verification.
    fake = tmp_path / "fake_klt.py"
    fake.write_text("import json, sys\nfrom pathlib import Path\n"
                    "if '--attest' in sys.argv:\n"
                    f"    Path({str(envelope)!r}).write_text({json.dumps(_envelope(stream, oasis, 'unrelated' if failure == 'wrong_top' else 'baseband_top'))!r})\n"
                    "else:\n"
                    f"    print({json.dumps({'items': [{'tier': 'T1', 'id': 2, 'status': 'unmet' if failure == 'grade_unmet' else 'met'}]})!r})\n"
                    "    sys.exit(3)\n")
    args = ([sys.executable, str(fake)], DIGEST, scratch, report_path, stream, envelope, manifest, verdict)
    if failure == "success":
        attest.attest(*args)
        assert stream.read_bytes() == oasis
        assert json.loads(report_path.read_text())["stream"]["sha256"] == hashlib.sha256(oasis).hexdigest()
        assert json.loads(verdict.read_text())["items"][0]["status"] == "met"
    else:
        with pytest.raises((SystemExit, ValueError, subprocess.CalledProcessError)):
            attest.attest(*args)
        assert {p: p.read_bytes() for p in files} == previous


def test_attest_converts_a_run_that_predates_the_stream_step(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    scratch = Path("scratch")
    (scratch / "out").mkdir(parents=True)
    data = b"route stream"
    (scratch / "out/baseband_top.gds").write_bytes(data)
    report = copy.deepcopy(REPORT)
    del report["stream"]
    report["gds_path"]["path"] = "scratch/out/baseband_top.gds"
    report["gds_sha256"] = hashlib.sha256(data).hexdigest()
    (scratch / "pnr.json").write_text(json.dumps(report))
    request = Path("flow/pnr/request.json")
    request.parent.mkdir(parents=True)
    request.write_bytes(REQUEST.read_bytes())
    scratch_report = scratch / "pnr.json"
    bound = scratch_report.read_bytes()
    monkeypatch.setenv("KLAYOUT_PYTHON", _converter_env(tmp_path, "0.30.13")["KLAYOUT_PYTHON"])
    report_path, stream, envelope, manifest, verdict = map(Path, (
        "report.json", "layout.oas", "envelope.json", "manifest.json", "verdict.json"))
    manifest.write_text('{"evidence": {}}')
    fake = tmp_path / "fake_klt.py"
    fake.write_text("import json, sys\nfrom pathlib import Path\n"
                    "if '--attest' in sys.argv:\n"
                    f"    Path({str(envelope)!r}).write_text({json.dumps(_envelope(stream, b'oasis ' + data))!r})\n"
                    "else:\n"
                    "    print(json.dumps({'items': [{'tier': 'T1', 'id': 2, 'status': 'met'}]}))\n"
                    "    sys.exit(3)\n")
    args = ([sys.executable, str(fake)], DIGEST, scratch, report_path, stream, envelope, manifest, verdict)
    with pytest.raises(SystemExit, match="not OASIS from the pinned KLayout"):
        attest.attest(*args)
    assert scratch_report.read_bytes() == bound
    assert not stream.exists() and not envelope.exists()

    monkeypatch.setenv("KLAYOUT_PYTHON", _converter_env(tmp_path)["KLAYOUT_PYTHON"])
    attest.attest(*args)
    assert stream.read_bytes() == b"oasis " + data
    assert json.loads(scratch_report.read_bytes())["stream"]["version"] == report_check.KLAYOUT_PIN
    # The scratch report carries the conversion, so a second attest verifies rather than converts.
    monkeypatch.setenv("KLAYOUT_PYTHON", f"{sys.executable} missing_converter.py")
    attest.attest(*args)


TINY_GDS = """import sys
import klayout.db as db
layout = db.Layout()
layout.dbu = 0.001
metal, label = layout.layer(68, 20), layout.layer(68, 5)
top, leaf = layout.create_cell("baseband_top"), layout.create_cell("leaf")
leaf.shapes(metal).insert(db.Path([db.Point(0, 0), db.Point(1000, 0)], 140))
leaf.shapes(metal).insert(db.Box(0, 2000, 170, 2170))
leaf.shapes(metal).insert(db.Box(0, 2000, 170, 2170))
leaf.shapes(metal).insert(db.Polygon([db.Point(0, 3000), db.Point(500, 3000), db.Point(0, 3500)]))
text = db.Text()
text.string = "VPWR"
text.size = 100
text.trans = db.Trans(db.Trans.R90, 230, 2720)
leaf.shapes(label).insert(text)
top.insert(db.CellInstArray(leaf.cell_index(), db.Trans(0, 0)))
if len(sys.argv) > 2:
    top.shapes(metal).insert(db.Box(0, 0, 170, 170))
options = db.SaveLayoutOptions()
options.format = "GDS2"
options.gds2_no_timestamps = True
layout.write(sys.argv[1], options)
"""


def test_to_oasis_holds_the_layout_and_names_what_it_drops(tmp_path):
    if not shutil.which("uvx"):
        pytest.skip("uvx is not installed: the pinned KLayout environment is unavailable")
    python = report_check.klayout_python(KLT_PIN)
    build = tmp_path / "build.py"
    build.write_text(TINY_GDS)
    gds, other, oasis = (tmp_path / name for name in ("run.gds", "other.gds", "run.oas"))
    for path, extra in ((gds, []), (other, ["extra"])):
        result = subprocess.run([*python, str(build), str(path), *extra], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    result = subprocess.run([*python, str(FLOW_PNR / "to_oasis.py"), str(gds), str(oasis)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    record = json.loads(result.stdout)
    assert record["version"] == report_check.KLAYOUT_PIN == "0.30.14"
    assert (record["format"], record["tool"], record["dbu_um"]) == ("oasis", "klayout", 0.001)
    assert (record["top_cells"], record["cells"], record["instances"]) == (["baseband_top"], 2, 1)
    assert record["shapes"] == {"box": 1, "path": 1, "polygon": 1, "text": 1}
    assert (record["texts_without_size_or_orientation"], record["exact_repeats_collapsed"]) == (1, 1)
    assert record["source_sha256"] == hashlib.sha256(gds.read_bytes()).hexdigest()
    assert record["sha256"] == hashlib.sha256(oasis.read_bytes()).hexdigest()
    assert record["bytes"] == oasis.stat().st_size
    assert oasis.read_bytes()[:13] == b"%SEMI-OASIS\r\n"
    # The same GDS converts to the same bytes; the check reads a pair without writing.
    again = tmp_path / "again.oas"
    subprocess.run([*python, str(FLOW_PNR / "to_oasis.py"), str(gds), str(again)], check=True, capture_output=True)
    assert again.read_bytes() == oasis.read_bytes()
    check = subprocess.run([*python, str(FLOW_PNR / "to_oasis.py"), str(gds), str(oasis), "--check"],
                           capture_output=True, text=True)
    assert check.returncode == 0, check.stderr
    for source, reason in ((other, "cell baseband_top layer 68/20: shapes differ"),
                           (tmp_path / "missing.gds", "ERROR")):
        check = subprocess.run([*python, str(FLOW_PNR / "to_oasis.py"), str(source), str(oasis), "--check"],
                               capture_output=True, text=True)
        assert check.returncode != 0 and reason in check.stderr
    assert oasis.read_bytes() == again.read_bytes()


PLACEMENT_LAYOUT = """import sys
import klayout.db as db
layout = db.Layout()
layout.dbu = 0.001
top, leaf = layout.create_cell("baseband_top"), layout.create_cell("leaf")
leaf.shapes(layout.layer(68, 20)).insert(db.Box(0, 0, 10, 20))
variant = sys.argv[2]
columns = 2 if variant == "count" else 3
pitch = 150 if variant == "pitch" else 100
mag = 2.0 if variant == "magnification" else 1.0
angle = 30 if variant == "rotation" else 0
mirror = variant == "mirror"
if variant == "complex":
    mag, angle, mirror = 1.5, 30, True
if variant == "expanded":
    for col in range(columns):
        for row in range(2):
            top.insert(db.CellInstArray(leaf.cell_index(), db.Trans(col * pitch, row * 200)))
else:
    top.insert(db.CellInstArray(leaf.cell_index(), db.Trans(),
                                db.Vector(pitch, 0), db.Vector(0, 200), columns, 2))
top.insert(db.CellInstArray(leaf.cell_index(), db.ICplxTrans(mag, angle, mirror, 500, 0)))
layout.write(sys.argv[1])
"""


def test_to_oasis_compares_every_physical_placement(tmp_path):
    if not shutil.which("uvx"):
        pytest.skip("uvx is not installed: the pinned KLayout environment is unavailable")
    python = report_check.klayout_python(KLT_PIN)
    build = tmp_path / "placements.py"
    build.write_text(PLACEMENT_LAYOUT)
    gds, oasis = tmp_path / "run.gds", tmp_path / "run.oas"
    subprocess.run([*python, str(build), str(gds), "source"], check=True, capture_output=True)
    converter = [*python, str(FLOW_PNR / "to_oasis.py"), str(gds), str(oasis)]
    converted = subprocess.run(converter, capture_output=True, text=True)
    assert converted.returncode == 0, converted.stderr
    assert json.loads(converted.stdout)["instances"] == 7
    # Array encoding may change even when every physical placement is identical.
    for variant in ("expanded", "count", "pitch", "magnification", "rotation", "mirror"):
        subprocess.run([*python, str(build), str(oasis), variant], check=True, capture_output=True)
        checked = subprocess.run([*converter, "--check"], capture_output=True, text=True)
        if variant == "expanded":
            assert checked.returncode == 0, checked.stderr
        else:
            assert checked.returncode != 0 and "cell baseband_top: instances differ" in checked.stderr, variant
    # Complex placements themselves are supported when their transforms agree.
    subprocess.run([*python, str(build), str(gds), "complex"], check=True, capture_output=True)
    converted = subprocess.run(converter, capture_output=True, text=True)
    assert converted.returncode == 0, converted.stderr
    assert json.loads(converted.stdout)["instances"] == 7


def test_publication_failure_rolls_back(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stage = Path("stage")
    stage.mkdir()
    first, second = Path("first"), Path("second")
    first.write_bytes(b"previous")
    for path in (first, second):
        (stage / path).write_bytes(b"staged")
    replace = attest.os.replace

    def interrupted(src, dst):
        if src == stage / second:
            raise InterruptedError("interrupt after first replacement")
        replace(src, dst)

    monkeypatch.setattr(attest.os, "replace", interrupted)
    with pytest.raises(InterruptedError):
        attest.publish(stage, (first, second))
    assert first.read_bytes() == b"previous"
    assert not second.exists()
