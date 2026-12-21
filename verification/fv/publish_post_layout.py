"""Publish the post-layout runs as item-7 evidence (T1 item 7, issue #44).

    .venv/bin/python verification/fv/publish_post_layout.py

Called by `verification/fv/run_post_layout.sh record` after `run`. For every
post-layout request it reads the raw klt functional-verification report under
flow/build/post-layout/reports/, validates it with check_post_layout.py's
rules, and copies its exact bytes to manifests/reports/post-layout/. Klt
includes the repository path and digest of the SDF in the report. The record
also binds the SDF export (inputs, digests, the OpenROAD transcript, the STA
basis of the same session) and the per-run conditions, and the block manifest's item-7
citation becomes the ten positive reports. Each run keeps its own export scripts, transcript, and
verified build and simulation logs. Regenerate the verdict of record with `flow/sta/run.sh verdict`.
"""

import fcntl
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "verification" / "fv"), str(ROOT / "flow" / "sta")]

import check_post_layout as chk  # noqa: E402
import suite  # noqa: E402

SCRATCH = Path("flow/build/post-layout")
EXPORT = SCRATCH / "sdf_export"
RECORDS = Path("flow/pnr/records")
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


def export_record(stage, archive):
    log, env = EXPORT / LOG, EXPORT / "sdf_export_env.tcl"
    for name in (LOG, *chk.EXPORT_SCRIPTS):
        if not (EXPORT / name).is_file():
            _fail(f"missing {EXPORT / name}; regenerate the export with 'run_post_layout.sh sdf'")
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
    bundle = stage / archive
    bundle.mkdir(parents=True)
    with log.open("rb") as src, gzip.open(bundle / f"{LOG}.gz", "wb") as dest:
        shutil.copyfileobj(src, dest)
    scripts = {}
    for name in chk.EXPORT_SCRIPTS:
        shutil.copyfile(EXPORT / name, bundle / name)
        scripts[name] = chk.sha256(bundle / name)
    return {
        "archive": archive.as_posix(),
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
            "scripts": scripts,
            "transcript": {"path": (archive / f"{LOG}.gz").as_posix(),
                           "sha256": _sha(log)},
        },
    }


def archive_run_logs(name, bundle, problems):
    """Snapshot the logs for the offline check against the report's digests."""
    bundle.mkdir()
    errors = 0
    for filename in chk.LOG_FILES.values():
        log = SCRATCH / name / filename
        try:
            with log.open("rb") as src, gzip.open(bundle / (filename + ".gz"), "wb") as dst:
                for line in src:
                    dst.write(line)
                    errors += line.count(b"VPI error:")
        except OSError as e:
            problems.append(f"{log}: unreadable run log ({e})")
    return errors


