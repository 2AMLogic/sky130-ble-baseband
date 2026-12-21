"""The bench table of the klt functional-verification suite (issue #202).

One row per run: what to build (an `rtl/baseband.f` block, through
`verification/rtl_sources.py`), which cocotb test module to run, the request
`parameters` / `env` the bench needs, and -- for the negative rows -- the
right-reason pattern and minimum match count shared with the Makefile's
negative-control targets. The request documents (`manifests/requests/fv/`) are
generated from this table by `make_requests.py`, the committed reports
(`manifests/reports/fv/`) are validated against it by `check_reports.py`, and
`run_suite.sh` regenerates them; this file is the one place the suite is
declared.

Run under the repo venv (`$(PYTHON)`): importing `run_mac` and `run_host`
pulls in `cocotb_run`, so the cycle-budget and host-configuration tables
stay defined once, in the runners the cold start already executes. The four
benches whose runners generate stimulus before the simulator starts
(le1m_tx, le1m_rx, oqpsk_tx/rx) run here through a thin wrapper module
(`bench_*.py` in this directory) that performs the same pre-step the
`run_*.py` script does and then re-exports the unmodified `@cocotb.test()`
suite; the benches themselves are not touched.
"""

import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERIFICATION = HERE.parent
ROOT = VERIFICATION.parent

sys.path[:0] = [str(VERIFICATION), str(VERIFICATION / "mac"),
               str(VERIFICATION / "host")]

from rtl_sources import (  # noqa: E402
    block_modules, block_sources, rtl_sources)
import run_host  # noqa: E402
import run_mac  # noqa: E402
from fv.check_post_layout import NEGATIVE_TESTS  # noqa: E402

REQUESTS_DIR = ROOT / "manifests" / "requests" / "fv"
REPORTS_DIR = ROOT / "manifests" / "reports" / "fv"

# One pinned cocotb seed for every request, so a committed report is
# reproducible from its request (the effective seed is echoed in the report's
# environment.random_seed either way).
RANDOM_SEED = 202

MAC_MODULES = block_modules("mac")


def _repo_rel(paths):
    return [str(Path(p).resolve().relative_to(ROOT)) for p in paths]


# The ratified host configurations (FIFO depth, clocks per microsecond) are
# declared once, in the cold-start host runner; each row is named after the
# runner's own d<depth>_c<clocks> build tag.
HOST_CONFIGS = [(f"host_d{cfg['FIFO_DEPTH']}_c{cfg['CLK_PER_US']}", cfg)
                for cfg in run_host.CONFIGS]

POSITIVE = [
    dict(
        name=name,
        hdl_toplevel="host_top",
        module="test_host",
        search_path=VERIFICATION / "host",
        sources=_repo_rel(block_sources("host")),
        parameters=cfg,
        env={"HOST_FIFO_DEPTH": str(cfg["FIFO_DEPTH"]),
             "HOST_CLK_PER_US": str(cfg["CLK_PER_US"])},
    )
    for name, cfg in HOST_CONFIGS
] + [
    dict(name="le1m_tx", hdl_toplevel="le1m_tx", module="bench_le1m_tx",
         search_path=HERE, sources=_repo_rel(block_sources("le1m_tx")),
         parameters={}, env={}),
    dict(name="le1m_rx", hdl_toplevel="le1m_rx", module="bench_le1m_rx",
         search_path=HERE, sources=_repo_rel(block_sources("le1m_rx")),
         parameters={}, env={}),
    dict(name="oqpsk_tx", hdl_toplevel="oqpsk_tx", module="bench_oqpsk_tx",
         search_path=HERE, sources=_repo_rel(block_sources("oqpsk_tx")),
         parameters={}, env={}),
    dict(name="oqpsk_rx", hdl_toplevel="oqpsk_rx", module="bench_oqpsk_rx",
         search_path=HERE, sources=_repo_rel(block_sources("oqpsk_rx")),
         parameters={}, env={}),
] + [
    dict(
        name=f"mac_{mod}_{mhz}mhz",
        hdl_toplevel=mod,
        module=f"test_{mod}",
        search_path=VERIFICATION / "mac",
        sources=_repo_rel(block_sources("mac")),
        parameters=run_mac.overrides(mhz)[mod],
        env={"MAC_CLK_MHZ": str(mhz)},
    )
    for mhz in (32, 16) for mod in MAC_MODULES
] + [
    dict(name="top", hdl_toplevel="baseband_top", module="test_top",
         search_path=VERIFICATION / "top", sources=_repo_rel(rtl_sources()),
         parameters={}, env={}),
    # spec/timing-and-area.md section 3 turnaround/latency bounds. LATENCY_JSON
    # is relative, so the measurements land in the run's own artifact
    # directory, never at an absolute host path inside the report.
    dict(name="top_latency", hdl_toplevel="baseband_top", module="test_latency",
         search_path=VERIFICATION / "top", sources=_repo_rel(rtl_sources()),
         parameters={}, env={"LATENCY_JSON": "latency.json"}),
]

