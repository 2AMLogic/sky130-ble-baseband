"""verification/fv/scalar_netlist.py: the post-layout simulation netlist (issue #44).

The derivation moves every pin on an internal vector bit to a scalar wire and
changes nothing else, and `compare` is the proof of that: each test below
edits a derived netlist the way a wrong derivation would and expects the
difference to be named. The last test runs the pinned Icarus on both shapes
with one INTERCONNECT entry, where it is the version flow/versions.mk pins.

The parser reads one statement at a time and keeps no list of the file's
tokens (issue #441). The delimiter tests hold it to what reading every
statement first refused, by the same message: a missing, repeated or stray
`module`, `endmodule` or `;`, and text after the module that is not a comment.
"""

import json
import re
import shutil
import subprocess
import sys
import tracemalloc
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fv"))
import scalar_netlist as sn  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ROUTED = r"""module top (a,
    out1,
    bus,
    q);
 input a;
 output out1;
 input [1:0] bus;
 output [1:0] q;

 wire _0_;
 wire [3:0] \u_host/ev ;
 wire [0:0] one;
 wire [7:0] plain;

 repro_nand3 \u_host/_6_  (.A(a),
    .B(bus[1]),
    .C(_0_),
    .Y(\u_host/ev [3]));
 repro_a21o \u_host/u_irq/_093_  (.A1(a),
    .A2(plain[7]),
    .B1(\u_host/ev [3]),
    .X(out1));
 repro_inv u3 (.A(one[0]),
    .Y(plain[7]));
 repro_inv u4 (.A(bus[0]),
    .Y(_0_));
 repro_inv u5 (.A(a),
    .Y());
 assign q[0] = _0_;
 assign q[1] = plain[7];
endmodule
"""


def _derived():
    text, bits = sn.derive(ROUTED)
    return text, bits


def test_every_pin_on_an_internal_vector_bit_moves_to_a_scalar_wire():
    text, bits = _derived()
    assert bits == [("u_host/ev", 3), ("one", 0), ("plain", 7)]
    assert ".Y(\\u_host/ev[3] ));" in text and ".B1(\\u_host/ev[3] )," in text
    assert ".A2(\\plain[7] )," in text and ".A(\\one[0] )," in text
    # Port bits and scalar wires are not internal vector bits.
    assert ".B(bus[1])," in text and ".C(_0_)," in text and "assign q[0] = _0_;" in text
    assert "assign q[1] = \\plain[7] ;" in text
    for vector, bit in bits:
        assert f" wire \\{vector}[{bit}] ;\n" in text
        assert f" assign \\{vector} [{bit}] = \\{vector}[{bit}] ;\n" in text
    problems, counts, digests = sn.compare(ROUTED, text)
    assert problems == []
    assert counts == {"instances": 5, "pins": 14, "internal_vectors": 3, "vector_bits_moved": 3,
                      "pins_moved": 5, "scalar_wires_added": 3, "alias_assigns_added": 3}
    assert digests["routed"] == digests["derived"]
    assert sn.derive(ROUTED)[0] == text


def test_a_netlist_without_internal_vector_pins_is_unchanged():
    routed = "module top (a);\n input a;\n\n wire n;\n\n inv u1 (.A(a),\n    .Y(n));\nendmodule\n"
    text, bits = sn.derive(routed)
    assert (text, bits) == (routed, [])
    assert sn.compare(routed, text)[0] == []


@pytest.mark.parametrize("old, new, reason", [
    (".B1(\\u_host/ev[3] ),", ".B1(\\plain[7] ),", "became"),                       # a pin on another net
    (".C(_0_),", ".C(a),", "became"),
    (".B1(\\u_host/ev[3] ),", ".B1(\\u_host/ev [3]),", "became"),                    # a pin left on the bit
    ("repro_a21o \\u_host/u_irq/_093_ ", "repro_nand3 \\u_host/u_irq/_093_ ", "instances"),
    ("repro_inv u4 (.A(bus[0]),\n    .Y(_0_));\n", "", "instances"),
    (".A1(a),", ".A2(a),", "pin names"),
    (" input [1:0] bus;", " input [2:0] bus;", "port declarations"),
    (" wire [7:0] plain;", " wire [6:0] plain;", "wire declaration"),
    (" assign \\one [0] = \\one[0] ;\n", "", "one alias per moved vector bit"),
    (" assign \\one [0] = \\one[0] ;", " assign \\one [0] = \\plain[7] ;", "one alias per moved vector bit"),
    (" assign q[0] = _0_;", " assign q[0] = a;", "assign of the routed netlist changed"),
    ("endmodule", " assign q[1] = _0_;\nendmodule", "one alias per moved vector bit"),
    (" wire \\one[0] ;", " wire \\one[0] ;\n wire extra;", "one scalar per moved vector bit"),
])
def test_any_other_difference_is_named(old, new, reason):
    text, _ = _derived()
    assert text.count(old) == 1
    problems, _, _ = sn.compare(ROUTED, text.replace(old, new))
    assert any(reason in problem for problem in problems), problems


