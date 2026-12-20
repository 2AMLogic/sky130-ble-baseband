"""Validate, stage, grade and publish an STA run as item-5 evidence.

    flow/sta/publish.py KLT_PIN STEM                  a completed run: report, record, citation, verdict
    flow/sta/publish.py KLT_PIN STEM --failed NAME    a run klt did not complete: its error and engine logs
    flow/sta/publish.py KLT_PIN verdict               the verdict of record alone, from the tracked files

STEM names the request (`routed` for flow/sta/request.json, `estimate` for
flow/sta/estimate.json) and the scratch report flow/build/sta/STEM.json. A
completed run's report is validated by sta_check.py, copied to
manifests/reports/sta/STEM.json as klt wrote it, and recorded under
flow/sta/records/STEM/ with every corner's generated Tcl and OpenROAD
transcript. The block manifest then cites it under item 5, bound to the
artifact digest, and the verdict of record is regenerated in a staged tree
holding the tracked files and the new ones but not flow/build/, which is how
CI sees the repository: an artifact under flow/build/ cannot be re-hashed
there, so the record must not claim it was. A netlist estimate that closes
timing is refused; item 5 may rest only on the routed-DEF report. --failed
writes only the record of an incomplete run under flow/sta/records/NAME/.
"""

import fcntl
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "pnr")]
import attest  # noqa: E402
import sta_check  # noqa: E402

ROOT = sta_check.ROOT
SCRATCH = Path("flow/build/sta")
RECORDS = Path("flow/sta/records")
LOGS = Path("flow/sta/.klt/sta")
MANIFEST = Path("manifests/sky130-ble-baseband.json")
VERDICT = Path("manifests/sky130-ble-baseband.signoff.json")
OUTBOX = SCRATCH / "publish"
SCHEMA = "sky130-ble-baseband.sta.record/1"
_VIOLATED = re.compile(r"\(VIOLATED\)\s*$")


def _fail(message):
    sys.exit(f"ERROR: STA publication: {message}")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + "\n")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cited(report_path, report):
    doc = json.loads((ROOT / MANIFEST).read_text())
    citations = [c for c in doc["evidence"]["5"]
                 if not str(c.get("file", "")).startswith(sta_check.REPORTS.as_posix() + "/")]
    citations.append({"file": report_path, "content_hash": report["provenance"]["input"]["content_hash"]})
    doc["evidence"]["5"] = citations
    return json.dumps(doc, indent=2) + "\n"


def _tools(report):
    return {"klt": report["provenance"]["klt_version"], "klt_git_commit": report["provenance"].get("klt_git_commit"),
            "openroad": report["engine_version"], "pdk": report["provenance"]["pdk"]["version"]}


def _flow():
    """The flow that ran: the checkout's HEAD, whether it was clean, and the driver files' own digests."""
    git = lambda *args: subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()  # noqa: E731
    return {"head": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain")),
            "host": os.uname().nodename,
            "files": {name: _sha256(ROOT / name) for name in
                      ("flow/sta/run.sh", "flow/sta/publish.py", "flow/sta/sta_check.py", "flow/sta/liberties.py")}}


def execution_metadata(pin, openroad):
    """Snapshot the execution environment immediately before invoking klt."""
    return {
        "started_utc": _now(),
        "flow": _flow(),
        "tools": {"klt": pin.removeprefix("klayout-tools=="), "openroad": openroad,
                  "pdk": "open_pdks " + sta_check.PDK_REVISION},
    }


def _path(end, startpoint, endpoint):
    return f"{startpoint} -> {endpoint}" if startpoint else None


