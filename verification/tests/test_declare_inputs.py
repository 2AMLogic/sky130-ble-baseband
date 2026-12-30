"""The LVS and STA drivers name their git-ignored inputs for the length of a run only.

klt 0.10.15 reports an ignored input as external with no path
(2AMLogic/klayout-tools#9460), so each driver adds an intent-to-add index
entry. It must not outlive the run, or a later commit would take the netlist.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _function(driver):
    found = re.search(r"^declare_inputs\(\) \{\n.*?^\}\n", (ROOT / driver).read_text(), re.M | re.S)
    assert found, f"{driver} defines no declare_inputs"
    return found[0]


@pytest.mark.parametrize("driver", ["flow/lvs/run.sh", "flow/sta/run.sh"])
@pytest.mark.parametrize("outcome", ["true", "false"])
def test_input_is_named_during_the_run_and_dropped_after_it(tmp_path, driver, outcome):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("scratch/\n")
    (tmp_path / "scratch").mkdir()
    (tmp_path / "scratch/in.v").write_text("module m; endmodule\n")
    script = ("set -euo pipefail\n" + _function(driver) + "declare_inputs scratch/in.v\n"
              "if git check-ignore -q scratch/in.v; then echo ignored; else echo named; fi\n" + outcome + "\n")
    run = subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True)
    assert run.stdout == "named\n", run.stderr
    assert run.returncode == (0 if outcome == "true" else 1)
    assert subprocess.check_output(["git", "ls-files"], cwd=tmp_path, text=True) == ""
    assert (tmp_path / "scratch/in.v").is_file()
