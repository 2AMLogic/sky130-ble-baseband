"""Validate, stage, grade and publish an LVS run as item-4 evidence.

    flow/lvs/publish.py KLT_PIN KLAYOUT_PIN execution REQUEST_SHA HELPER_SNAPSHOT
                                                                  the execution record, written before klt starts
    flow/lvs/publish.py KLT_PIN KLAYOUT_PIN publish [DIR]            a completed run: report, record, citation, verdict
    flow/lvs/publish.py KLT_PIN KLAYOUT_PIN verdict                  the verdict of record alone, from the tracked files

The driver captures `execution` before it invokes klt, and keeps a run whose
report passed lvs_check.py under flow/build/lvs/completed/. `publish` reads that
directory, or DIR for a run collected from elsewhere, and validates
that report again, copies it to manifests/reports/lvs/baseband_top.json as klt
wrote it, and records it under flow/lvs/records/DATE/ with its progress output.
The block manifest then cites it under item 4, bound to the stream's digest,
and the verdict of record is regenerated in a staged tree holding the tracked
files and the new ones but not flow/build/, which is how CI sees the
repository.
"""

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "pnr")]
import attest  # noqa: E402
import lvs_check  # noqa: E402
import signoff  # noqa: E402

ROOT = lvs_check.ROOT
SCRATCH = Path("flow/build/lvs")
COMPLETED = SCRATCH / "completed"
OUTBOX = SCRATCH / "publish"
VERDICT = Path("manifests/sky130-ble-baseband.signoff.json")
#: The files `flow/lvs/run.sh check` executes or reads.
DRIVER = (Path("flow/lvs/run.sh"), Path("flow/lvs/lvs_check.py"), Path("flow/lvs/request.json"),
          Path("verification/tool_pins.py"))


def _fail(message):
    sys.exit(f"ERROR: LVS publication: {message}")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + "\n")


def _cited(report):
    doc = json.loads((ROOT / lvs_check.MANIFEST).read_text())
    doc["evidence"]["4"] = {"file": lvs_check.REPORT.as_posix(),
                            "content_hash": "sha256:" + report["environment"]["layout_sha256"]}
    return json.dumps(doc, indent=2) + "\n"


def _tools(report):
    provenance = report["provenance"]
    return {"klt": provenance["klt_version"], "klt_git_commit": provenance.get("klt_git_commit"),
            "klayout": provenance["klayout_version"], "pdk": provenance["pdk"]["version"]}


def _flow(helper_snapshot):
    """The flow that ran: the checkout's HEAD, whether it was clean, and the driver files' own digests."""
    git = lambda *args: subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()  # noqa: E731
    files = {name: _sha256(ROOT / name) for name in
             ("flow/lvs/run.sh", "flow/lvs/publish.py", "flow/lvs/lvs_check.py",
              "flow/route_artifact.sh", "verification/tool_pins.py")}
    files["flow/declare_inputs.sh"] = _sha256(helper_snapshot)
    return {"head": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain")),
            "host": os.uname().nodename, "files": files}


def execution(klt, klayout, request_sha, helper_snapshot):
    """The execution record: captured before klt starts, so a report cannot be bound to a run it did not have."""
    return {
        "started_utc": _now(),
        "request_sha256": request_sha,
        "flow": _flow(helper_snapshot),
        "tools": {"klt": klt.removeprefix("klayout-tools=="), "klayout": klayout,
                  "pdk": "open_pdks " + lvs_check.PDK_REVISION},
    }


