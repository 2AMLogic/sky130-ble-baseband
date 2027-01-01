"""Publish the post-layout runs as item-7 evidence (T1 item 7, issue #44).

    .venv/bin/python verification/fv/publish_post_layout.py

Called by `verification/fv/run_post_layout.sh record` after `run`. For every
post-layout request it reads the raw klt functional-verification report under
the current invocation under flow/build/post-layout/, validates it with
check_post_layout.py's rules, and copies its exact bytes to manifests/reports/post-layout/. Klt
includes the repository path and digest of the SDF in the report. The record
also binds the SDF export (inputs, digests, the OpenROAD transcript, the STA
basis of the same session) and the per-run conditions, and the block manifest's item-7
citation becomes the ten positive reports. Each run keeps its own export scripts, transcript, and
verified build and simulation logs. Regenerate the verdict of record with `flow/sta/run.sh verdict`.

With `record --attempt`, each zero-delay control's oracle_match compares its
bench and trace oracle with each annotated request for that test. Different
starting digests give "unmatched". Equal digests confirmed at completion give
"matched". Missing or unconfirmed identities give "unknown". The archive
retains the raw reports for all three outcomes.
"""

import fcntl
import gzip
import hashlib
import json
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "verification" / "fv"), str(ROOT / "flow" / "sta")]

import check_post_layout as chk  # noqa: E402
import scalar_netlist  # noqa: E402
from export_sdf import EXPORT, LOG, RECEIPT as EXPORT_RECEIPT, SCRATCH, SPEF  # noqa: E402
import suite  # noqa: E402

RECORDS = Path("flow/pnr/records")


def _fail(message):
    sys.exit(f"ERROR: post-layout publication: {message}")


def _sha(path):
    return chk.sha256(ROOT / path)


def export_record(stage, archive):
    # Use the receipt sealed by the OpenROAD invocation. The staged checker
    # compares it to the archive, route receipt, checkout pins and scratch bytes.
    for path in (EXPORT_RECEIPT, EXPORT / LOG, *(EXPORT / n for n in chk.EXPORT_SCRIPTS),
                 chk.NETLIST, chk.ODB, *chk.MODELS, chk.SDF, SPEF, chk.SIM_NETLIST, chk.DERIVATION):
        if not Path(path).is_file():
            _fail(f"missing {path}; regenerate the export with 'run_post_layout.sh sdf'")
    # The simulated netlist on disk is the recorded derivation of the routed one.
    if scalar_netlist.main(["check", chk.NETLIST, chk.SIM_NETLIST, chk.DERIVATION]):
        _fail(f"{chk.SIM_NETLIST} is not the recorded derivation; run 'run_post_layout.sh inputs'")
    problems = []
    receipt = chk.load(EXPORT_RECEIPT, problems, "the OpenROAD export receipt")
    if problems:
        _fail(problems[0])
    if not isinstance(receipt, dict) or not isinstance(receipt.get("sdf_export"), dict):
        _fail(f"invalid {EXPORT_RECEIPT}; regenerate the export with 'run_post_layout.sh sdf'")
    export = receipt["sdf_export"]
    if not isinstance(export.get("transcript"), dict):
        _fail(f"missing transcript digest in {EXPORT_RECEIPT}")
    bundle = stage / archive
    bundle.mkdir(parents=True)
    shutil.copyfile(EXPORT_RECEIPT, bundle / EXPORT_RECEIPT.name)
    log = EXPORT / LOG
    with log.open("rb") as src, gzip.open(bundle / f"{LOG}.gz", "wb") as dest:
        shutil.copyfileobj(src, dest)
    for name in chk.EXPORT_SCRIPTS:
        shutil.copyfile(EXPORT / name, bundle / name)
    export["transcript"]["path"] = (archive / f"{LOG}.gz").as_posix()
    shutil.copyfile(chk.DERIVATION, bundle / chk.DERIVATION_ARCHIVE)
    return {"archive": archive.as_posix(), "inputs": receipt.get("inputs"),
            "simulation_netlist": json.loads(Path(chk.DERIVATION).read_text()), "sdf_export": export}


def current_invocation(kind, record):
    """Select only outputs captured with the current export (or zero-delay sources)."""
    try:
        value = (SCRATCH / f"latest-{kind}").read_text().strip()
        directory = chk.invocation_path(value, kind)
        if directory is None:
            return None
        entries = chk.simulated_sources(record)
        expected = "".join(f"{entry['sha256']}  {entry['path']}\n" for entry in entries)
        if (directory / "sources.sha256").read_text() != expected:
            return None
        if (directory / "derivation.sha256").read_text().strip() != _sha(chk.DERIVATION):
            return None
        if kind == "run" and (
                (directory / "export.sha256").read_text().strip() != _sha(EXPORT_RECEIPT)
                or (directory / "sdf.sha256").read_text().strip() != record["sdf_export"]["sdf"]["sha256"]):
            return None
        return directory
    except (OSError, KeyError, TypeError):
        return None