_BY_NAME = {b["name"]: b for b in POSITIVE}

# One negative control per run of every group whose bench declares one, at the
# same granularity the Makefile's own negative targets use (host: both
# configurations; mac: every module at the 32 MHz target counts). Each group's
# `(env var, right-reason regex, min matches)` is declared once here and shared
# between `check_reports.py` (distinct matching failed test records) and the
# live Make targets (per-test failures for top, log matches for the other groups).
NEGATIVE_CRITERIA = {
    "host": ("HOST_NEGATIVE", r"expected=", 1),
    "le1m_tx": ("LE1M_TX_NEGATIVE", r"first mismatch.*field txdev.*expected=", 1),
    "le1m_rx": ("LE1M_RX_NEGATIVE", r"first mismatch.*expected=", 1),
    "oqpsk_tx": ("OQPSK_NEGATIVE", r"first mismatch.*expected=", 1),
    "oqpsk_rx": ("OQPSK_NEGATIVE", r"first mismatch.*expected=", 1),
    "mac": ("MAC_NEGATIVE", r"expected=", 1),
    "top": ("TOP_NEGATIVE", r"expected=", 10),
    "top_latency": ("LATENCY_NEGATIVE", r"expected=", 1),
}


def _negative_group(name):
    """Which negative-control group `name` belongs to."""
    if name in NEGATIVE_CRITERIA:
        return name
    for group in ("host", "mac"):
        if name.startswith(group + "_"):
            return group
    raise KeyError(name)


# The mac benches that read MAC_NEGATIVE (the cycle-budget tests); the other
# four mac modules declare no corruption variable, so they have no negative
# control to run -- the Makefile's own mac-test-negative fails through these
# same three.
_MAC_NEGATIVE_MODULES = ("mac_ack_ctrl", "mac_ackwait", "mac_le_resp")


def _has_negative(b):
    name = b["name"]
    if name.startswith("host") or name in ("le1m_rx", "le1m_tx", "oqpsk_tx",
                                           "oqpsk_rx", "top", "top_latency"):
        return True
    return any(name == f"mac_{m}_32mhz" for m in _MAC_NEGATIVE_MODULES)


def _negative_row(b):
    env_key, reason, min_matches = NEGATIVE_CRITERIA[_negative_group(b["name"])]
    return dict(name=f"{b['name']}.negative", base=b["name"],
                env={env_key: "1"}, reason=reason, min_matches=min_matches)


NEGATIVE = [_negative_row(b) for b in POSITIVE if _has_negative(b)]


def request(bench, extra_env=None):
    """The klt functional-verification request document of one row."""
    def from_requests(path):
        return Path(os.path.relpath(Path(path).resolve(), REQUESTS_DIR)).as_posix()

    req = {
        "schema": "klt.functional_verification.request/1",
        "engine": "icarus",
        "sources": [from_requests(s) for s in bench["sources"]],
        "hdl_toplevel": bench["hdl_toplevel"],
        "testbench": {
            "module": bench["module"],
            "search_path": from_requests(bench["search_path"]),
        },
        "options": {"timescale": ["1ns", "1ps"], "random_seed": RANDOM_SEED},
    }
    if bench["parameters"]:
        req["parameters"] = bench["parameters"]
    env = dict(bench["env"])
    env.update(extra_env or {})
    if env:
        req["env"] = env
    return req


# Post-layout (issue #44, T1 item 7): the integrated baseband_top bench
# re-run on the as-built gate-level netlist of the item-2 route (#39), with
# the PDK's timing-capable Verilog cell models and the SDF exported from the
# item-2 routed database, at the ratified 32 MHz clock. Everything under
# flow/build/ is scratch the driver (run_post_layout.sh) retrieves and
# regenerates: the netlist and the database come from the artifact store
# against the route-outputs receipt, the two model files are copies of the
# pinned PDK's, and the SDF is OpenROAD's write_sdf of the extracted
# detailed-route parasitics. The paths are written relative to the request
# directory, where klt functional-verification resolves them.
# Only the integrated top bench applies: the routed top has one fixed
# elaboration (baseband_top at 32 MHz, FIFO_DEPTH 288), so the per-block
# unit benches and the 16 MHz fallback counts of the pre-layout suite have
# no counterpart in it; the coverage mapping is in manifests/README.md.
# One request per test of the committed pre-layout `top` report, through
# bench_top_one.py: the 123k-cell netlist simulates at a few hundred clock
# cycles per second, so the ten tests run as ten processes, and every report
# holds one test, never a deselected or skipped entry.
POST_LAYOUT_REQUESTS_DIR = ROOT / "manifests" / "requests" / "post-layout"
POST_LAYOUT_REPORTS_DIR = ROOT / "manifests" / "reports" / "post-layout"
GL_NETLIST = "flow/build/pnr/out/baseband_top.v"
GL_MODELS = ["flow/build/post-layout/pdk/primitives.v",
             "flow/build/post-layout/pdk/sky130_fd_sc_hd.v"]