def publish(klt, completed=COMPLETED):
    """Publish the completed run under `completed`, which is only read."""
    if not all((completed / name).is_file()
               for name in ("execution.json", "baseband_top.json", lvs_check.PROGRESS_LOG, "elapsed_s")):
        _fail(f"no completed run under {completed}; rerun flow/lvs/run.sh lvs or collect the batch run again")
    execution_record = json.loads((completed / "execution.json").read_text())
    request_bytes = (ROOT / lvs_check.REQUEST).read_bytes()
    report_bytes = (completed / "baseband_top.json").read_bytes()
    if execution_record["request_sha256"] != hashlib.sha256(request_bytes).hexdigest():
        _fail(f"{lvs_check.REQUEST} changed since the completed run")
    report = lvs_check.check(json.loads(report_bytes), json.loads(request_bytes))
    tools = _tools(report)
    for name in ("klt", "klayout"):
        if tools[name] != execution_record["tools"][name]:
            _fail(f"the report's {name} differs from the execution record")
    if report["provenance"]["pdk"]["version"] != execution_record["tools"]["pdk"]:
        _fail("the report's PDK differs from the execution record")
    reference = next(entry for entry in json.loads((ROOT / lvs_check.RECEIPT).read_text())["entries"]
                     if entry["name"] == lvs_check.REFERENCE.as_posix())
    power = report["power_connectivity"]
    record = {
        "schema": lvs_check.RECORD_SCHEMA,
        "published_utc": _now(),
        "started_utc": execution_record["started_utc"],
        "elapsed_s": int((completed / "elapsed_s").read_text().strip()),
        "request": {"path": lvs_check.REQUEST.as_posix(),
                    "sha256": hashlib.sha256(request_bytes).hexdigest()},
        "report": {"path": lvs_check.REPORT.as_posix(), "sha256": hashlib.sha256(report_bytes).hexdigest(),
                   "bytes": len(report_bytes)},
        "layout": {"path": lvs_check.STREAM.as_posix(), "sha256": report["environment"]["layout_sha256"],
                   "bytes": (ROOT / lvs_check.STREAM).stat().st_size,
                   "bound_by": [lvs_check.ITEM2.as_posix(), lvs_check.PNR_REPORT.as_posix()]},
        "reference": {"path": lvs_check.REFERENCE.as_posix(), "sha256": report["environment"]["reference_sha256"],
                      "bytes": reference["size"], "producer": reference["producer"],
                      "receipt": lvs_check.RECEIPT.as_posix()},
        "tools": tools,
        "flow": execution_record["flow"],
        "layout_checkpoint_resumed": report["layout_checkpoint"]["resumed"],
        "verdict": {
            "status": report["status"],
            "power_connectivity": {"status": power["status"], "power_pins": power["power_pins"],
                                   "expected_nets": power["expected_nets"],
                                   "unchecked_expected_pins": power["unchecked_expected_pins"],
                                   "instance_count": power["instance_count"],
                                   "corroborated": power["power_pins_derivation"]["corroborated"]},
            "counts": report["counts"],
            "abstracted_instances": sum(cell["instance_count"] for cell in report["abstracted_cells"]),
            "abstracted_cell_types": len(report["abstracted_cells"]),
            "body_verification": report.get("body_verification"),
        },
        "warnings": lvs_check.warning_categories(report),
        "warning_counts": report["category_counts"],
        "progress": {"path": lvs_check.PROGRESS_LOG, "sha256": _sha256(completed / lvs_check.PROGRESS_LOG)},
    }
    outbox = OUTBOX.resolve()
    shutil.rmtree(outbox, ignore_errors=True)
    day = datetime.strptime(record["started_utc"], "%Y-%m-%dT%H:%M:%SZ").date().isoformat()
    record_dir = outbox / lvs_check.RECORDS / day
    _write_json(outbox / lvs_check.CURRENT, {"date": record_dir.name})
    _write_json(record_dir / "record.json", record)
    shutil.copy2(completed / lvs_check.PROGRESS_LOG, record_dir / lvs_check.PROGRESS_LOG)
    (outbox / lvs_check.REPORT).parent.mkdir(parents=True, exist_ok=True)
    (outbox / lvs_check.REPORT).write_bytes(report_bytes)
    (outbox / lvs_check.MANIFEST).write_text(_cited(report))

    files = [lvs_check.REPORT, lvs_check.MANIFEST, VERDICT, lvs_check.CURRENT,
             lvs_check.RECORDS / record_dir.name / "record.json",
             lvs_check.RECORDS / record_dir.name / lvs_check.PROGRESS_LOG]
    _, code = _grade_and_install(klt, files, outbox, require_met=True)
    print(f"published {lvs_check.REPORT} and {lvs_check.RECORDS / record_dir.name}; "
          f"T1 item 4 grades met; verdict of record regenerated (klt signoff exit {code})")


def _check_item4(grade, stage, *, require_met):
    items = [item for item in grade["items"] if item["tier"] == "T1" and item["id"] == 4]
    if len(items) != 1:
        _fail(f"expected one T1 item 4 in the regenerated verdict (found {len(items)})")
    item = items[0]
    if item["status"] != "met":
        if require_met:
            _fail(f"expected T1 item 4 to grade met (status={item['status']!r}, reason={item.get('reason')!r})")
        return

    # The staged checker already bound the manifest citation to the report and stream.
    expected = json.loads((stage / lvs_check.MANIFEST).read_text())["evidence"]["4"]
    citation = item.get("citation")
    if (not isinstance(citation, dict) or citation.get("input_verified") is not True
            or citation.get("file") != expected["file"] or citation.get("content_hash") != expected["content_hash"]):
        _fail(f"expected met T1 item 4 to cite {expected['file']} with digest {expected['content_hash']} "
              f"and input_verified: true (citation={citation!r})")


def _grade_and_install(klt, files, outbox, *, require_met):
    grade, code, stage = signoff.stage_and_grade(
        klt, files, outbox, root=ROOT, scratch=SCRATCH, manifest=lvs_check.MANIFEST,
        verdict=VERDICT, check=["bash", "flow/lvs/run.sh", "check"], working_tree=DRIVER, fail=_fail)
    try:
        _check_item4(grade, stage, require_met=require_met)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    attest.publish(stage, files)
    shutil.rmtree(stage, ignore_errors=True)
    return grade, code


def regenerate_verdict(klt):
    """Regenerate the verdict of record from the working tree's tracked files, without flow/build/."""
    grade, code = _grade_and_install(klt, [VERDICT], None, require_met=False)
    met = [item["id"] for item in grade["items"] if item["tier"] == "T1" and item["status"] == "met"]
    print(f"verdict of record regenerated (klt signoff exit {code}); T1 items met: {met}")


if __name__ == "__main__":
    usage = ("usage: publish.py KLT_PIN KLAYOUT_PIN execution REQUEST_SHA HELPER_SNAPSHOT | "
             "publish.py KLT_PIN KLAYOUT_PIN {publish [DIR]|verdict}")
    args = sys.argv[1:]
    modes = {"execution": 5, "publish": 3, "verdict": 3}
    # publish alone takes one optional argument.
    if len(args) < 3 or args[2] not in modes or not (
            len(args) == modes[args[2]] or (args[2] == "publish" and len(args) == 4)):
        sys.exit(usage)
    pin, klayout, mode, *rest = args
    try:
        SCRATCH.mkdir(parents=True, exist_ok=True)
        if mode == "execution":
            # No lock: the driver holds it across its run and calls this first.
            print(json.dumps(execution(pin, klayout, *rest), indent=2))
        else:
            klt = ["uvx", "--from", pin, "--with", f"klayout=={klayout}", "klt"]
            with (SCRATCH / "publish.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                publish(klt, *map(Path, rest)) if mode == "publish" else regenerate_verdict(klt)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration,
            subprocess.CalledProcessError) as exc:
        sys.exit(f"ERROR: LVS publication: {exc}")
