"""Negative and positive controls for verification/tool_pins.py (issue #171).

The issue's test-plan rows, each asserted with its exit code and a
distinguishing stdout/stderr fragment, with `"Traceback" not in stderr` on
every failure path:

- (a) a consistent tree passes with an OK summary naming the pin and counts
- (b) one drifted literal fails, naming file:line and both versions
- (c) two drifted literals both appear (guards against first-match-and-bail)
- (d) signoff.yml with no `pip install klayout-tools==` line fails naming that
  cause
- (e) signoff.yml with two such lines fails naming the ambiguity
- (f) unpinned mentions (`pip install klayout-tools`, `klayout-tools[yield]`,
  `klayout-tools@<sha>`) pass, including a tree with zero pinned sites
- (g) a drifted literal under each excluded path does not fail the check
- (h) recorded provenance (#372) -- a P&R run record and the committed P&R
  report's `klt_reinstall_spec` -- is not compared with the pin, while a
  drifted literal anywhere else in the same report, in the same line, still
  fails, and recorded sites never hide a stale active site
- edge cases: paths resolve from the repo root, not the cwd; git unavailable
  and a repo with no tracked files both fail loudly instead of scanning
  nothing and passing vacuously

The fixture cases run `tool_pins.main(argv, root=tree)` in-process over a
tmp_path tree with its own `git init` (the scan enumerates `git ls-files`
output from `root`): no interpreter starts per case, and no copy of the
checker sits in the tree to be scanned. One real CLI run
(`test_repo_pins_match_ci`) keeps the `__main__` entry point covered.
"""

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tool_pins  # noqa: E402

SCRIPT = Path(tool_pins.__file__).resolve()

# The fixture's CI pin: exactly one `pip install klayout-tools==` line.
SIGNOFF_OK = ("name: signoff\njobs:\n  attest:\n    steps:\n"
              "      - run: pip install klayout-tools==0.8.0\n")

# A fixture runbook: one pinned `uvx` literal on line 1.
README_OK = 'uvx --from "klayout-tools==0.8.0" klt signoff --attest 9\n'


def make_tree(tmp_path, signoff_text, files, track=True):
    """A fixture tree with a signoff.yml and `files` ({repo-relative path:
    text}); `git init` + `git add -A` unless `track` is False. Returns the
    tree's root, the `root` the checker audits."""
    signoff = tmp_path / ".github" / "workflows" / "signoff.yml"
    signoff.parent.mkdir(parents=True, exist_ok=True)
    signoff.write_text(signoff_text)
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    if track:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True,
                       timeout=60)
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True,
                       timeout=60)
    return tmp_path


def run(capsys, root, *argv):
    """`tool_pins.main(argv, root=root)` in-process: the CLI's exit status
    and captured stdout/stderr."""
    rc = tool_pins.main(list(argv), root=root)
    out, err = capsys.readouterr()
    return subprocess.CompletedProcess((), rc, out, err)


def test_a_consistent_tree_passes_with_ok_summary(tmp_path, capsys):
    root = make_tree(tmp_path, SIGNOFF_OK, {"manifests/README.md": README_OK})
    r = run(capsys, root, "--check")
    assert r.returncode == 0
    # signoff.yml's own pin line is one of the sites: 2 sites in 2 files
    assert ("tool-pins OK: klayout-tools==0.8.0: 2 sites in 2 tracked files, "
            "all match") in r.stdout
    assert r.stderr == ""


def test_b_one_drifted_literal_fails_naming_site_and_versions(tmp_path, capsys):
    drifted = 'uvx --from "klayout-tools==0.9.0" klt signoff --attest 9\n'
    root = make_tree(tmp_path, SIGNOFF_OK, {"manifests/README.md": drifted})
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert ("manifests/README.md:1: klayout-tools==0.9.0 but "
            ".github/workflows/signoff.yml installs 0.8.0") in r.stderr
    assert "Traceback" not in r.stderr


def test_c_two_drifted_literals_both_named(tmp_path, capsys):
    files = {
        "manifests/README.md": 'uvx --from "klayout-tools==0.9.0" klt\n',
        "docs/runbook.md": 'uvx --from "klayout-tools==0.7.1" klt\n',
    }
    root = make_tree(tmp_path, SIGNOFF_OK, files)
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert "manifests/README.md:1: klayout-tools==0.9.0" in r.stderr
    assert "docs/runbook.md:1: klayout-tools==0.7.1" in r.stderr
    assert "Traceback" not in r.stderr