def archive_run_logs(directory, name, bundle, problems):
    """Snapshot the logs for the offline check against the report's digests."""
    bundle.mkdir()
    errors = 0
    for filename in chk.LOG_FILES.values():
        log = directory / name / filename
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
    chk.record_problems(record, problems, stage)
    if problems:
        _fail("\n".join(problems))
    directory = current_invocation("run", record)
    if directory is None:
        _fail("no run invocation matches the current export and sources; run 'run_post_layout.sh run'")
    record["invocation"] = directory.as_posix()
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
            raw_path = directory / "reports" / f"{name}.json"
            try:
                raw_bytes = raw_path.read_bytes()
                report = json.loads(raw_bytes)
            except (OSError, ValueError) as e:
                problems.append(f"{raw_path}: unreadable ({e}); run 'run_post_layout.sh run' first")
                continue
            if not isinstance(report, dict):
                problems.append(f"{raw_path}: expected a functional-verification report object")
                continue
            captured = directory / "reports" / f"{name}.oracle"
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
            try:
                captured_request = (directory / "reports" / f"{name}.request.sha256").read_text().strip()
                exit_code = (directory / "reports" / f"{name}.rc").read_text().strip()
            except OSError:
                captured_request = exit_code = None
            if captured_request != _sha(request) or exit_code != ("0" if positive else "3"):
                problems.append(f"{raw_path}: missing completed run of the current request")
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
                **chk.annotation_summary(report["environment"]["sdf"], record["sdf_export"].get("sdf")),
                "vpi_errors": archive_run_logs(directory, name, stage / archive / name, problems),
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


