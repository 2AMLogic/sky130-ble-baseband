"""Validate and publish a completed route as item-2 evidence."""

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import evidence_check
import report_check


def _interrupt(signum, _frame):
    raise InterruptedError(f"publication interrupted by signal {signum}")


def publish(stage, files):
    """Replace the verified files, rolling back if publication fails or is interrupted."""
    backup = stage / "previous"
    for path in files:
        if path.exists() or path.is_symlink():
            saved = backup / path
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, saved, follow_symlinks=False)
    try:
        for path in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage / path, path)
    except BaseException:
        # Complete rollback even if another termination signal arrives.
        handlers = {sig: signal.signal(sig, signal.SIG_IGN)
                    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
        try:
            for path in reversed(files):
                if (stage / path).exists():
                    continue  # This staged file has not been installed.
                saved = backup / path
                if saved.exists() or saved.is_symlink():
                    os.replace(saved, path)
                else:
                    path.unlink(missing_ok=True)
        finally:
            for sig, handler in handlers.items():
                signal.signal(sig, handler)
        raise


def attest(klt, route_digest, scratch, report_path, stream, envelope, manifest, verdict):
    scratch_report = scratch / "pnr.json"
    report = report_check.check(json.loads(scratch_report.read_text()), route_digest)
    gds = scratch / "out" / report_check.GDS
    if report_check.route_stream(report, gds) != report.get("gds_sha256"):
        report_check._fail("route stream differs from the digest recorded at route completion")
    # The GDS is the engine's 174 MB, too large for git: the committed stream
    # is the OASIS converted from it. A run routed before the driver converted
    # its stream has none yet.
    if "stream" not in report:
        report_check.convert_stream(report, gds)
        scratch_report.write_text(json.dumps(report, indent=2) + "\n")
    scratch_stream = gds.parent / report_check.OASIS
    if report["stream"]["path"] != scratch_stream.as_posix():
        report_check._fail(f"stream path {report['stream']['path']!r} does not name {scratch_stream}")
    report_check.check_stream(report, scratch_stream)

    files = (stream, report_path, envelope, manifest, verdict)
    with tempfile.TemporaryDirectory(prefix="attest-", dir=scratch) as directory:
        stage = Path(directory).resolve()
        # Grade from a staged repository with the final relative paths, using
        # the same working-tree inputs as the live manifest's other evidence.
        subprocess.run(["git", "init", "-q", str(stage)], check=True)
        tracked = subprocess.check_output(["git", "ls-files", "-z"]).split(b"\0")
        for entry in filter(None, tracked):
            path = Path(os.fsdecode(entry))
            if path in files:
                continue
            dest = stage / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest, follow_symlinks=False)
        for path in files:
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(scratch_report, stage / report_path)
        shutil.copy2(scratch_stream, stage / stream)
        staged_report = json.loads((stage / report_path).read_text())
        if staged_report != report:
            report_check._fail("route report changed during staging")
        report_check.check_stream(staged_report, stage / stream)

        claim = []
        if regenerated := os.environ.get("REGENERATED_HASH"):
            if not regenerated.startswith("sha256:"):
                regenerated = "sha256:" + regenerated
            claim = ["--generator", "flow/pnr/run.sh route", "--regenerated-hash", regenerated]
        subprocess.run([*klt, "signoff", "--attest", "2", "--input", str(stream),
                        *claim, "-o", str(envelope)], cwd=stage, check=True)
        bound = json.loads((stage / envelope).read_text())["provenance"]["input"]["content_hash"]
        doc = json.loads(manifest.read_text())
        doc["evidence"]["2"] = {"file": envelope.as_posix(), "content_hash": bound}
        (stage / manifest).write_text(json.dumps(doc, indent=2) + "\n")
        # Validate the staged envelope and manifest in the same CLI used by check.
        subprocess.run([sys.executable, str(Path(evidence_check.__file__).resolve()),
                        str(stream), str(envelope), str(manifest)], cwd=stage, check=True)
        with (stage / verdict).open("w") as output:
            result = subprocess.run([*klt, "signoff", "--manifest", str(manifest), "--format", "json"],
                                    cwd=stage, stdout=output)
        if result.returncode not in (0, 3):
            result.check_returncode()
        grade = json.loads((stage / verdict).read_text())
        item2 = [item for item in grade["items"] if item["tier"] == "T1" and item["id"] == 2]
        if len(item2) != 1 or item2[0]["status"] != "met":
            evidence_check._fail("regenerated verdict does not grade T1 item 2 met")
        publish(stage, files)
        print(f"verdict of record regenerated (klt signoff exit {result.returncode})")


if __name__ == "__main__":
    if len(sys.argv) != 9:
        sys.exit("usage: attest.py KLT_PIN ROUTE_DIGEST SCRATCH REPORT STREAM ENVELOPE MANIFEST VERDICT")
    # Signal handlers cover normal interruption during staging and publication.
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _interrupt)
    pin, digest, *paths = sys.argv[1:]
    scratch, *paths = map(Path, paths)
    try:
        with (scratch / "attest.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            attest(["uvx", "--from", pin, "klt"], digest, scratch, *paths)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"ERROR: item-2 publication: {exc}")