@pytest.mark.parametrize("old, new", [
    (".A(a),\n    .Y()", ".A({a, a}),\n    .Y()"),                  # a concatenation
    (".A2(plain[7])", ".A2(plain[7:6])"),                           # a part select
    (".C(_0_)", ".C(1'b0)"),                                        # a constant
    (".A2(plain[7])", ".A2(plain)"),                                # a whole multi-bit vector on a pin
    (".A2(plain[7])", ".A2(plain[8])"),                             # a bit outside the vector
    (" wire _0_;", " wire _0_, _1_;"),                              # two names in one declaration
    ("endmodule\n", "endmodule\nmodule other (a);\n input a;\nendmodule\n"),
    (" wire _0_;", " wire _0_;\n wire \\plain[7] ;"),               # the scalar name is taken
])
def test_an_unsupported_netlist_is_refused_not_passed_through(old, new):
    assert ROUTED.count(old) == 1
    with pytest.raises(sn.NetlistError):
        sn.derive(ROUTED.replace(old, new))


def test_an_added_wire_that_is_not_scalar_is_refused():
    text, _ = _derived()
    with pytest.raises(sn.NetlistError):
        sn.compare(ROUTED, text.replace(" wire \\one[0] ;", " wire [1:0] \\one[0] ;"))


ONE_MODULE = "expected one module ... endmodule"
ONE_ONLY = "expected exactly one module"
WIRE = ROUTED.index("wire _0_;")
WIRE_END = WIRE + len("wire _0_;")


@pytest.mark.parametrize("old, new, message", [
    ("endmodule\n", "", ONE_MODULE),                                              # never closed
    ("module top (a,\n    out1,\n    bus,\n    q);\n", "", ONE_MODULE),            # never opened
    ("endmodule\n", "endmodule\nendmodule\n", ONE_ONLY),                          # closed twice
    (" input a;", "module top (a);\n input a;", ONE_ONLY),                        # opened twice
    ("endmodule\n", "endmodule\n wire late;\n", ONE_MODULE),                      # a statement after the end
    ("endmodule\n", "endmodule\n;\n", ONE_MODULE),
    ("module top", " wire early;\nmodule top", ONE_MODULE),                       # a statement before the header
    (" assign q[1] = plain[7];", " assign q[1] = plain[7]", f"unreadable text at byte {len(ROUTED) - 1}"),
    (" wire _0_;", " wire _0_", f"unsupported declaration at byte {WIRE}"),       # it runs into the next one
    (" wire _0_;", " wire _0_;;", f"expected an identifier at byte {WIRE_END}, found ';'"),
    ("endmodule\n", "endmodule\n@\n", f"unreadable text at byte {len(ROUTED)}: '@\\n'"),
    ("endmodule\n", "endmodule\ngarbage\n", f"unreadable text at byte {len(ROUTED) + 8}"),
    ("endmodule\n", "endmodule\n/* open\n", f"unreadable text at byte {len(ROUTED)}: '/* open\\n'"),
])
def test_a_missing_repeated_or_stray_delimiter_is_refused(old, new, message):
    assert ROUTED.count(old) == 1
    with pytest.raises(sn.NetlistError) as refusal:
        sn.derive(ROUTED.replace(old, new))
    assert str(refusal.value) == message


