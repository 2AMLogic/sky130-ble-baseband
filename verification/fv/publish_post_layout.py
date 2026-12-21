"""Publish the post-layout runs as item-7 evidence (T1 item 7, issue #44).

    .venv/bin/python verification/fv/publish_post_layout.py

Called by `verification/fv/run_post_layout.sh record` after `run`. For every
post-layout request it reads the raw klt functional-verification report under
flow/build/post-layout/reports/, validates it with check_post_layout.py's
rules, and writes it to manifests/reports/post-layout/ with one change: klt
records `environment.sdf.file` as an absolute host path, and committed
evidence in this repo names no machine, so the field is rewritten to the
repo-relative path the request carries. Nothing else in the report is
touched; the record keeps the sha256 of the raw bytes klt wrote beside the
committed bytes, so the rewrite is auditable. The record also binds the SDF
export (inputs, digests, the OpenROAD transcript, the STA basis of the same
session) and the per-run conditions, and the block manifest's item-7
citation becomes the ten positive reports. The verdict of record is then
regenerated with `flow/sta/run.sh verdict`.
"""

import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "verification" / "fv"), str(ROOT / "flow" / "sta")]

import check_post_layout as chk  # noqa: E402
import suite  # noqa: E402

SCRATCH = Path("flow/build/post-layout")
EXPORT = SCRATCH / "sdf_export"
RECORDS = Path("flow/pnr/records/2026-12-20-sdf")
LOG = "sdf_export.log"


def _fail(message):
    sys.exit(f"ERROR: post-layout publication: {message}")


def _sha(path):
    return chk.sha256(ROOT / path)


def _entry(path):
    return {"path": Path(path).as_posix(), "sha256": _sha(path), "bytes": (ROOT / path).stat().st_size}


def _make(key):
    m = re.search(rf"^{key} *:= *(.*)$", (ROOT / "flow/versions.mk").read_text(), re.M)
    return m.group(1).strip()


def parse_export_log(text):
    """The STA basis and the read_spef driver counts from the transcript's marker blocks."""
    def block(name):
        m = re.search(rf"==={name}_BEGIN===\n(.*?)==={name}_END===", text, re.S)
        if not m:
            _fail(f"the OpenROAD transcript has no {name} block")
        return m.group(1)

    kv = dict(line.split(" ", 1) for line in block("SDF_EXPORT_TIMING").splitlines() if " " in line)
    basis = {}
    for key in ("setup_worst_slack_ns", "hold_worst_slack_ns", "setup_tns_ns", "hold_tns_ns"):
        if key not in kv:
            _fail(f"the OpenROAD transcript's timing block has no {key}")
        basis[key] = float(kv[key])
    for key in ("setup_violators", "hold_violators"):
        if key not in kv:
            _fail(f"the OpenROAD transcript's timing block has no {key}")
        basis[key] = int(kv[key])
    annotation = block("SDF_EXPORT_ANNOTATION")
    counts = {}
    for key, label in (("unannotated_drivers", r"Found (\d+) unannotated drivers"),
                       ("partially_unannotated_drivers", r"Found (\d+) partially unannotated drivers")):
        m = re.search(label, annotation)
        if not m:
            _fail(f"the OpenROAD transcript's annotation block has no {key}")
        counts[key] = int(m.group(1))
    return basis, counts