def test_d_no_pin_line_in_signoff_fails_naming_cause(tmp_path, capsys):
    signoff = ("name: signoff\njobs:\n  attest:\n    steps:\n"
               "      - run: pip install klayout-tools\n")
    root = make_tree(tmp_path, signoff, {"manifests/README.md": README_OK})
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert "no 'pip install klayout-tools==' line" in r.stderr
    assert "the version CI installs is undefined" in r.stderr
    assert "Traceback" not in r.stderr


def test_e_two_pin_lines_in_signoff_fail_naming_cause(tmp_path, capsys):
    signoff = ("name: signoff\njobs:\n  attest:\n    steps:\n"
               "      - run: pip install klayout-tools==0.8.0\n"
               "      - run: pip install klayout-tools==0.9.0\n")
    root = make_tree(tmp_path, signoff, {"manifests/README.md": README_OK})
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert "2 'pip install klayout-tools==' lines" in r.stderr
    assert "the version CI installs is ambiguous" in r.stderr
    assert "Traceback" not in r.stderr


@pytest.mark.parametrize("flow,module_name,reader,label", [
    ("pnr", "report_check", "_signoff_pin", "place-and-route"),
    ("sta", "sta_check", "klt_pin", "STA"),
    ("lvs", "lvs_check", "klt_pin", "LVS"),
])
def test_report_reader_uses_its_own_workflow(tmp_path, monkeypatch, flow, module_name, reader, label):
    monkeypatch.syspath_prepend(SCRIPT.parents[1] / "flow" / flow)
    checker = importlib.import_module(module_name)
    monkeypatch.setattr(checker, "ROOT", tmp_path)
    read_pin = getattr(checker, reader)
    workflow = tmp_path / tool_pins.SIGNOFF
    workflow.parent.mkdir(parents=True)
    prefix = f"ERROR: {label} report: {tool_pins.SIGNOFF}:"
    for contents, reason in [(None, "missing"), ("", "undefined"), (SIGNOFF_OK * 2, "ambiguous")]:
        if contents is not None:
            workflow.write_text(contents)
        with pytest.raises(SystemExit) as exc:
            read_pin()
        assert str(exc.value).startswith(prefix)
        assert reason in str(exc.value)
    workflow.write_text(SIGNOFF_OK)
    assert read_pin() == "0.8.0"


def test_f_unpinned_mentions_are_not_flagged(tmp_path, capsys):
    files = {
        "docs/notes.md": ("pip install klayout-tools\n"
                          "pip install 'klayout-tools[yield]'\n"
                          "see 2AMLogic/klayout-tools@e88f211\n"),
    }
    root = make_tree(tmp_path, SIGNOFF_OK, files)
    r = run(capsys, root, "--check")
    assert r.returncode == 0
    assert "tool-pins OK: klayout-tools==0.8.0: 1 sites in 2 tracked files" \
        in r.stdout
    assert r.stderr == ""


@pytest.mark.parametrize("rel", [
    "manifests/repo.signoff.json",          # generated, byte-compared record
    ".loom/scripts/probe.sh",               # installed Loom tooling
    ".claude/skills/repo/SKILL.md",         # installed repo-skills
    "verification/tests/test_tool_pins.py",  # this file: load-bearing drift fixtures
])
def test_g_drifted_literal_in_excluded_path_passes(tmp_path, capsys, rel):
    files = {
        "manifests/README.md": README_OK,
        rel: 'uvx --from "klayout-tools==9.9.9" klt\n',
    }
    root = make_tree(tmp_path, SIGNOFF_OK, files)
    r = run(capsys, root, "--check")
    assert r.returncode == 0
    assert "9.9.9" not in r.stdout
    assert r.stderr == ""


def test_git_unavailable_fails_loudly(tmp_path, capsys, monkeypatch):
    root = make_tree(tmp_path, SIGNOFF_OK,
                     {"manifests/README.md": README_OK})
    # An empty PATH hides git from the checker's `git ls-files` scan.
    monkeypatch.setenv("PATH", "")
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert "git is unavailable" in r.stderr
    assert "scan nothing and pass" in r.stderr
    assert "Traceback" not in r.stderr


def test_no_tracked_files_fails_loudly(tmp_path, capsys):
    root = make_tree(tmp_path, SIGNOFF_OK,
                     {"manifests/README.md": README_OK}, track=False)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, timeout=60)
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert "no tracked files" in r.stderr
    assert "Traceback" not in r.stderr