GL_SDF = "flow/build/post-layout/baseband_top.sdf"
# klt functional-verification's options.sdf: the typ member of the SDF
# triplets, net delays only (the record says why the IOPATH population is
# not annotated on the sky130 specify-branch models).
GL_SDF_CORNER = "typ"
GL_SDF_ENTRIES = "interconnect"
GL_ENV = {"TOP_GATE_LEVEL": "1", "TOP_CLK_NS": "31.25"}


def top_tests():
    """The cocotb tests of the integrated top bench, in file order. Read from
    the bench itself, not the committed pre-layout report: `run_suite.sh`
    opens that report for output before klt runs, so an interruption leaves it
    empty and an import-time parse would stop `make fv-requests` from
    repairing it. check_post_layout.py and the publisher still require the
    report to cover exactly these tests."""
    source = (ROOT / "verification" / "top" / "test_top.py").read_text()
    return re.findall(r"^@cocotb\.test\([^\n]*\)\n(?:@[^\n]*\n)*async def (\w+)", source, re.M)


POST_LAYOUT = [dict(name=test, hdl_toplevel="baseband_top",
                    module="bench_top_one", search_path=HERE, test=test,
                    env={"TOP_TEST": test})
               for test in top_tests()]
# The negative controls at gate level: one per PHY and direction (the LE and
# O-QPSK TX and RX traces), each a perturbed expected value that its test must
# reject. The pre-layout top.negative control perturbs all ten tests in one
# run; here each report holds one test.
POST_LAYOUT_NEGATIVE = [
    dict(name=f"{n}.negative", base=n, env={NEGATIVE_CRITERIA["top"][0]: "1"},
         reason=NEGATIVE_CRITERIA["top"][1], min_matches=1)
    for n in NEGATIVE_TESTS]


def _gl_paths(paths, relative_to):
    return [Path(os.path.relpath(Path(p).resolve(), relative_to)).as_posix() for p in paths]


def post_layout_request(bench, extra_env=None, relative_to=None):
    """The gate-level request of one post-layout row: the routed netlist,
    the PDK cell models, the SDF, and the one test the row names. Paths are
    relative to the post-layout request directory, where klt resolves them."""
    relative_to = POST_LAYOUT_REQUESTS_DIR if relative_to is None else relative_to
    env = dict(GL_ENV)
    env.update(bench["env"])
    env.update(extra_env or {})
    return {
        "schema": "klt.functional_verification.request/1",
        "engine": "icarus",
        "sources": _gl_paths([ROOT / GL_NETLIST, *(ROOT / m for m in GL_MODELS)], relative_to),
        "hdl_toplevel": bench["hdl_toplevel"],
        "testbench": {
            "module": bench["module"],
            "search_path": _gl_paths([bench["search_path"]], relative_to)[0],
        },
        "options": {
            "timescale": ["1ns", "1ps"],
            "random_seed": RANDOM_SEED,
            "sdf": {"file": _gl_paths([ROOT / GL_SDF], relative_to)[0], "corner": GL_SDF_CORNER,
                    "entries": GL_SDF_ENTRIES},
        },
        "env": env,
    }


def zero_delay_control_request(relative_to):
    """The control of the annotated run: the whole top bench on the same
    routed netlist and the same cell models, with no SDF. It separates the
    netlist's function and the gate-level harness from the annotation, and
    is not post-layout evidence (klt reports `environment.sdf: null`).
    Scratch only: the driver writes it under flow/build/."""
    top = _BY_NAME["top"]
    return {
        "schema": "klt.functional_verification.request/1",
        "engine": "icarus",
        "sources": _gl_paths([ROOT / GL_NETLIST, *(ROOT / m for m in GL_MODELS)], relative_to),
        "hdl_toplevel": "baseband_top",
        "testbench": {
            "module": top["module"],
            "search_path": _gl_paths([top["search_path"]], relative_to)[0],
        },
        "options": {"timescale": ["1ns", "1ps"], "random_seed": RANDOM_SEED},
        "env": dict(GL_ENV),
    }


def positive_by_name(name):
    return _BY_NAME[name]


def main(argv):
    if len(argv) == 2 and argv[0] == "--negative-criteria":
        group = argv[1]
        if group not in NEGATIVE_CRITERIA:
            print(f"ERROR: unknown negative control {group!r}", file=sys.stderr)
            return 2
        _, reason, min_matches = NEGATIVE_CRITERIA[group]
        print(f"{min_matches} {reason}")
        return 0
    print(f"usage: {Path(__file__).name} --negative-criteria <group>",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
