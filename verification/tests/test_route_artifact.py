"""The three signoff drivers' `inputs` entry points retrieve route outputs the same way.

Offline: each real driver runs in a scratch checkout with a synthetic
route-outputs receipt, a stub broker behind `uvx` and a stand-in PDK.
"""

import hashlib
import importlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = "flow/pnr/records/2026-12-20/attempt9-route-outputs-artifact.json"
OUT = "flow/build/pnr/out/baseband_top"
DRIVERS = {
    "flow/lvs/run.sh": [OUT + ".v"],
    "flow/sta/run.sh": [OUT + ".def", OUT + ".v"],
    "verification/fv/run_post_layout.sh": [OUT + ".v", OUT + "_route.odb"],
}
# The stub logs its arguments from `artifact` on, then writes what BROKER asks for.
UVX = """#!/bin/bash
set -eu
while [ "$1" != klt ]; do shift; done
shift
echo "$*" >> broker.log
[ "$BROKER" != fail ] || exit 1
out=$5
if [ "$BROKER" = bad ]; then echo wrong > "$out"; else printf '%s' "$out" > "$out"; fi
"""


def _versions():
    lines = (ROOT / "flow/versions.mk").read_text().splitlines()
    return {k.strip(): v.strip() for k, v in (line.split(":=", 1) for line in lines if ":=" in line)}


@pytest.fixture
def checkout(tmp_path):
    repo = tmp_path / "repo"
    skip = shutil.ignore_patterns("records", "__pycache__", ".klt", "build")
    shutil.copytree(ROOT / "flow", repo / "flow", ignore=skip)
    shutil.copytree(ROOT / "verification/fv", repo / "verification/fv", ignore=skip)
    # The artifacts here hold their own path, not a netlist, so a copy stands in for the
    # post-layout driver's derivation of the simulation netlist (test_scalar_netlist.py has that).
    (repo / "verification/fv/scalar_netlist.py").write_text(
        "import shutil, sys\nshutil.copyfile(sys.argv[2], sys.argv[3])\n")
    shutil.copy2(ROOT / "verification/tool_pins.py", repo / "verification")
    shutil.copy2(ROOT / "requirements.txt", repo)

    pins = _versions()
    variant = tmp_path / "pdk" / pins["PDK_VARIANT"]
    (variant / ".config").mkdir(parents=True)
    (variant / ".config/nodeinfo.json").write_text(json.dumps({"node": pins["PDK_VARIANT"]}))
    (variant / "SOURCES").write_text(f"open_pdks {pins['PDK_REV']}\n")
    cells = variant / "libs.ref" / pins["STD_CELL_LIB"]
    for name in ("verilog/primitives.v", "verilog/sky130_fd_sc_hd.v", f"lib/{pins['STD_CELL_LIB']}__{pins['LIB_CORNER']}.lib"):
        (cells / name).parent.mkdir(parents=True, exist_ok=True)
        (cells / name).write_text(name)

    uvx = tmp_path / "bin/uvx"
    uvx.parent.mkdir()
    uvx.write_text(UVX)
    uvx.chmod(0o755)
    return repo


def _sha(name):
    return hashlib.sha256(name.encode()).hexdigest()


def _inputs(repo, driver, names, broker="good"):
    """Run the driver's `inputs` against a receipt listing `names`; each artifact's bytes are its own path."""
    receipt = repo / RECEIPT
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps({"entries": [{"name": n, "sha256": _sha(n)} for n in names]}))
    env = dict(os.environ, BROKER=broker, PDK_ROOT=str(repo.parent / "pdk"),
               PATH=f"{repo.parent / 'bin'}{os.pathsep}{os.environ['PATH']}")
    done = subprocess.run(["bash", driver, "inputs"], cwd=repo, env=env, capture_output=True, text=True)
    log = repo / "broker.log"
    return done, log.read_text().splitlines() if log.exists() else []


def _get(name):
    return f"artifact get {RECEIPT}#{_sha(name)} -o {name} --force"


@pytest.mark.parametrize("driver", DRIVERS)
@pytest.mark.parametrize("on_disk", ["valid", "missing", "stale"])
def test_cache_hit_or_verified_fetch(checkout, driver, on_disk):
    names = DRIVERS[driver]
    if on_disk != "missing":
        for name in names:
            (checkout / name).parent.mkdir(parents=True, exist_ok=True)
            (checkout / name).write_text(name if on_disk == "valid" else "stale")
    done, calls = _inputs(checkout, driver, names)
    assert done.returncode == 0, done.stderr
    assert calls == ([] if on_disk == "valid" else [_get(n) for n in names])
    assert all((checkout / n).read_text() == n for n in names)


@pytest.mark.parametrize("driver", DRIVERS)
@pytest.mark.parametrize("broker,message", [("fail", "cannot fetch"), ("bad", "is not the bytes")])
def test_failed_or_mismatching_fetch_stops_the_driver(checkout, driver, broker, message):
    names = DRIVERS[driver]
    done, calls = _inputs(checkout, driver, names, broker)
    assert done.returncode != 0
    assert message in done.stderr
    assert calls == [_get(names[0])]


@pytest.mark.parametrize("driver", DRIVERS)
@pytest.mark.parametrize("count", [0, 2])
def test_receipt_must_name_the_artifact_once(checkout, driver, count):
    first, *rest = DRIVERS[driver]
    done, calls = _inputs(checkout, driver, [first] * count + rest)
    assert done.returncode != 0
    assert f"names {first} {count} times, expected once" in done.stderr
    assert calls == []


@pytest.mark.parametrize("flow", ["lvs", "sta"])
def test_execution_provenance_digests_shared_dependencies(monkeypatch, flow):
    publish = importlib.import_module(f"flow.{flow}.publish")
    # Publication tests may have imported it from, or pointed it at, a scratch checkout.
    monkeypatch.setattr(publish, "ROOT", ROOT)
    files = publish._flow(ROOT / "flow/declare_inputs.sh")["files"]
    for name in ("flow/pnr/evidence_io.py", "flow/route_artifact.sh", "verification/tool_pins.py"):
        assert files[name] == hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