def stage_evidence(stage, archive):
    problems = []
    oracle_files = chk.oracle_digests(ROOT)
    oracle = {"files": oracle_files, "sha256": chk.oracle_sha256(oracle_files)}
    record = {"schema": chk.SCHEMA, "issue": 44,
              "route_outputs_receipt": chk.RECEIPT.as_posix(), **export_record(stage, archive),
              "oracle": oracle,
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
    reports = stage / chk.REPORTS
    if chk.REPORTS.exists():
        shutil.copytree(chk.REPORTS, reports)
    else:
        reports.mkdir(parents=True)
    citations = []
    for bench in suite.POST_LAYOUT:
        test = bench["test"]
        entry = {}
        for kind, name, positive in (("positive", test, True), ("negative", f"{test}.negative", False)):
            if not positive and test not in chk.NEGATIVE_TESTS:
                continue
            raw_path = SCRATCH / "reports" / f"{name}.json"
            try:
                raw_bytes = raw_path.read_bytes()
                report = json.loads(raw_bytes)
            except (OSError, ValueError) as e:
                problems.append(f"{raw_path}: unreadable ({e}); run 'run_post_layout.sh run' first")
                continue
            if not isinstance(report, dict):
                problems.append(f"{raw_path}: expected a functional-verification report object")
                continue
            captured = SCRATCH / "reports" / f"{name}.oracle"
            try:
                run_oracle = captured.read_text().strip()
            except OSError:
                run_oracle = None
            if run_oracle != oracle["sha256"]:
                problems.append(f"{raw_path}: the run was not captured against the current bench, harness "
                                f"and oracle files ({captured} is {run_oracle!r}, they hash to "
                                f"{oracle['sha256']}); re-run 'run_post_layout.sh run'")
                continue
            request = chk.REQUESTS / f"{name}.json"
            expected = suite.post_layout_request(bench, {} if positive else {"TOP_NEGATIVE": "1"})
            if chk.load(request, problems, "the generated request") != expected:
                problems.append(f"{request}: differs from suite.post_layout_request")
                continue
            local = []
            chk.report_problems(raw_path, report, record, test, positive, local)
            if local:
                problems.extend(local)
                continue
            dest = chk.REPORTS / f"{name}.json"
            digest = hashlib.sha256(raw_bytes).hexdigest()
            (stage / dest).write_bytes(raw_bytes)
            if positive:
                citations.append({"file": dest.as_posix(), "content_hash": chk.input_content_hash(report),
                                  "report_hash": "sha256:" + digest})
            entry[kind] = {
                "request": request.as_posix(),
                "request_sha256": _sha(request),
                "report": dest.as_posix(),
                "report_sha256": digest,
                "raw_report_sha256": digest,
                "oracle_sha256": run_oracle,
                **chk.annotation_summary(report["environment"]["sdf"]),
                "vpi_errors": archive_run_logs(name, stage / archive / name, problems),
                "sim_time_ns": report["tests"][0].get("sim_time_ns"),
                "real_time_s": report["tests"][0].get("real_time_s"),
            }
        record["runs"][test] = entry
    if problems:
        for p in problems:
            print(f"ERROR: {p}", file=sys.stderr)
        sys.exit(1)
    (stage / chk.RECORD).write_text(json.dumps(record, indent=2) + "\n")
    manifest = json.loads((ROOT / chk.MANIFEST).read_text())
    manifest["evidence"]["7"] = citations
    (stage / chk.MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    problems, _ = chk.check_evidence(stage)
    if problems:
        _fail("\n".join(problems))


def stage_attempt(stage, archive):
    """Preserve an incomplete run with its export, annotation artifacts and zero-delay controls."""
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
            entry.update(test_log_sha256=_sha(log),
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
              "route_outputs_receipt": chk.RECEIPT.as_posix(), **export_record(stage, archive),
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
        (stage / archive / "zero_delay").mkdir(exist_ok=True)
        shutil.copy2(control, stage / archive / "zero_delay" / control.name)
        record["zero_delay_controls"].append({
            "path": (archive / "zero_delay" / control.name).as_posix(), "sha256": _sha(control),
            "status": raw.get("status"), "passed_count": raw.get("passed_count"),
            "failed_count": raw.get("failed_count"), "skipped_count": raw.get("skipped_count"),
            "environment_sdf": raw.get("environment", {}).get("sdf"),
            "tests": [{k: t.get(k) for k in ("name", "status", "sim_time_ns", "real_time_s")}
                      for t in raw.get("tests", [])]})
    for name in ("klt_sdf_annotate.v", "klt_sdf_dut_wrapper.v"):
        path = SCRATCH / tests[0] / name
        if path.is_file():
            shutil.copy2(path, stage / archive / name)
    (stage / archive / "attempt.json").write_text(json.dumps(record, indent=2) + "\n")
    problems = []
    chk.record_problems(record, problems, stage)
    if problems:
        _fail("\n".join(problems))


def main(incomplete=False):
    SCRATCH.mkdir(parents=True, exist_ok=True)
    prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d-sdf-")
    with (SCRATCH / "publish.lock").open("a") as lock, tempfile.TemporaryDirectory(
            prefix=prefix, dir=SCRATCH) as temp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stage = Path(temp)
        archive = RECORDS / stage.name
        if incomplete:
            stage_attempt(stage, archive)
        else:
            stage_evidence(stage, archive)
        # Install the immutable archive first and the citation last. Keep the
        # prior reports available for rollback if replacing the manifest fails.
        (stage / archive).rename(archive)
        if incomplete:
            print(f"Attempt recorded in {archive / 'attempt.json'}")
            return
        previous = stage / "previous-reports"
        installed = False
        try:
            chk.REPORTS.parent.mkdir(parents=True, exist_ok=True)
            if chk.REPORTS.exists():
                chk.REPORTS.rename(previous)
            (stage / chk.REPORTS).rename(chk.REPORTS)
            installed = True
            (stage / chk.MANIFEST).replace(chk.MANIFEST)
        except OSError:
            if installed:
                chk.REPORTS.rename(stage / chk.REPORTS)
            if previous.exists():
                previous.rename(chk.REPORTS)
            archive.rename(stage / archive)
            raise
    print(f"Item 7 evidence published under {chk.REPORTS}, with logs and export scripts in {archive}")
    print("Regenerate the verdict with 'flow/sta/run.sh verdict'.")


def _sdf_counts():
    text = (ROOT / chk.SDF).read_text()
    return {"iopath": text.count("(IOPATH"), "interconnect": text.count("(INTERCONNECT"),
            "timingcheck": text.count("(TIMINGCHECK"), "cells": len(re.findall(r"^\s*\(CELL\s*$", text, re.M))}


if __name__ == "__main__":
    if sys.argv[1:] == ["--attempt"]:
        main(incomplete=True)
    elif sys.argv[1:]:
        sys.exit("usage: publish_post_layout.py [--attempt]")
    else:
        main()