@pytest.mark.parametrize("before, after", [
    ("", "// trailing\n"),
    ("", "// trailing, and no newline"),
    ("", "/* a block\n comment */\n"),
    ("// generated\n/* by a tool */\n", "// trailing\n"),
])
def test_comments_around_the_module_are_read_and_kept(before, after):
    derived, bits = _derived()
    text, moved = sn.derive(before + ROUTED + after)
    assert (text, moved) == (before + derived + after, bits)
    assert sn.compare(before + ROUTED + after, text) == sn.compare(ROUTED, derived)
    assert sn.compare(ROUTED, text)[0] == []


@pytest.mark.parametrize("unsupported", [" wire _0_, _1_;", " wire [;"])      # the second is cut short
@pytest.mark.parametrize("tail, message", [
    ("@", "unreadable text at byte"),
    (" wire late;\n", ONE_MODULE),
    ("module other (a);\n input a;\nendmodule\n", ONE_ONLY),
])
def test_the_whole_text_is_read_before_a_statement_of_the_body_is_refused(unsupported, tail, message):
    """An unsupported statement is named only when the text is one readable module, as before #441."""
    with pytest.raises(sn.NetlistError, match=re.escape(message)):
        sn.parse(ROUTED.replace(" wire _0_;", unsupported) + tail)


@pytest.mark.parametrize("tail, message", [
    ("endmodule\n", ONE_ONLY),
    (" wire late;\n", ONE_MODULE),
    ("@\n", "unreadable text at byte"),
])
def test_text_after_the_derived_module_is_refused(tail, message):
    with pytest.raises(sn.NetlistError, match=re.escape(message)):
        sn.compare(ROUTED, _derived()[0] + tail)


def test_statements_are_read_one_at_a_time():
    text = "module top (a);\n input a;\n @"
    stream = sn.statements(text)
    assert [token[1] for token in next(stream)] == ["module", "top", "(", "a", ")", ";"]
    assert [token[1] for token in next(stream)] == ["input", "a", ";"]
    with pytest.raises(sn.NetlistError, match=f"unreadable text at byte {text.index('@')}"):
        next(stream)


def test_parse_does_not_hold_the_tokens_of_the_whole_file():
    """The peak of a parse is the parsed design and one statement, not the design and every token."""
    count = 2000
    cells = "".join(f" repro_inv \\u/_{k}_  (.A({'a' if k == 0 else f'v[{k}]'}),\n"
                    f"    .Y({'y' if k == count - 1 else f'v[{k + 1}]'}));\n" for k in range(count))
    text = f"module top (a,\n    y);\n input a;\n output y;\n\n wire [{count - 1}:1] v;\n\n{cells}endmodule\n"
    tracing = tracemalloc.is_tracing()
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        net = sn.parse(text)
        held, peak = (size - before for size in tracemalloc.get_traced_memory())
    finally:
        if not tracing:
            tracemalloc.stop()
    assert len(net["instances"]) == count
    # Holding every token beside the design made the peak several times what is kept.
    assert peak < 1.5 * held, (peak, held)


