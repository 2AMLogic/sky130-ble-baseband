"""Controls for flow/pnr/evidence_io.py, the file digest and pin reader the flow gates share.

The digest is the file's own SHA-256 on either side of a chunk boundary. The
pin reader returns the one match, and a pin that is missing or repeated fails
through the calling gate, so each gate's message keeps its own prefix. The last
control holds the single definition: no script under flow/ carries its own
copy of either helper.
"""

import ast
import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "flow" / name) for name in ("pnr", "lvs", "sta")]
import evidence_io  # noqa: E402
import lvs_check  # noqa: E402
import report_check  # noqa: E402
import sta_check  # noqa: E402

PATTERN = r"^PDK_REV *:= *(\S+)"
GATES = {"LVS report": lvs_check, "STA report": sta_check, "place-and-route report": report_check}


@pytest.mark.parametrize("size", [0, 1, (1 << 20) - 1, 1 << 20, (1 << 20) + 1, (2 << 20) + 5])
def test_digest_is_the_sha256_of_the_bytes(tmp_path, size):
    data = bytes(index % 251 for index in range(size))
    path = tmp_path / "artifact.bin"
    path.write_bytes(data)
    expected = hashlib.sha256(data).hexdigest()
    assert evidence_io.sha256_file(path) == expected
    assert evidence_io.sha256_file(str(path)) == expected


def test_pin_is_the_single_match_without_surrounding_space(tmp_path):
    (tmp_path / "flow").mkdir()
    (tmp_path / "flow/versions.mk").write_text("PDK_VARIANT := sky130A\nPDK_REV := abc123\n")
    (tmp_path / "flow/run.sh").write_text('# KLAYOUT_PIN="0.0.0"\nKLAYOUT_PIN=" 0.30.14 "\n')
    fail = pytest.fail
    assert evidence_io.read_pin(tmp_path, PATTERN, "flow/versions.mk", fail) == "abc123"
    assert evidence_io.read_pin(tmp_path, r'^KLAYOUT_PIN="([^"]+)"$', "flow/run.sh", fail) == "0.30.14"


@pytest.mark.parametrize("label", GATES)
@pytest.mark.parametrize("count", [0, 2])
def test_each_gate_names_a_missing_or_repeated_pin_in_its_own_words(tmp_path, label, count):
    (tmp_path / "versions.mk").write_text("PDK_REV := abc123\n" * count)
    with pytest.raises(SystemExit) as exc:
        evidence_io.read_pin(tmp_path, PATTERN, "versions.mk", GATES[label]._fail)
    assert exc.value.code == (f"ERROR: {label}: versions.mk: expected exactly one {PATTERN!r} match, "
                              f"found {count}")


def test_a_missing_pin_file_is_the_callers_to_report(tmp_path):
    with pytest.raises(FileNotFoundError):
        evidence_io.read_pin(tmp_path, PATTERN, "versions.mk", pytest.fail)


def test_the_gates_read_the_committed_pins_through_it():
    for gate in GATES.values():
        assert gate.read_pin is evidence_io.read_pin and gate.sha256_file is evidence_io.sha256_file
    revision = evidence_io.read_pin(ROOT, PATTERN, "flow/versions.mk", pytest.fail)
    assert lvs_check.PDK_REVISION == sta_check.PDK_REVISION == revision
    klayout = evidence_io.read_pin(ROOT, r'^KLAYOUT_PIN="([^"]+)"$', "flow/pnr/run.sh", pytest.fail)
    assert lvs_check.KLAYOUT_PIN == report_check.KLAYOUT_PIN == klayout


def test_no_flow_script_defines_its_own_copy():
    names = {"_sha256", "_pin", "sha256_file", "read_pin"}
    defined = {}
    for path in sorted((ROOT / "flow").rglob("*.py")):
        relative = path.relative_to(ROOT)
        if {"build", ".klt", "records"} & set(relative.parts):
            continue
        for node in ast.walk(ast.parse(path.read_text(), str(relative))):
            if isinstance(node, ast.FunctionDef):
                bound = [node.name]
            elif isinstance(node, ast.Assign):
                bound = [target.id for target in node.targets if isinstance(target, ast.Name)]
            else:
                continue
            for name in names.intersection(bound):
                defined.setdefault(name, []).append(relative.as_posix())
    assert defined == {"sha256_file": ["flow/pnr/evidence_io.py"], "read_pin": ["flow/pnr/evidence_io.py"]}
