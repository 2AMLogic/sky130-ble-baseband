"""Exercise the documented LVS batch handoff offline in a clean submitting checkout."""

import json
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LVS = ROOT / "flow/lvs"
ATTEMPT = LVS / "records/2026-12-27-heavylong-batch/attempt.json"


@pytest.fixture
def batch_checkout(tmp_path):
    repo = tmp_path / "baseband"
    driver = repo / "flow/lvs/run.sh"
    driver.parent.mkdir(parents=True)
    shutil.copy2(LVS / "collect-batch.sh", driver.parent)
    driver.write_text("""#!/bin/sh
set -e
case "$1" in
    inputs) mkdir -p flow/build/pnr/out && echo netlist > flow/build/pnr/out/baseband_top.v ;;
    record) cat "$2/elapsed_s" > published ;;
    *) exit 2 ;;
esac
""")
    driver.chmod(0o755)
    submitter = tmp_path / "2am/infra/aws/repo-script-submit.py"
    submitter.parent.mkdir(parents=True)
    return repo, submitter


def example_containing(command):
    blocks = re.findall(r"^```sh\n(.*?)^```$", (LVS / "README.md").read_text(), re.M | re.S)
    return next(block for block in blocks if command in block)


def test_submit_stages_tracked_source_and_receipt_input(batch_checkout):
    repo, submitter = batch_checkout
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "flow/lvs"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "fixture"], cwd=repo, check=True)
    submitter.write_text("""import sys
from pathlib import Path
Path("submitted").write_text(sys.argv[sys.argv.index("--tarball") + 1])
""")
    subprocess.run(["sh", "-c", example_containing("--tarball")], cwd=repo, check=True)
    with tarfile.open(repo / (repo / "submitted").read_text()) as archive:
        assert archive.extractfile("flow/lvs/run.sh").read() == (repo / "flow/lvs/run.sh").read_bytes()
        assert archive.extractfile("flow/build/pnr/out/baseband_top.v").read() == b"netlist\n"


@pytest.mark.parametrize("case", ["success", "collector_failed", "no_completed", "existing_completed"])
def test_collect_records_only_the_fresh_shard(batch_checkout, case):
    repo, submitter = batch_checkout
    batch = json.loads(ATTEMPT.read_text())["batch"]
    command = example_containing(batch["collect"])
    shard = repo / "shard/s00/files/flow/build/lvs"
    shard.mkdir(parents=True)
    (shard / "completed").mkdir()
    (shard / "completed/elapsed_s").write_text("fresh")
    local = repo / "flow/build/lvs/completed"
    if case in ("success", "collector_failed", "existing_completed"):
        local.mkdir(parents=True)
        (local / "elapsed_s").write_text("older local run")
    submitter.write_text("""import argparse
import shutil
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("--collect", required=True)
parser.add_argument("--out", type=Path, required=True)
args = parser.parse_args()
assert not any(args.out.iterdir())
shutil.copytree("shard", args.out, dirs_exist_ok=True)
(args.out / "group").write_text(args.collect)
raise SystemExit(int(Path("collect_exit").read_text()))
""")
    if case == "no_completed":
        # A failed attempt can download completed/ before reporting an error.
        # A retry for the same group must see only the second download.
        (repo / "collect_exit").write_text("1")
        assert subprocess.run(["sh", "-c", command], cwd=repo).returncode != 0
        assert not (repo / "published").exists()
        shutil.rmtree(shard / "completed")
    (repo / "collect_exit").write_text("1" if case == "collector_failed" else "0")
    result = subprocess.run(["sh", "-c", command], cwd=repo)
    downloads = list((repo / "flow/build/lvs-batch").glob(batch["group"] + ".*"))
    assert len(downloads) == (2 if case == "no_completed" else 1)
    assert all((path / "group").read_text() == batch["group"] for path in downloads)
    if case in ("success", "existing_completed"):
        # The local driver's directory is neither published nor touched.
        assert result.returncode == 0
        assert (repo / "published").read_text() == "fresh"
        assert not local.is_symlink()
        assert (local / "elapsed_s").read_text() == "older local run"
    else:
        assert result.returncode != 0
        assert not (repo / "published").exists()
        if case != "no_completed":
            assert (local / "elapsed_s").read_text() == "older local run"


def test_record_passes_the_selected_directory_to_the_publisher(batch_checkout):
    repo, _ = batch_checkout
    for name in ("flow/lvs/run.sh", "flow/pnr/run.sh", "flow/versions.mk"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, repo / name)
    (repo / "flow/lvs/publish.py").write_text("""import sys
from pathlib import Path
Path("arguments").write_text("\\n".join(sys.argv[3:]))
""")
    subprocess.run(["bash", "flow/lvs/run.sh", "record", "a download/completed"], cwd=repo, check=True)
    assert (repo / "arguments").read_text() == "publish\na download/completed"