def test_library_check_returns_problem_strings(tmp_path):
    drifted = 'uvx --from "klayout-tools==0.9.0" klt\n'
    make_tree(tmp_path, SIGNOFF_OK, {"manifests/README.md": drifted})
    problems = tool_pins.check(tmp_path)
    assert problems == [
        "manifests/README.md:1: klayout-tools==0.9.0 but "
        ".github/workflows/signoff.yml installs 0.8.0"]


# ------------------------------------------- recorded provenance (#372)
# The real historical sites: a P&R run record and the committed report's
# reinstall spec, both naming the 0.9.2 build that made the evidence.
RUN_META = ("date_utc: 2026-12-20\n"
            "klt: 0.9.2 (uvx --from klayout-tools==0.9.2)\n")
PNR_JSON = ('    "klt_reinstall_spec": "klayout-tools==0.9.2",\n'
            '    "klt_version": "0.9.2",\n')


def test_recorded_run_metadata_is_not_compared_with_the_pin(tmp_path, capsys):
    root = make_tree(tmp_path, SIGNOFF_OK, {
        "manifests/README.md": README_OK,
        "flow/pnr/records/2026-12-20/run-meta.txt": RUN_META,
    })
    r = run(capsys, root, "--check")
    assert r.returncode == 0
    assert ("tool-pins OK: klayout-tools==0.8.0: 2 sites in 3 tracked files, "
            "all match; 1 recorded historical site(s) not compared") in r.stdout
    assert r.stderr == ""


def test_recorded_reinstall_spec_is_not_compared_with_the_pin(tmp_path, capsys):
    root = make_tree(tmp_path, SIGNOFF_OK, {
        "manifests/README.md": README_OK,
        "manifests/reports/pnr.json": PNR_JSON,
    })
    r = run(capsys, root, "--check")
    assert r.returncode == 0
    assert "1 recorded historical site(s) not compared" in r.stdout
    assert r.stderr == ""


def test_drift_in_the_same_report_outside_the_reinstall_field_fails(tmp_path, capsys):
    # One line, one file: the reinstall spec is recorded provenance, the note
    # beside it is a command someone may follow, and it is held to the pin.
    report = ('{"klt_reinstall_spec": "klayout-tools==0.9.2", '
              '"note": "uvx --from klayout-tools==0.9.2"}\n')
    root = make_tree(tmp_path, SIGNOFF_OK, {
        "manifests/README.md": README_OK,
        "manifests/reports/pnr.json": report,
    })
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert ("manifests/reports/pnr.json:1: klayout-tools==0.9.2 but "
            ".github/workflows/signoff.yml installs 0.8.0") in r.stderr
    assert "Traceback" not in r.stderr


def test_reinstall_field_name_exempts_only_the_committed_report(tmp_path, capsys):
    # The exemption is the report's path and field together: the same field
    # in any other file is an ordinary site.
    root = make_tree(tmp_path, SIGNOFF_OK, {
        "manifests/README.md": README_OK,
        "flow/pnr/records/pnr.json": PNR_JSON,       # under the records prefix: recorded
        "manifests/reports/other.json": PNR_JSON,    # same field, another report: not recorded
    })
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert ("manifests/reports/other.json:1: klayout-tools==0.9.2 but "
            ".github/workflows/signoff.yml installs 0.8.0") in r.stderr
    assert "flow/pnr/records/pnr.json" not in r.stderr


def test_recorded_sites_do_not_hide_a_drifted_active_site(tmp_path, capsys):
    # The control the bump itself depends on: with the historical evidence in
    # the tree, a stale runbook or driver literal is still named.
    files = {
        "flow/pnr/records/2026-12-20/run-meta.txt": RUN_META,
        "manifests/reports/pnr.json": PNR_JSON,
        "manifests/README.md": 'uvx --from "klayout-tools==0.9.2" klt signoff\n',
        "flow/pnr/run.sh": 'KLT_PIN="klayout-tools==0.9.2"\n',
    }
    root = make_tree(tmp_path, SIGNOFF_OK, files)
    r = run(capsys, root, "--check")
    assert r.returncode == 1
    assert "manifests/README.md:1: klayout-tools==0.9.2" in r.stderr
    assert "flow/pnr/run.sh:1: klayout-tools==0.9.2" in r.stderr
    assert "run-meta.txt" not in r.stderr
    assert "Traceback" not in r.stderr


def test_repo_pins_match_ci():
    # The one real CLI run, launched from a cwd that is not the repo root:
    # paths resolve from the root the script sits in, not from the cwd.
    r = subprocess.run([sys.executable, str(SCRIPT), "--check"],
                       capture_output=True, text=True, timeout=60,
                       cwd=SCRIPT.parent)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("tool-pins OK: ")