def publish(klt, stem):
    """Publish the completed run flow/build/sta/STEM.json."""
    request_path = sta_check.REQUESTS[stem]
    report_path = sta_check.REPORTS / f"{stem}.json"
    scratch_report = SCRATCH / f"{stem}.json"
    archive = SCRATCH / f"{stem}.completed"
    if not all((archive / name).is_file() for name in ("request.sha256", "report.sha256", "execution.json")):
        _fail(f"no completed {stem} run with retained report, sessions and execution metadata under {SCRATCH}; rerun STA")
    request_sha = (archive / "request.sha256").read_text().strip()
    report_sha = (archive / "report.sha256").read_text().strip()
    request_bytes = (ROOT / request_path).read_bytes()
    report_bytes = scratch_report.read_bytes()
    if request_sha != hashlib.sha256(request_bytes).hexdigest():
        _fail(f"{request_path} changed since the completed {stem} run")
    if report_sha != hashlib.sha256(report_bytes).hexdigest():
        _fail(f"{scratch_report} changed since the completed {stem} run")
    request = json.loads(request_bytes)
    report = sta_check.check(json.loads(report_bytes), request, sta_check.committed_liberties())
    sta_check.check_citable_timing(report, scratch_report)
    execution = json.loads((archive / "execution.json").read_text())
    tools = _tools(report)
    for name in ("klt", "openroad"):
        if tools[name] != execution["tools"][name]:
            _fail(f"{stem} report's {name} differs from the execution metadata")
    field = sta_check.source_of(request)
    source, _, _ = sta_check.SOURCES[field]
    outbox = OUTBOX.resolve()
    shutil.rmtree(outbox, ignore_errors=True)
    record_dir = outbox / RECORDS / stem
    corners = []
    for corner in report["corners"]:
        name = corner["corner"]
        log = corner.get("engine_log") or {}
        entry = {"corner": name, "timing_status": corner.get("timing_status"),
                 "worst_slack_ns": corner.get("worst_slack_ns"), "worst_hold_slack_ns": corner.get("worst_hold_slack_ns"),
                 "total_negative_slack_ns": corner.get("total_negative_slack_ns"),
                 "setup_violation_count": corner.get("setup_violation_count"),
                 "hold_violation_count": corner.get("hold_violation_count"),
                 "fmax_mhz": corner.get("fmax_mhz"), "clock_skew_ns": corner.get("clock_skew_ns"),
                 "estimated_power_mw": corner.get("estimated_power_mw"),
                 "liberty_sha256": corner["deck"]["content_hash"],
                 "worst_setup_path": _path(corner, (corner.get("worst_setup_path") or {}).get("startpoint"),
                                          (corner.get("worst_setup_path") or {}).get("endpoint")),
                 "worst_hold_path": _path(corner, (corner.get("worst_hold_path") or {}).get("startpoint"),
                                          (corner.get("worst_hold_path") or {}).get("endpoint"))}
        completeness = corner.get("constraint_completeness") or {}
        entry["constraint_completeness"] = completeness.get("status")
        entry["unconstrained_endpoints"] = (completeness.get("unconstrained_endpoints") or {}).get("count")
        entry["unclocked_registers"] = (completeness.get("unclocked_registers") or {}).get("count")
        files = {}
        for key, suffix in (("script_path", ".tcl"), ("stdout_path", ".stdout.log"), ("stderr_path", ".stderr.log")):
            location = (log.get(key) or {}).get("path")
            if not location:
                _fail(f"{name}: the report names no {key}")
            kept = record_dir / f"{name}{suffix}"
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_archived_log(archive, location), kept)
            files[key.removesuffix("_path")] = {"path": kept.relative_to(outbox).as_posix(), "sha256": _sha256(kept)}
        if log.get("script_sha256") and files["script"]["sha256"] != log["script_sha256"]:
            _fail(f"{name}: the generated Tcl on disk is not the one the report names")
        entry["engine_log"] = files
        entry["openroad_returncode"] = log.get("returncode")
        corners.append(entry)
    record = {
        "schema": SCHEMA,
        "published_utc": _now(),
        "started_utc": execution["started_utc"],
        "request": {"path": request_path.as_posix(), "sha256": request_sha},
        "report": {"path": report_path.as_posix(), "sha256": report_sha, "bytes": len(report_bytes)},
        "source": {"field": field, "path": source, "sha256": sta_check.receipt_digest(source),
                   "receipt": sta_check.RECEIPT.as_posix()},
        "tools": tools,
        "flow": execution["flow"],
        "liberties": sta_check.LIBERTIES.as_posix(),
        "geometry_source": report["geometry_source"],
        "clock_mode": report["clock_mode"],
        "clock_uncertainty": report["clock_uncertainty"],
        "parasitics": (report["corners"][0].get("power_basis") or {}).get("parasitics"),
        "spef_annotated": report.get("spef_path") is not None,
        "closes_timing": sta_check.closes_timing(report),
        "corners": corners,
    }
    _write_json(record_dir / "record.json", record)
    (outbox / report_path).parent.mkdir(parents=True, exist_ok=True)
    (outbox / report_path).write_bytes(report_bytes)
    (outbox / MANIFEST).parent.mkdir(parents=True, exist_ok=True)
    (outbox / MANIFEST).write_text(_cited(report_path.as_posix(), report))

    files = [report_path, MANIFEST, VERDICT, *sorted(p.relative_to(outbox) for p in record_dir.rglob("*") if p.is_file())]
    grade, code, stage = _stage_and_grade(klt, files, outbox)
    item5 = [item for item in grade["items"] if item["tier"] == "T1" and item["id"] == 5]
    graded = [c for c in (item5[0].get("citations_graded") or []) if c["citation"] == report_path.as_posix()]
    if len(item5) != 1 or len(graded) != 1:
        _fail("the regenerated verdict does not grade the STA citation under T1 item 5")
    attest.publish(stage, files)
    shutil.rmtree(stage, ignore_errors=True)
    print(f"published {report_path} and {RECORDS / stem}; "
          f"item 5 grades the STA citation {graded[0]['status']} ({graded[0]['reason']}); "
          f"verdict of record regenerated (klt signoff exit {code})")