def export_record():
    log, env = EXPORT / LOG, EXPORT / "sdf_export_env.tcl"
    if not log.is_file() or not env.is_file():
        _fail(f"no SDF export under {EXPORT}; run 'run_post_layout.sh sdf' first")
    text = log.read_text()
    if "SDF_EXPORT_TIMING_END" not in text:
        _fail("the OpenROAD transcript is incomplete (no timing block)")
    values = dict(re.findall(r"^set ::SDF_EXPORT_(\w+) (.*)$", env.read_text(), re.M))
    lib = Path(values["LIB"])
    corner = _make("LIB_CORNER")
    if lib.name != f"{_make('STD_CELL_LIB')}__{corner}.lib":
        _fail(f"the export used {lib}, not the {corner} Liberty")
    liberties = json.loads((ROOT / chk.LIBERTIES).read_text())["liberties"]
    if liberties[corner] != "sha256:" + _sha(lib):
        _fail(f"the {corner} Liberty is not the one {chk.LIBERTIES} records")
    version = subprocess.run(["openroad", "-version"], capture_output=True, text=True,
                             check=True).stdout.splitlines()[0].split()[-1]
    if version != _make("OPENROAD_VERSION"):
        _fail(f"openroad {version} is not the flow/versions.mk pin")
    basis, counts = parse_export_log(text)
    RECORDS.mkdir(parents=True, exist_ok=True)
    with open(log, "rb") as f_in, gzip.open(RECORDS / f"{LOG}.gz", "wb", compresslevel=9) as f_out:
        shutil.copyfileobj(f_in, f_out)
    shutil.copy2(env, RECORDS / "sdf_export_env.tcl")
    shutil.copy2(EXPORT / "sdf_export_run.tcl", RECORDS / "sdf_export_run.tcl")
    return {
        "inputs": {
            "netlist": _entry(chk.NETLIST),
            "odb": _entry(chk.ODB),
            "cell_models": [_entry(p) for p in chk.MODELS],
            "liberty": {"corner": corner, "file": lib.name, "sha256": _sha(lib)},
            "rcx_rules": {"path": chk.RULES.as_posix(), "sha256": _sha(chk.RULES)},
            "pdk": {"family": _make("PDK_FAMILY"), "variant": _make("PDK_VARIANT"),
                    "revision": _make("PDK_REV"), "cell_library": _make("STD_CELL_LIB")},
        },
        "sdf_export": {
            "tool": "openroad",
            "version": version,
            "script": "flow/pnr/sdf_export.tcl",
            "extraction": "OpenRCX extract_parasitics (flow/pnr/rcx_patterns.rules) -> write_spef -> "
                          "read_spef -> write_sdf -divider . -include_typ",
            "corner": values["CORNER"],
            "clock_period_ns": float(values["PERIOD"]),
            "setup_uncertainty_ns": 0.25,
            "propagated_clock": True,
            "spef": _entry("flow/build/post-layout/baseband_top.spef"),
            "sdf": _entry(chk.SDF),
            "sta_basis": basis,
            "parasitic_annotation": counts,
            "transcript": {"path": (RECORDS / f"{LOG}.gz").as_posix(),
                           "sha256": hashlib.sha256(log.read_bytes()).hexdigest()},
        },
    }


def normalized(raw, problems, label):
    """The report with environment.sdf.file made repo-relative, or None if it is not klt's raw shape."""
    env = raw.get("environment") if isinstance(raw, dict) else None
    sdf = env.get("sdf") if isinstance(env, dict) else None
    if not isinstance(sdf, dict) or not isinstance(sdf.get("file"), str):
        problems.append(f"{label}: environment.sdf.file is missing; not an SDF-annotated report")
        return None
    if Path(sdf["file"]).resolve() != (ROOT / chk.SDF).resolve():
        problems.append(f"{label}: environment.sdf.file is {sdf['file']!r}, not the exported {chk.SDF}")
        return None
    report = json.loads(json.dumps(raw))
    report["environment"]["sdf"]["file"] = chk.SDF
    return report