def snapshot_bytes(path):
    """An optional artifact may disappear while its producer is still running."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


VPI_ERROR = re.compile(r"^VPI error: (.*)\n\tport1 = (\S+?), port1_has_index = \d+, port1_bit_index = \d+"
                       r"\n\tport2 = (\S+?), port2_has_index = \d+, port2_bit_index = \d+", re.M)


def vpi_diagnostics(text):
    """The unapplied-pin reports of one simulation transcript, by message and pin pair."""
    counts = {}
    for message, port1, port2 in VPI_ERROR.findall(text):
        key = (message.strip(), port1, port2)
        counts[key] = counts.get(key, 0) + 1
    return [{"message": message, "port1": port1, "port2": port2, "count": count}
            for (message, port1, port2), count in sorted(counts.items())]


def attempt_run(stage, bundle, directory, name, request, *, control=False):
    """Snapshot one started process, including stderr even if klt emitted no report."""
    entry = {"request": request.as_posix(), "status": "not_started"}
    if directory is None:
        return entry
    reports = directory / "reports"
    started = reports / f"{name}.request.sha256"
    if not started.is_file():
        return entry
    started_at = datetime.fromtimestamp(started.stat().st_mtime, timezone.utc)
    entry.update(status="incomplete", request_sha256=started.read_text().strip(),
                 started_at=started_at.isoformat(), observed_until=datetime.now(timezone.utc).isoformat())
    dest = stage / bundle
    dest.mkdir(parents=True, exist_ok=True)
    captured = snapshot_bytes(reports / f"{name}.request.json")
    if captured is not None:
        (dest / "request.json").write_bytes(captured)
        entry["request_snapshot"] = (bundle / "request.json").as_posix()
    exit_file = reports / f"{name}.rc"
    if exit_file.is_file():
        entry["exit_code"] = int(exit_file.read_text())
        entry["status"] = "tool_failed" if entry["exit_code"] else "finished_without_report"
        entry["finished_at"] = datetime.fromtimestamp(exit_file.stat().st_mtime, timezone.utc).isoformat()

    # Older completed annotated workers saved .oracle only after checking both
    # endpoints. Older controls never measured it. Never infer it from the checkout.
    confirmed = reports / f"{name}.oracle"
    verified = confirmed.read_text().strip() if "exit_code" in entry and confirmed.is_file() else None
    start = reports / f"{name}.oracle.start"
    digest = start.read_text().strip() if start.is_file() else verified
    entry.update(oracle_sha256=digest, oracle_verified=digest is not None and digest == verified)

    data = snapshot_bytes(reports / f"{name}.json")
    if data:
        (dest / "report.json").write_bytes(data)
        entry.update(raw_report=(bundle / "report.json").as_posix(),
                     raw_report_sha256=hashlib.sha256(data).hexdigest())
        try:
            raw = json.loads(data)
        except ValueError:
            raw = None
        if (isinstance(raw, dict) and isinstance(raw.get("tests"), list)
                and all(isinstance(test, dict) for test in raw["tests"])):
            env = raw.get("environment")
            if "exit_code" in entry:
                entry["status"] = "reported"
            entry.update(klt_status=raw.get("status"),
                         passed_count=raw.get("passed_count"), failed_count=raw.get("failed_count"),
                         skipped_count=raw.get("skipped_count"),
                         tests=[{k: t.get(k) for k in ("name", "status", "sim_time_ns", "real_time_s")}
                                for t in raw["tests"]],
                         environment_sdf=env.get("sdf") if isinstance(env, dict) else None)

    error = reports / (f"{name}.err" if control else f"{name}.error.json")
    data = snapshot_bytes(error)
    if data:
        (dest / "stderr").write_bytes(data)
        entry["diagnostic"] = {"path": (bundle / "stderr").as_posix(),
                               "sha256": hashlib.sha256(data).hexdigest()}
    output = directory / "out" / name if control else directory / name
    for filename in chk.LOG_FILES.values():
        log = output / filename
        data = snapshot_bytes(log)
        if data is not None:
            compressed = filename + ".gz"
            (dest / compressed).write_bytes(gzip.compress(data))
            entry[filename] = {"path": (bundle / compressed).as_posix(),
                               "sha256": hashlib.sha256(data).hexdigest()}
            if filename == "test_icarus.log":
                text = data.decode(errors="replace")
                entry.update(vpi_errors=data.count(b"VPI error:"),
                             vpi_diagnostics=vpi_diagnostics(text),
                             last_line=text.strip().splitlines()[-1][:160] if data.strip() else "")
    if not control:
        generated = {}
        # Each SDF pass klt ran, in order: the entry counts show what it set aside and what the
        # simulator was given (the safe and the deferred-bus-port files of klt_sdf_annotate.v).
        for filename in ("klt_sdf_interconnect_only.sdf", "klt_sdf_alias_dropped.sdf",
                         "klt_sdf_internal_bus_net_dropped.sdf", "klt_sdf_safe.sdf",
                         "klt_sdf_deferred_bus_ports.sdf", "klt_sdf_annotate.v", "klt_sdf_dut_wrapper.v"):
            path = output / filename
            data = snapshot_bytes(path)
            if data is not None:
                generated[filename] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                if path.suffix == ".sdf":
                    generated[filename]["interconnect"] = data.count(b"(INTERCONNECT ")
                if path.suffix == ".v":
                    (dest / filename).write_bytes(data)
                    generated[filename]["path"] = (bundle / filename).as_posix()
        if generated:
            entry["klt_generated"] = generated
    data = snapshot_bytes(reports / f"{name}.pilot.json")
    try:
        pilot = json.loads(data) if data else None
    except ValueError:
        pilot = None
    if isinstance(pilot, dict):
        (dest / "pilot.json").write_bytes(data)
        entry["pilot"] = {**pilot, "path": (bundle / "pilot.json").as_posix(),
                          "sha256": hashlib.sha256(data).hexdigest()}
    return entry


def oracle_match(control, run):
    """Compare the captured bench and oracle for this pair of workers."""
    control_digest = control.get("oracle_sha256")
    run_digest = run.get("oracle_sha256")
    if not control_digest or not run_digest:
        return "unknown"
    if control_digest != run_digest:
        return "unmatched"
    if control["oracle_verified"] and run["oracle_verified"]:
        return "matched"
    return "unknown"


def stage_attempt(stage, archive):
    """Preserve the current attempt even when the export has no positive wire delays."""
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
              "sdf_counts": _sdf_counts(), "runs": {}, "zero_delay_controls": []}
    problems = []
    chk.record_problems(record, problems, stage, allow_zero_delay=True)
    if problems:
        _fail("\n".join(problems))
    directory = current_invocation("run", record)
    record["invocation"] = directory.as_posix() if directory else None
    rows = suite.POST_LAYOUT + [dict(n, test=n["base"]) for n in suite.POST_LAYOUT_NEGATIVE]
    for row in rows:
        name = row["name"]
        entry = attempt_run(stage, archive / name, directory, name, chk.REQUESTS / f"{name}.json")
        entry.update(test=row["test"], negative=name.endswith(".negative"))
        record["runs"][name] = entry
    controls = current_invocation("control", record)
    record["control_invocation"] = controls.as_posix() if controls else None
    if controls is not None:
        for row in suite.POST_LAYOUT:
            name = row["name"]
            request = controls / "requests" / f"{name}.json"
            entry = attempt_run(stage, archive / "zero_delay" / name, controls, name, request, control=True)
            entry["test"] = name
            entry["oracle_match"] = {
                run_name: oracle_match(entry, run) for run_name, run in record["runs"].items()
                if run["test"] == name
            }
            record["zero_delay_controls"].append(entry)
    (stage / archive / "attempt.json").write_text(json.dumps(record, indent=2) + "\n")


def main(incomplete=False):
    SCRATCH.mkdir(parents=True, exist_ok=True)
    prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d-sdf-")
    with (
        (SCRATCH / "inputs.lock").open("a") as inputs_lock,
        (SCRATCH / "publish.lock").open("a") as lock,
        tempfile.TemporaryDirectory(prefix=prefix, dir=SCRATCH) as temp,
    ):
        fcntl.flock(inputs_lock, fcntl.LOCK_SH)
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
