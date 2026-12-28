"""Run OpenROAD and seal its inputs and outputs together for item-7 publication."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import check_post_layout as chk

SCRATCH = Path(chk.SDF).parent
EXPORT = SCRATCH / "sdf_export"
LOG = "sdf_export.log"
RECEIPT = EXPORT / "export.json"
SCRIPT = Path("flow/pnr/sdf_export.tcl")
SPEF = SCRATCH / "baseband_top.spef"


def entry(path):
    path = Path(path)
    return {"path": path.as_posix(), "sha256": chk.sha256(path), "bytes": path.stat().st_size}


def parse_export_log(text):
    """The STA basis and the read_spef driver counts from the transcript's marker blocks."""
    def block(name):
        m = re.search(rf"==={name}_BEGIN===\n(.*?)==={name}_END===", text, re.S)
        if not m:
            raise ValueError(f"the OpenROAD transcript has no {name} block")
        return m.group(1)

    kv = dict(line.split(" ", 1) for line in block("SDF_EXPORT_TIMING").splitlines() if " " in line)
    basis = {}
    for key in ("setup_worst_slack_ns", "hold_worst_slack_ns", "setup_tns_ns", "hold_tns_ns"):
        if key not in kv:
            raise ValueError(f"the OpenROAD transcript's timing block has no {key}")
        basis[key] = float(kv[key])
    for key in ("setup_violators", "hold_violators"):
        if key not in kv:
            raise ValueError(f"the OpenROAD transcript's timing block has no {key}")
        basis[key] = int(kv[key])
    annotation = block("SDF_EXPORT_ANNOTATION")
    counts = {}
    for key, label in (("unannotated_drivers", r"Found (\d+) unannotated drivers"),
                       ("partially_unannotated_drivers", r"Found (\d+) partially unannotated drivers")):
        m = re.search(label, annotation)
        if not m:
            raise ValueError(f"the OpenROAD transcript's annotation block has no {key}")
        counts[key] = int(m.group(1))
    return basis, counts


def export(openroad, pdk_root):
    """Called under the driver's scratch lock, after retrieving the receipt-bound route."""
    EXPORT.mkdir(parents=True, exist_ok=True)
    RECEIPT.unlink(missing_ok=True)
    pins = chk.flow_pins()
    pdk = chk.pdk_pins(pins)
    corner = pins["LIB_CORNER"]
    version = subprocess.check_output([openroad, "-version"], text=True).partition("\n")[0].strip()
    if version != pins["OPENROAD_VERSION"]:
        sys.exit(f"OpenROAD {version} differs from the flow/versions.mk pin")
    # Use the same validated PDK tree for the identity stamp and the Liberty.
    tree = pdk_root / pdk["variant"]
    libname = pdk["cell_library"]
    liberty = tree / "libs.ref" / libname / "lib" / f"{libname}__{corner}.lib"
    subprocess.run([sys.executable, "flow/pnr/pdk_check.py", tree, pdk["variant"], pdk["revision"]],
                   check=True)
    env = EXPORT / "sdf_export_env.tcl"
    env.write_text("".join(f"set ::SDF_EXPORT_{key} {{{value}}}\n" for key, value in (
        ("ODB", Path(chk.ODB).resolve()), ("LIB", liberty.absolute()), ("RULES", chk.RULES.resolve()),
        ("OUT", SCRATCH.resolve()), ("PERIOD", 31.25), ("CORNER", corner))))
    shutil.copyfile(SCRIPT, EXPORT / SCRIPT.name)
    driver = EXPORT / "sdf_export_run.tcl"
    driver.write_text(f"source {{{env.resolve()}}}\nsource {{{(EXPORT / SCRIPT.name).resolve()}}}\n")

    def inputs():
        return {"netlist": entry(chk.NETLIST), "odb": entry(chk.ODB),
                "cell_models": [entry(path) for path in chk.MODELS],
                "liberty": {"corner": corner, "file": liberty.name, "sha256": chk.sha256(liberty)},
                "rcx_rules": {"path": chk.RULES.as_posix(), "sha256": chk.sha256(chk.RULES)},
                "pdk": pdk}

    before = inputs()
    liberties = json.loads(chk.LIBERTIES.read_text())["liberties"]
    if liberties.get(corner) != "sha256:" + before["liberty"]["sha256"]:
        sys.exit(f"{liberty} differs from the {corner} Liberty in {chk.LIBERTIES}")
    scripts = {name: chk.sha256(EXPORT / name) for name in chk.EXPORT_SCRIPTS}
    sdf = Path(chk.SDF)
    for output in (sdf, SPEF):
        output.unlink(missing_ok=True)
    log = EXPORT / LOG
    with log.open("w") as transcript:
        status = subprocess.run([openroad, "-exit", "-no_splash", driver], stdout=transcript,
                                stderr=subprocess.STDOUT)
    if status.returncode:
        sys.exit(f"OpenROAD exited {status.returncode}. See {log} for the export transcript.")
    if any(not path.is_file() or path.stat().st_size == 0 for path in (sdf, SPEF)):
        sys.exit("OpenROAD wrote no SDF or SPEF")
    if inputs() != before or any(chk.sha256(EXPORT / n) != digest for n, digest in scripts.items()):
        sys.exit("SDF export inputs changed while OpenROAD was running")
    basis, counts = parse_export_log(log.read_text())
    receipt = {"inputs": before, "sdf_export": {
        "tool": "openroad", "version": version, "script": SCRIPT.as_posix(), "corner": corner,
        "clock_period_ns": 31.25, "setup_uncertainty_ns": 0.25, "propagated_clock": True,
        "extraction": "OpenRCX extract_parasitics (flow/pnr/rcx_patterns.rules) -> write_spef -> "
                      "read_spef -> write_sdf -divider . -include_typ",
        "sdf": chk.sdf_entry(sdf), "spef": entry(SPEF), "scripts": scripts,
        "sta_basis": basis, "parasitic_annotation": counts,
        "transcript": {"sha256": chk.sha256(log)}}}
    pending = RECEIPT.with_suffix(".tmp")
    pending.write_text(json.dumps(receipt, indent=2) + "\n")
    pending.replace(RECEIPT)
    print(f"SDF export recorded in {RECEIPT} (SDF sha256 {receipt['sdf_export']['sdf']['sha256']})")


if __name__ == "__main__":
    try:
        export(sys.argv[1], Path(sys.argv[2]))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"ERROR: SDF export failed: {exc}")