def main():
    problems = []
    record = {"schema": chk.SCHEMA, "issue": 44,
              "route_outputs_receipt": chk.RECEIPT.as_posix(), **export_record(),
              "annotation": {
                  "corner": suite.GL_SDF_CORNER, "entries": suite.GL_SDF_ENTRIES,
                  "why": "klt functional-verification's supported population for a sky130 design: in "
                         "Icarus, annotating IOPATH module paths onto the specify-branch cell models "
                         "fails every test at any clock period (2AMLogic/klayout-tools#2364), so the "
                         "cells keep the models' own zero delay and the back-annotated timing is the "
                         "detailed-route net delay; each report counts the IOPATH entries it set aside "
                         "under environment.sdf.dropped.iopath_interconnect_only, and the full-delay "
                         "timing of the same OpenROAD session is sdf_export.sta_basis"},
              "runs": {}}
    tests = [t["name"] for t in json.loads((ROOT / chk.RTL_TOP).read_text())["tests"]]
    if tests != [b["test"] for b in suite.POST_LAYOUT]:
        _fail("the pre-layout top report and suite.POST_LAYOUT name different tests")
    chk.REPORTS.mkdir(parents=True, exist_ok=True)
    for neg in suite.POST_LAYOUT_NEGATIVE:
        base = next(b for b in suite.POST_LAYOUT if b["name"] == neg["base"])
        if suite.post_layout_request(base, neg["env"]) != suite.post_layout_request(base, {"TOP_NEGATIVE": "1"}):
            _fail(f"the negative control of {neg['base']} is not the positive request with TOP_NEGATIVE=1")
    for test in tests:
        entry = {}
        for kind, name, positive in (("positive", test, True), ("negative", f"{test}.negative", False)):
            raw_path = SCRATCH / "reports" / f"{name}.json"
            try:
                raw = json.loads(raw_path.read_text())
            except (OSError, ValueError) as e:
                problems.append(f"{raw_path}: unreadable ({e}); run 'run_post_layout.sh run' first")
                continue
            report = normalized(raw, problems, name)
            if report is None:
                continue
            local = []
            chk.report_problems(Path(chk.REPORTS / f"{name}.json"), report, record, test, positive, local)
            problems += [f"{name}: {m}" for m in local]
            dest = ROOT / chk.REPORTS / f"{name}.json"
            dest.write_text(json.dumps(report, indent=2) + "\n")
            test_log = SCRATCH / name / "test_icarus.log"
            sdf = report["environment"]["sdf"]
            entry[kind] = {
                "request": (chk.REQUESTS / f"{name}.json").as_posix(),
                "request_sha256": _sha(ROOT / chk.REQUESTS / f"{name}.json"),
                "report": dest.relative_to(ROOT).as_posix(),
                "report_sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
                "raw_report_sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
                "sdf_corner": sdf.get("corner"),
                "sdf_entries": sdf.get("entries"),
                "dropped": {k: v.get("count") for k, v in (sdf.get("dropped") or {}).items()
                            if isinstance(v, dict)},
                "vpi_errors": test_log.read_text().count("VPI error:") if test_log.is_file() else 0,
                "sim_time_ns": report["tests"][0].get("sim_time_ns"),
                "real_time_s": report["tests"][0].get("real_time_s"),
            }
        record["runs"][test] = entry
    if problems:
        for p in problems:
            print(f"ERROR: {p}", file=sys.stderr)
        sys.exit(1)
    (ROOT / chk.RECORD).write_text(json.dumps(record, indent=2) + "\n")
    manifest_path = ROOT / chk.MANIFEST
    manifest = json.loads(manifest_path.read_text())
    manifest["evidence"]["7"] = [{"file": (chk.REPORTS / f"{t}.json").as_posix(),
                                  "content_hash": "sha256:" + record["runs"][t]["positive"]["report_sha256"]}
                                 for t in tests]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    first = record["runs"][tests[0]]["positive"]
    print(f"post-layout evidence published: {len(tests)} reports and negative controls under "
          f"{chk.REPORTS}/, record {chk.RECORD}, item 7 cited; SDF dropped classes {first['dropped']}, "
          f"STA basis of the export session {record['sdf_export']['sta_basis']}")
    print("next: git add the reports, the record and flow/pnr/records, then 'flow/sta/run.sh verdict'")


