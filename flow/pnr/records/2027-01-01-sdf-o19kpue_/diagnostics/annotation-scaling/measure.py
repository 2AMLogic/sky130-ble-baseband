"""Icarus $sdf_annotate time against the size of one flat scope (issue #44, PDK-free).

    python3 measure.py N [N ...]

For each N it writes a flat module of N buffers in a chain (the form of a
routed netlist: every cell an instance of the one top scope, escaped names),
an SDF with one INTERCONNECT entry per net, and a bench that either calls
$sdf_annotate or does not, compiles both with `iverilog -gspecify
-ginterconnect`, and prints the CPU time of `vvp` with and without the
annotation. The difference is the annotation: nothing is simulated.
"""

import resource
import subprocess
import sys
from pathlib import Path

CELLS = """`timescale 1ns/1ps
module repro_buf (output Y, input A);
  buf (Y, A);
  specify (A => Y) = (0.0, 0.0); endspecify
endmodule
"""


def write(n, root):
    root.mkdir(parents=True, exist_ok=True)
    wires = "".join(f" wire \\u/n{k} ;\n" for k in range(1, n))
    cells = "".join(f" repro_buf \\u/_{k}_  (.A({'a' if k == 0 else f'\\u/n{k} '}),\n"
                    f"    .Y({'y' if k == n - 1 else f'\\u/n{k + 1} '}));\n" for k in range(n))
    (root / "flat.v").write_text(f"module top (a,\n    y);\n input a;\n output y;\n\n{wires}\n{cells}endmodule\n")
    arcs = "".join(f"    (INTERCONNECT u\\/_{k}_.Y u\\/_{k + 1}_.A (0.001:0.001:0.001) (0.001:0.001:0.001))\n"
                   for k in range(n - 1))
    (root / "flat.sdf").write_text(
        "(DELAYFILE\n (SDFVERSION \"3.0\")\n (DIVIDER .)\n (TIMESCALE 1ns)\n (CELL\n  (CELLTYPE \"top\")\n"
        f"  (INSTANCE)\n  (DELAY\n   (ABSOLUTE\n{arcs}   )\n  )\n )\n)\n")
    (root / "cells.v").write_text(CELLS)
    for name, call in (("annotated", '$sdf_annotate("flat.sdf", dut);'), ("plain", "")):
        (root / f"{name}.v").write_text(
            "`timescale 1ns/1ps\nmodule tb;\n  reg a = 0;\n  wire y;\n  top dut (.a(a), .y(y));\n"
            f"  initial begin {call} $finish; end\nendmodule\n")


def cpu_seconds(command, cwd):
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    run = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=True)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    if "ERROR" in run.stdout + run.stderr or "VPI error" in run.stdout + run.stderr:
        sys.exit(f"annotation diagnostics at {cwd}:\n{(run.stdout + run.stderr)[:400]}")
    return after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime


def main(sizes):
    print("instances  interconnect_entries  vvp_plain_cpu_s  vvp_annotated_cpu_s  annotation_cpu_s  ms_per_entry")
    for n in sizes:
        root = Path(f"n{n}")
        write(n, root)
        seconds = {}
        for name in ("plain", "annotated"):
            subprocess.run(["iverilog", "-g2012", "-gspecify", "-ginterconnect", "-s", "tb", "-o",
                            f"{name}.vvp", f"{name}.v", "flat.v", "cells.v"], cwd=root, check=True)
            seconds[name] = cpu_seconds(["vvp", "-n", f"{name}.vvp"], root)
        annotation = seconds["annotated"] - seconds["plain"]
        print(f"{n:9d}  {n - 1:20d}  {seconds['plain']:15.2f}  {seconds['annotated']:19.2f}  "
              f"{annotation:16.2f}  {1000 * annotation / (n - 1):12.3f}", flush=True)


if __name__ == "__main__":
    main([int(arg) for arg in sys.argv[1:]])