def test_a_statement_cut_short_is_refused_by_the_command(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("routed.v").write_text(ROUTED.replace(" wire _0_;", " wire [;"))
    assert sn.main(["derive", "routed.v", "derived.v", "record.json"]) == 1
    assert capsys.readouterr().err.startswith("ERROR: simulation netlist: ")
    assert not Path("derived.v").exists() and not Path("record.json").exists()


def test_check_refuses_a_changed_file_record_or_script(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("routed.v").write_text(ROUTED)
    paths = ["routed.v", "derived.v", "record.json"]
    assert sn.main(["derive", *paths]) == 0
    record = json.loads(Path("record.json").read_text())
    assert record["schema"] == sn.SCHEMA and record["counts"]["pins_moved"] == 5
    assert record["routed"]["sha256"] == sn.sha256("routed.v") != record["derived"]["sha256"]
    assert record["tool_sha256"] == sn.sha256(REPO / "verification/fv/scalar_netlist.py")
    assert sn.main(["check", *paths]) == 0
    capsys.readouterr()

    derived = Path("derived.v").read_text()
    Path("derived.v").write_text(derived.replace(".C(_0_),", ".C(a),"))
    assert sn.main(["check", *paths]) == 1
    assert "became" in capsys.readouterr().err
    # A comment changes no connection, but the file is no longer the recorded one.
    Path("derived.v").write_text(derived + "// edited\n")
    assert sn.main(["check", *paths]) == 1
    assert "does not describe these two files" in capsys.readouterr().err
    Path("derived.v").write_text(derived)
    Path("record.json").write_text(json.dumps({**record, "tool_sha256": "0" * 64}))
    assert sn.main(["check", *paths]) == 1
    assert "does not describe these two files and this script" in capsys.readouterr().err
    Path("record.json").unlink()
    assert sn.main(["check", *paths]) == 1
    assert "unreadable" in capsys.readouterr().err


def _pinned_icarus():
    pin = re.search(r"^ICARUS_VERSION *:= *(\S+)", (REPO / "flow/versions.mk").read_text(), re.M)[1]
    if not shutil.which("iverilog") or not shutil.which("vvp"):
        return False
    version = subprocess.run(["iverilog", "-V"], capture_output=True, text=True).stdout
    return re.search(r"version (\d[\d.]*)", version)[1] == pin


CELLS = """`timescale 1ns/1ps
module repro_nand3 (output Y, input A, B, C);
  assign Y = ~(A & B & C);
  specify (A => Y) = (0.0, 0.0); (B => Y) = (0.0, 0.0); (C => Y) = (0.0, 0.0); endspecify
endmodule
module repro_a21o (output X, input A1, A2, B1);
  assign X = (A1 & A2) | B1;
  specify (A1 => X) = (0.0, 0.0); (A2 => X) = (0.0, 0.0); (B1 => X) = (0.0, 0.0); endspecify
endmodule
module repro_inv (output Y, input A);
  assign Y = ~A;
  specify (A => Y) = (0.0, 0.0); endspecify
endmodule
"""
BENCH = r"""`timescale 1ns/1ps
module tb;
  reg a = 0;
  reg [1:0] bus = 2'b10;
  wire out1;
  wire [1:0] q;
  top dut (.a(a), .out1(out1), .bus(bus), .q(q));
  initial begin
    $sdf_annotate("one.sdf", dut);
    #5 a = 1;
    #0.004 $display("B1=%b ev3=%b", dut.\u_host/u_irq/_093_ .B1, dut.\u_host/ev [3]);
    #0.008 $display("B1=%b ev3=%b", dut.\u_host/u_irq/_093_ .B1, dut.\u_host/ev [3]);
    $finish;
  end
endmodule
"""
# The entry of the routed baseband_top that the 2026-12-21 pilot could not insert.
SDF = r"""(DELAYFILE
 (SDFVERSION "3.0")
 (DIVIDER .)
 (TIMESCALE 1ns)
 (CELL
  (CELLTYPE "top")
  (INSTANCE)
  (DELAY
   (ABSOLUTE
    (INTERCONNECT u_host\/_6_.Y u_host\/u_irq\/_093_.B1 (0.008:0.008:0.008) (0.008:0.008:0.008))
   )
  )
 )
)
"""


@pytest.mark.skipif(not _pinned_icarus(), reason="needs the Icarus Verilog of flow/versions.mk")
def test_pinned_icarus_applies_the_interconnect_delay_on_the_derived_netlist(tmp_path):
    for name, text in (("cells.v", CELLS), ("tb.v", BENCH), ("one.sdf", SDF), ("routed.v", ROUTED),
                       ("derived.v", _derived()[0])):
        (tmp_path / name).write_text(text)

    def simulate(netlist):
        subprocess.run(["iverilog", "-g2012", "-gspecify", "-ginterconnect", "-s", "tb", "-o",
                        f"{netlist}.vvp", "tb.v", f"{netlist}.v", "cells.v"], cwd=tmp_path, check=True)
        run = subprocess.run(["vvp", "-n", f"{netlist}.vvp"], cwd=tmp_path, capture_output=True,
                             text=True, check=True)
        return run.stdout + run.stderr

    # bus holds the other nand3 inputs high: a rises at 5 ns, the nand3 output falls with it
    # and the a21o input follows 8 ps later.
    derived = simulate("derived")
    assert "VPI error" not in derived and "SDF ERROR" not in derived and "SDF WARNING" not in derived
    assert re.findall(r"B1=(.) ev3=(.)", derived) == [("1", "0"), ("0", "0")]
    # On the routed shape the pinned Icarus rejects the entry and the delay is lost.
    routed = simulate("routed")
    assert "VPI error: Could not insert intermodpath!" in routed
    assert re.findall(r"B1=(.) ev3=(.)", routed) == [("0", "0"), ("0", "0")]