def attempt():
    """Record an annotated-run attempt that did not produce the whole suite
    (flow/pnr/records/2026-12-20-sdf/attempt.json): the export record, the
    annotation mode, what klt generated, per request what finished -- a raw
    klt report when one was written, else `incomplete` with the test
    transcript's digest, its Icarus VPI error count and how long it had run
    -- and the zero-delay controls. Nothing is cited."""
    import time
    now = time.time()
    tests = [t["name"] for t in json.loads((ROOT / chk.RTL_TOP).read_text())["tests"]]
    rows = suite.POST_LAYOUT + [dict(n, test=n["base"]) for n in suite.POST_LAYOUT_NEGATIVE]
    runs = {}
    for row in rows:
        name = row["name"]
        raw_path = SCRATCH / "reports" / f"{name}.json"
        log = SCRATCH / name / "test_icarus.log"
        entry = {"request": (chk.REQUESTS / f"{name}.json").as_posix(),
                 "request_sha256": _sha(ROOT / chk.REQUESTS / f"{name}.json"),
                 "test": row["test"], "negative": name.endswith(".negative")}
        if raw_path.is_file():
            try:
                raw = json.loads(raw_path.read_text())
                entry.update(status="reported", klt_status=raw.get("status"),
                             tests=[{k: t.get(k) for k in ("name", "status", "sim_time_ns", "real_time_s")}
                                    for t in raw.get("tests", [])],
                             environment_sdf=raw.get("environment", {}).get("sdf"),
                             raw_report_sha256=_sha(raw_path))
            except (OSError, ValueError, AttributeError):
                entry["status"] = "incomplete"
        else:
            entry["status"] = "incomplete"
        if log.is_file():
            text = log.read_text()
            entry.update(test_log_sha256=hashlib.sha256(log.read_bytes()).hexdigest(),
                         vpi_errors=text.count("VPI error:"),
                         transcript_started=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(log.stat().st_ctime)),
                         observed_until=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                         seconds_since_last_transcript_write=round(now - log.stat().st_ctime),
                         last_line=text.strip().splitlines()[-1][:160] if text.strip() else "")
        runs[name] = entry
    generated = {}
    for name in ("klt_sdf_interconnect_only.sdf", "klt_sdf_safe.sdf", "klt_sdf_deferred_bus_ports.sdf",
                 "klt_sdf_annotate.v", "klt_sdf_dut_wrapper.v"):
        path = SCRATCH / tests[0] / name
        if path.is_file():
            generated[name] = {"bytes": path.stat().st_size, "sha256": _sha(path)}
    record = {"schema": chk.SCHEMA, "issue": 44, "outcome": "attempt",
              "route_outputs_receipt": chk.RECEIPT.as_posix(), **export_record(),
              "annotation": {
                  "corner": suite.GL_SDF_CORNER, "entries": suite.GL_SDF_ENTRIES,
                  "why": "klt functional-verification's supported population for a sky130 design: in "
                         "Icarus, annotating IOPATH module paths onto the specify-branch cell models "
                         "fails every test at any clock period (2AMLogic/klayout-tools#2364), so the "
                         "cells keep the models' own zero delay and the back-annotated timing is the "
                         "detailed-route net delay; the full-delay timing of the same OpenROAD session "
                         "is sdf_export.sta_basis"},
              "sdf_counts": _sdf_counts(), "klt_generated": generated, "runs": runs,
              "zero_delay_controls": []}
    controls = sorted((SCRATCH / "zero_delay" / "reports").glob("*.json")) \
        if (SCRATCH / "zero_delay" / "reports").is_dir() else []
    for control in controls:
        try:
            raw = json.loads(control.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict) or "tests" not in raw:
            continue
        RECORDS.mkdir(parents=True, exist_ok=True)
        (RECORDS / "zero_delay").mkdir(exist_ok=True)
        shutil.copy2(control, RECORDS / "zero_delay" / control.name)
        record["zero_delay_controls"].append({
            "path": (RECORDS / "zero_delay" / control.name).as_posix(), "sha256": _sha(control),
            "status": raw.get("status"), "passed_count": raw.get("passed_count"),
            "failed_count": raw.get("failed_count"), "skipped_count": raw.get("skipped_count"),
            "environment_sdf": raw.get("environment", {}).get("sdf"),
            "tests": [{k: t.get(k) for k in ("name", "status", "sim_time_ns", "real_time_s")}
                      for t in raw.get("tests", [])]})
    for name in ("klt_sdf_annotate.v", "klt_sdf_dut_wrapper.v"):
        path = SCRATCH / tests[0] / name
        if path.is_file():
            RECORDS.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, RECORDS / name)
    (ROOT / RECORDS / "attempt.json").write_text(json.dumps(record, indent=2) + "\n")
    done = sum(1 for r in runs.values() if r["status"] == "reported")
    passed = sum(1 for c in record["zero_delay_controls"] if c["status"] == "pass")
    print(f"attempt recorded in {RECORDS / 'attempt.json'}: {done} of {len(runs)} annotated runs "
          f"reported, {len(runs) - done} incomplete; {passed} of {len(record['zero_delay_controls'])} "
          f"zero-delay controls passed; nothing cited under item 7")


def _sdf_counts():
    text = (ROOT / chk.SDF).read_text()
    return {"iopath": text.count("(IOPATH"), "interconnect": text.count("(INTERCONNECT"),
            "timingcheck": text.count("(TIMINGCHECK"), "cells": len(re.findall(r"^\s*\(CELL", text, re.M))}


if __name__ == "__main__":
    if sys.argv[1:] == ["--attempt"]:
        attempt()
    elif sys.argv[1:]:
        sys.exit("usage: publish_post_layout.py [--attempt]")
    else:
        main()
