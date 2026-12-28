"""Stage the evidence as CI sees it and grade it with klt signoff.

The STA and LVS publishers share this step of a publication. Both copy the
index's working-tree bytes into a temporary Git tree, overlay the files about
to be installed, refuse a manifest citation the stage cannot show, run the
publisher's own checker there, and accept klt signoff exits 0 and 3 before
parsing the verdict. The stage holds the tracked files and the new ones but
not flow/build/, which is how CI sees the repository: an artifact under
flow/build/ cannot be re-hashed there. Each caller names its checker and any
inputs it alone stages, interprets the grade it gets back, and installs the
stage with attest.publish.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def citations(node):
    """Every `file` an evidence section cites, at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "file" and isinstance(value, str):
                yield value
            else:
                yield from citations(value)
    elif isinstance(node, list):
        for value in node:
            yield from citations(value)


def stage_and_grade(klt, files, outbox, *, root, scratch, manifest, verdict, check, fail, working_tree=()):
    """Grade a staged tree of the tracked files plus FILES from OUTBOX (the working tree when
    OUTBOX is None) and none of flow/build/; return the grade, klt signoff's exit status and
    the stage, which attest.publish then installs.

    CHECK is the publisher's checker, run from the stage before the grader. A citation the stage
    cannot show is refused through FAIL, which terminates the publication, before CHECK runs.
    WORKING_TREE names paths the stage takes from the working tree when the index does not hold
    them: a run recorded before its own driver is committed must still be checkable.
    """
    scratch.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f"{scratch.name}-publish-", dir=scratch)).resolve()
    subprocess.run(["git", "init", "-q", str(stage)], check=True)
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
    for entry in filter(None, tracked.split(b"\0")):
        path = Path(os.fsdecode(entry))
        if path in files or not (root / path).exists():
            continue
        dest = stage / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / path, dest, follow_symlinks=False)
    for path in files:
        (stage / path).parent.mkdir(parents=True, exist_ok=True)
        source = (outbox / path) if outbox is not None and (outbox / path).exists() else root / path
        if path != verdict and source.exists():  # the verdict is written by the grading run
            shutil.copy2(source, stage / path)
    for path in working_tree:
        if not (stage / path).exists() and (root / path).exists():
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / path, stage / path)
    document = json.loads((stage / manifest).read_text())
    missing = sorted({path for path in citations(document.get("evidence")) if not (stage / path).exists()})
    if missing:
        shutil.rmtree(stage, ignore_errors=True)
        fail(f"the manifest cites files the index does not track: {missing}; git add them first")
    subprocess.run(check, cwd=stage, check=True)
    with (stage / verdict).open("w") as output:
        result = subprocess.run([*klt, "signoff", "--manifest", manifest.as_posix(), "--format", "json"],
                                cwd=stage, stdout=output, check=False)
    if result.returncode not in (0, 3):
        result.check_returncode()
    return json.loads((stage / verdict).read_text()), result.returncode, stage
