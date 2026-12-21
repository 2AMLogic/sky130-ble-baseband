"""Validate, stage, grade and publish an LVS run as item-4 evidence.

    flow/lvs/publish.py KLT_PIN KLAYOUT_PIN execution REQUEST_SHA   the execution record, written before klt starts
    flow/lvs/publish.py KLT_PIN KLAYOUT_PIN publish                  a completed run: report, record, citation, verdict
    flow/lvs/publish.py KLT_PIN KLAYOUT_PIN verdict                  the verdict of record alone, from the tracked files

The driver captures `execution` before it invokes klt, and keeps a run whose
report passed lvs_check.py under flow/build/lvs/completed/. `publish` validates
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
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "pnr")]
import attest  # noqa: E402
import lvs_check  # noqa: E402

ROOT = lvs_check.ROOT
SCRATCH = Path("flow/build/lvs")
COMPLETED = SCRATCH / "completed"
OUTBOX = SCRATCH / "publish"
VERDICT = Path("manifests/sky130-ble-baseband.signoff.json")
SCHEMA = "sky130-ble-baseband.lvs.record/1"
#: The files `flow/lvs/run.sh check` executes or reads.
DRIVER = (Path("flow/lvs/run.sh"), Path("flow/lvs/lvs_check.py"), Path("flow/lvs/request.json"))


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


def _flow():
    """The flow that ran: the checkout's HEAD, whether it was clean, and the driver files' own digests."""
    git = lambda *args: subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()  # noqa: E731
    return {"head": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain")),
            "host": os.uname().nodename,
            "files": {name: _sha256(ROOT / name) for name in
                      ("flow/lvs/run.sh", "flow/lvs/publish.py", "flow/lvs/lvs_check.py")}}


def execution(klt, klayout, request_sha):
    """The execution record: captured before klt starts, so a report cannot be bound to a run it did not have."""
    return {
        "started_utc": _now(),
        "request_sha256": request_sha,
        "flow": _flow(),
        "tools": {"klt": klt.removeprefix("klayout-tools=="), "klayout": klayout,
                  "pdk": "open_pdks " + lvs_check.PDK_REVISION},
    }


def publish(klt):
    """Publish the completed run under flow/build/lvs/completed/."""
    if not all((COMPLETED / name).is_file()
               for name in ("execution.json", "baseband_top.json", "baseband_top.stderr.log", "elapsed_s")):
        _fail(f"no completed run under {COMPLETED}; rerun flow/lvs/run.sh lvs")
    execution_record = json.loads((COMPLETED / "execution.json").read_text())
    request_bytes = (ROOT / lvs_check.REQUEST).read_bytes()
    report_bytes = (COMPLETED / "baseband_top.json").read_bytes()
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
        "schema": SCHEMA,
        "published_utc": _now(),
        "started_utc": execution_record["started_utc"],
        "elapsed_s": int((COMPLETED / "elapsed_s").read_text().strip()),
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
        "progress": {"path": "baseband_top.stderr.log", "sha256": _sha256(COMPLETED / "baseband_top.stderr.log")},
    }
    outbox = OUTBOX.resolve()
    shutil.rmtree(outbox, ignore_errors=True)
    day = datetime.strptime(record["started_utc"], "%Y-%m-%dT%H:%M:%SZ").date().isoformat()
    record_dir = outbox / lvs_check.RECORDS / day
    _write_json(outbox / lvs_check.CURRENT, {"date": record_dir.name})
    _write_json(record_dir / "record.json", record)
    shutil.copy2(COMPLETED / "baseband_top.stderr.log", record_dir / "baseband_top.stderr.log")
    (outbox / lvs_check.REPORT).parent.mkdir(parents=True, exist_ok=True)
    (outbox / lvs_check.REPORT).write_bytes(report_bytes)
    (outbox / lvs_check.MANIFEST).write_text(_cited(report))

    files = [lvs_check.REPORT, lvs_check.MANIFEST, VERDICT, lvs_check.CURRENT,
             lvs_check.RECORDS / record_dir.name / "record.json",
             lvs_check.RECORDS / record_dir.name / "baseband_top.stderr.log"]
    grade, code, stage = _stage_and_grade(klt, files, outbox)
    item4 = [item for item in grade["items"] if item["tier"] == "T1" and item["id"] == 4]
    if len(item4) != 1 or item4[0]["status"] != "met":
        shutil.rmtree(stage, ignore_errors=True)
        _fail(f"the regenerated verdict does not grade T1 item 4 met: {item4[0].get('reason')!r}")
    attest.publish(stage, files)
    shutil.rmtree(stage, ignore_errors=True)
    print(f"published {lvs_check.REPORT} and {lvs_check.RECORDS / record_dir.name}; "
          f"T1 item 4 grades met; verdict of record regenerated (klt signoff exit {code})")


def _stage_and_grade(klt, files, outbox):
    """Grade a staged tree of the tracked files plus FILES from OUTBOX (the working tree when
    OUTBOX is None) and none of flow/build/; return the grade, klt signoff's exit status and
    the stage, which attest.publish then installs."""
    SCRATCH.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="lvs-publish-", dir=SCRATCH)).resolve()
    subprocess.run(["git", "init", "-q", str(stage)], check=True)
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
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
    # The checker the staged tree runs, from the working tree: a run recorded
    # before its own driver is committed must still be checkable.
    for path in DRIVER:
        if not (stage / path).exists() and (ROOT / path).exists():
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, stage / path)
    manifest = json.loads((stage / lvs_check.MANIFEST).read_text())
    untracked = sorted({path for path in _citations(manifest.get("evidence"))
                        if not (stage / path).exists()})
    if untracked:
        shutil.rmtree(stage, ignore_errors=True)
        _fail(f"the manifest cites files the index does not track: {untracked}; git add them first")
    subprocess.run(["bash", "flow/lvs/run.sh", "check"], cwd=stage, check=True)
    with (stage / VERDICT).open("w") as output:
        result = subprocess.run([*klt, "signoff", "--manifest", lvs_check.MANIFEST.as_posix(), "--format", "json"],
                                cwd=stage, stdout=output, check=False)
    if result.returncode not in (0, 3):
        result.check_returncode()
    return json.loads((stage / VERDICT).read_text()), result.returncode, stage


def _citations(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "file" and isinstance(value, str):
                yield value
            else:
                yield from _citations(value)
    elif isinstance(node, list):
        for value in node:
            yield from _citations(value)


def regenerate_verdict(klt):
    """Regenerate the verdict of record from the working tree's tracked files, without flow/build/."""
    grade, code, stage = _stage_and_grade(klt, [VERDICT], None)
    attest.publish(stage, [VERDICT])
    shutil.rmtree(stage, ignore_errors=True)
    met = [item["id"] for item in grade["items"] if item["tier"] == "T1" and item["status"] == "met"]
    print(f"verdict of record regenerated (klt signoff exit {code}); T1 items met: {met}")


if __name__ == "__main__":
    usage = ("usage: publish.py KLT_PIN KLAYOUT_PIN execution REQUEST_SHA | "
             "publish.py KLT_PIN KLAYOUT_PIN {publish|verdict}")
    args = sys.argv[1:]
    modes = {"execution": 4, "publish": 3, "verdict": 3}
    if len(args) not in modes.values() or args[2] not in modes or len(args) != modes[args[2]]:
        sys.exit(usage)
    pin, klayout, mode, *rest = args
    try:
        SCRATCH.mkdir(parents=True, exist_ok=True)
        if mode == "execution":
            # No lock: the driver holds it across its run and calls this first.
            print(json.dumps(execution(pin, klayout, rest[0]), indent=2))
        else:
            klt = ["uvx", "--from", pin, "--with", f"klayout=={klayout}", "klt"]
            with (SCRATCH / "publish.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                publish(klt) if mode == "publish" else regenerate_verdict(klt)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration,
            subprocess.CalledProcessError) as exc:
        sys.exit(f"ERROR: LVS publication: {exc}")
