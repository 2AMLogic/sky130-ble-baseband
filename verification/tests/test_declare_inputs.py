"""The LVS, STA and post-layout drivers name their git-ignored inputs for a run only.

klt 0.10.15 reports an ignored input as external with no path
(2AMLogic/klayout-tools#9460), so each driver adds an intent-to-add entry to a
private copy of the index. The checkout's own index must be left alone, and one
run ending must not undeclare the inputs of another.
"""

import re
import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _function(driver):
    found = re.search(r"^declare_inputs\(\) \{\n.*?^\}\n", (ROOT / driver).read_text(), re.M | re.S)
    assert found, f"{driver} defines no declare_inputs"
    return found[0]


DRIVERS = ["flow/lvs/run.sh", "flow/sta/run.sh"]
NAMED = "if git check-ignore -q scratch/in.v; then echo ignored; else echo named; fi\n"


def _script(driver, after):
    return "set -euo pipefail\n" + _function(driver) + "declare_inputs scratch/in.v\n" + after


@pytest.fixture
def repo(tmp_path):
    """A checkout with an ignored input and an entry its owner has staged."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("scratch/\n")
    (tmp_path / "scratch").mkdir()
    (tmp_path / "scratch/in.v").write_text("module m; endmodule\n")
    (tmp_path / "scratch/staged.v").write_text("module s; endmodule\n")
    subprocess.run(["git", "add", "--force", "scratch/staged.v"], cwd=tmp_path, check=True)
    return tmp_path


def _index(repo):
    return subprocess.check_output(["git", "ls-files", "--stage"], cwd=repo, text=True)


@pytest.mark.parametrize("driver", DRIVERS)
@pytest.mark.parametrize("outcome", ["true", "false"])
def test_input_is_named_for_the_run_only(repo, driver, outcome):
    before = _index(repo)
    run = subprocess.run(["bash", "-c", _script(driver, NAMED + outcome + "\n")],
                         cwd=repo, capture_output=True, text=True)
    assert run.stdout == "named\n", run.stderr
    assert run.returncode == (0 if outcome == "true" else 1)
    assert _index(repo) == before
    assert (repo / "scratch/in.v").is_file()


@pytest.mark.parametrize("first,second", [DRIVERS, DRIVERS[::-1]])
def test_overlapping_run_ending_keeps_the_other_declaration(repo, first, second):
    before = _index(repo)
    held = subprocess.Popen(["bash", "-c", _script(first, "echo ready\nread -r _\n" + NAMED)],
                            cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert held.stdout.readline() == "ready\n"
        subprocess.run(["bash", "-c", _script(second, "true\n")], cwd=repo, check=True)
        output, _ = held.communicate("\n", timeout=30)
    finally:
        held.kill()
    assert output == "named\n"
    assert held.returncode == 0
    assert _index(repo) == before


def test_post_layout_declares_into_its_invocation_directory(repo):
    """Background and exec'd workers inherit the index, which needs no cleanup."""
    before = _index(repo)
    script = ("set -euo pipefail\n" + _function("verification/fv/run_post_layout.sh")
              + "mkdir scratch/run\ndeclare_inputs scratch/run scratch/in.v\n"
              + "exec bash -c " + shlex.quote(NAMED) + "\n")
    run = subprocess.run(["bash", "-c", script], cwd=repo, capture_output=True, text=True)
    assert run.stdout == "named\n", run.stderr
    assert _index(repo) == before
