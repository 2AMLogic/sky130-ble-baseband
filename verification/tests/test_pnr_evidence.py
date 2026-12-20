"""Controls for the place-and-route evidence checkers under flow/pnr/.

`check_route_input.py` is driven on a tiny netlist pair built the way Yosys
leaves one: constants in `assign`s and on a cell input, a `signed` wire, and
after `hilomap` a tie cell per constant bit with new internal wires and
renamed connections. The positive control passes; each negative control
changes one thing a broken preparation could do and must be named by the
failure.

`report_check.py` is driven on a minimal `klt place-and-route` response: the
route-input digest, the two tool pins and the power grid are each wrong in
turn, and the compare step must ignore `engine_logs` but nothing else.
"""

import copy
import sys
from pathlib import Path

import pytest

FLOW_PNR = Path(__file__).resolve().parents[2] / "flow" / "pnr"
sys.path.insert(0, str(FLOW_PNR))
import check_route_input  # noqa: E402
import report_check  # noqa: E402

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
    paths = [tmp_path / name for name in ("item1.v", "route.v", "stat1.txt", "stat2.txt")]
    paths[0].write_text(item1)
    paths[1].write_text(route_input)
    paths[2].write_text(STAT.format(cells=3, area=20.0))
    paths[3].write_text(STAT.format(cells=6, area=31.26))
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
    ("    .HI(t0)", "    .HI(1'h1)", "tie cell pin HI"),
    ("    .HI(t0)", "    .LO(t0)", "connectivity differs"),
    ("  assign k = { w[1], t1 };", "  assign k = { w[1], 1'h0 };",
     "still connected without a tie cell"),
    ("  wire [1:0] w;", "  wire signed [1:0] w;", "`signed` qualifier"),
    ("  output [1:0] k;", "  input [1:0] k;", "port list differs"),
])
def test_route_input_drift_is_named(tmp_path, needle, replacement, reason):
    paths = _write(tmp_path, ROUTE_INPUT.replace(needle, replacement))
    with pytest.raises(SystemExit) as exc:
        check_route_input.main(*paths)
    assert reason in str(exc.value.code)


def test_a_tie_cell_driving_both_values_is_a_conflict(tmp_path):
    route_input = ROUTE_INPUT.replace("    .HI(t0)", "    .HI(t1)")
    with pytest.raises(SystemExit) as exc:
        check_route_input.main(*_write(tmp_path, route_input))
    assert "tie conflict" in str(exc.value.code)


DIGEST = "0" * 64
REPORT = {
    "status": "ok",
    "stage_reached": "route",
    "engine_version": report_check._pin(r"^OPENROAD_VERSION *:= *(\S+)", "flow/versions.mk"),
    "hdl_toplevel": "baseband_top",
    "power": {"pdn": True, "tapcell_master": "sky130_fd_sc_hd__tapvpwrvgnd_1", "placed": {}},
    "provenance": {
        "klt_version": report_check._pin(r"pip install klayout-tools==(\S+)",
                                         ".github/workflows/signoff.yml"),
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
    "engine_logs": [{"invocation_id": "one"}],
}


def test_report_binds_the_route_input_and_the_pins():
    report = copy.deepcopy(REPORT)
    assert report_check.check(report, DIGEST) is report


@pytest.mark.parametrize("mutate, reason", [
    (lambda r: r["provenance"]["input"].__setitem__("content_hash", "sha256:" + "9" * 64),
     "is not the route input's"),
    (lambda r: r["provenance"].__setitem__("klt_version", "0.8.0"), "not the signoff pin"),
    (lambda r: r.__setitem__("engine_version", "26Q3-0000-g000000000"),
     "not the flow/versions.mk pin"),
    (lambda r: r["power"].__setitem__("pdn", False), "no power grid"),
    (lambda r: r["power"].__setitem__("tapcell_master", None), "no power grid"),
    (lambda r: r.__setitem__("stage_reached", "cts"), "stage_reached is 'cts'"),
])
def test_report_failures_are_named(mutate, reason):
    report = copy.deepcopy(REPORT)
    mutate(report)
    with pytest.raises(SystemExit) as exc:
        report_check.check(report, DIGEST)
    assert reason in str(exc.value)


def test_compare_ignores_only_engine_logs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    stream = tmp_path / "layout.gds"
    fresh_gds = tmp_path / "run.gds"
    stream.write_bytes(b"stream bytes")
    fresh_gds.write_bytes(b"stream bytes")
    (tmp_path / "run.def").write_bytes(b"")
    (tmp_path / "run.v").write_bytes(b"")
    fresh = copy.deepcopy(REPORT)
    committed = copy.deepcopy(REPORT)
    committed["engine_logs"] = [{"invocation_id": "two"}]
    assert "reproduces the committed report" in report_check.compare(fresh, committed, stream)
    assert "41.7208" in report_check.summary(fresh)
    committed["wirelength_um"] = 1.0
    with pytest.raises(SystemExit) as exc:
        report_check.compare(fresh, committed, stream)
    assert "['wirelength_um']" in str(exc.value)
    committed["wirelength_um"] = fresh["wirelength_um"]
    stream.write_bytes(b"edited")
    with pytest.raises(SystemExit) as exc:
        report_check.compare(fresh, committed, stream)
    assert "is not the committed stream's" in str(exc.value)