def _stage_and_grade(klt, files, outbox):
    """Grade a staged tree of the tracked files plus FILES from OUTBOX (the working tree when
    OUTBOX is None) and none of flow/build/; return the grade, klt signoff's exit status and
    the stage, which attest.publish then installs."""
    SCRATCH.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="sta-publish-", dir=SCRATCH)).resolve()
    subprocess.run(["git", "init", "-q", str(stage)], check=True)
    tracked = subprocess.check_output(["git", "ls-files", "-z"])
    for entry in filter(None, tracked.split(b"\0")):
        path = Path(os.fsdecode(entry))
        if path in files or not (ROOT / path).exists():
            continue
        dest = stage / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / path, dest, follow_symlinks=False)
    for path in files:
        (stage / path).parent.mkdir(parents=True, exist_ok=True)
        source = (outbox / path) if outbox is not None and (outbox / path).exists() else ROOT / path
        if path != VERDICT and source.exists():  # the verdict is written by the grading run
            shutil.copy2(source, stage / path)
    manifest = json.loads((stage / MANIFEST).read_text())

    def cited(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "file" and isinstance(value, str):
                    yield value
                else:
                    yield from cited(value)
        elif isinstance(node, list):
            for value in node:
                yield from cited(value)

    untracked = sorted({path for path in cited(manifest.get("evidence")) if not (stage / path).exists()})
    if untracked:
        shutil.rmtree(stage, ignore_errors=True)
        _fail(f"the manifest cites files the index does not track: {untracked}; git add them first")
    subprocess.run(["bash", "flow/sta/run.sh", "check"], cwd=stage, check=True)
    with (stage / VERDICT).open("w") as output:
        result = subprocess.run([*klt, "signoff", "--manifest", str(MANIFEST), "--format", "json"],
                                cwd=stage, stdout=output, check=False)
    if result.returncode not in (0, 3):
        result.check_returncode()
    return json.loads((stage / VERDICT).read_text()), result.returncode, stage


def regenerate_verdict(klt):
    """Regenerate the verdict of record from the working tree's tracked files, without flow/build/."""
    grade, code, stage = _stage_and_grade(klt, [VERDICT], None)
    attest.publish(stage, [VERDICT])
    shutil.rmtree(stage, ignore_errors=True)
    met = [item["id"] for item in grade["items"] if item["tier"] == "T1" and item["status"] == "met"]
    print(f"verdict of record regenerated (klt signoff exit {code}); T1 items met: {met}")


def count_violation_rows(text):
    """Rows of the engine's `-violators` tables, split into well-formed and torn ones."""
    rows = [line for line in text.splitlines() if _VIOLATED.search(line)]
    well = [line for line in rows if len(line.split()) == 5]
    return {"total": len(rows), "well_formed": len(well), "malformed": len(rows) - len(well)}


def record_failure(stem, name):
    """Record a run klt did not complete: its error document and every corner session's transcript."""
    if not name or Path(name).name != name or name in (".", ".."):
        _fail("a failed record needs a directory name under flow/sta/records")
    destination = RECORDS / name
    if destination.exists():
        _fail(f"{destination} already exists")
    archive = SCRATCH / f"{stem}.failed"
    error_path = SCRATCH / f"{stem}.error.json"
    metadata_files = sorted(archive.glob("openroad-logs/*/invocation.json"))
    if (not metadata_files or not error_path.is_file() or not (archive / "execution.json").is_file()
            or (SCRATCH / f"{stem}.json").stat().st_size):
        _fail(f"no failed {stem} run with retained sessions and execution metadata under {SCRATCH}; rerun STA")
    request_path = sta_check.REQUESTS[stem]
    request_sha = (archive / "request.sha256").read_text().strip()
    if request_sha != _sha256(request_path):
        _fail(f"{request_path} changed since the failed {stem} run")
    execution = json.loads((archive / "execution.json").read_text())
    with tempfile.TemporaryDirectory(dir=RECORDS) as temp:
        out = Path(temp) / name
        out.mkdir()
        error = _copy_error(error_path.read_text(), out)
        sessions = [_copy_session(metadata, archive, out, destination) for metadata in metadata_files]
        _write_json(out / "attempt.json", {
            "schema": SCHEMA,
            "recorded_utc": _now(),
            "started_utc": execution["started_utc"],
            "outcome": "klt sta did not complete; no report was written",
            "request": {"path": request_path.as_posix(), "sha256": request_sha},
            "tools": execution["tools"],
            "flow": execution["flow"],
            "error_message": error.get("message"),
            "sessions": sessions,
        })
        out.rename(destination)
    print(f"recorded the failed {stem} run under {destination}")


def _copy_error(text, out):
    try:
        error = json.loads(text).get("error") or {}
        (out / "klt-error.json").write_text(json.dumps(error, indent=2) + "\n")
    except ValueError:
        # An uncaught exception in klt: a traceback on stderr, not an error document.
        error = {"message": text.strip().splitlines()[-1] if text.strip() else None}
        (out / "klt-traceback.txt").write_text(text)
    return error


def _archived_log(archive, location):
    relative = Path(location).relative_to(LOGS)
    if ".." in relative.parts:
        _fail(f"{location} names a path outside the engine logs")
    return archive / relative


def _copy_session(metadata, archive, out, destination):
    invocation = json.loads(metadata.read_text())
    corner = invocation["script_name"].removeprefix("sta_baseband_top__").removesuffix(".tcl")
    if corner not in sta_check.USED_CORNERS:
        _fail(f"unexpected corner in {metadata}: {corner}")
    session = {"corner": corner, "invocation_id": invocation["invocation_id"],
               "returncode": invocation.get("returncode")}
    for key, suffix in (("script", ".tcl"), ("stdout", ".stdout.log"), ("stderr", ".stderr.log")):
        source = _archived_log(archive, invocation[f"{key}_path"]["path"])
        kept = out / f"{corner}{suffix}"
        if key == "stdout":
            session["violator_rows"] = count_violation_rows(source.read_text())
        if key == "stdout" and source.stat().st_size > (1 << 18):
            kept = kept.with_suffix(".log.gz")
            with gzip.open(kept, "wb", compresslevel=9) as zipped:
                zipped.write(source.read_bytes())
        else:
            shutil.copy2(source, kept)
        entry = {"path": (destination / kept.name).as_posix(), "sha256": _sha256(kept)}
        if key != "script":
            entry["bytes"] = kept.stat().st_size
        session[key] = entry
    return session


if __name__ == "__main__":
    usage = "usage: publish.py KLT_PIN {routed|estimate} [--failed NAME] | publish.py KLT_PIN verdict"
    if len(sys.argv) not in (3, 5):
        sys.exit(usage)
    pin, stem, *rest = sys.argv[1:]
    if stem not in (*sta_check.REQUESTS, "verdict") or (rest and (stem == "verdict" or rest[0] != "--failed")):
        sys.exit(usage)
    try:
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with (SCRATCH / "publish.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if stem == "verdict":
                regenerate_verdict(["uvx", "--from", pin, "klt"])
            elif rest:
                record_failure(stem, rest[1])
            else:
                publish(["uvx", "--from", pin, "klt"], stem)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"ERROR: STA publication: {exc}")
