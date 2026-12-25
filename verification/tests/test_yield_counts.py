"""Negative controls for sim/yield/count_docs.py --check (issue #395).

Pure Python: no simulator and no yield extension. Carried by `make parser-test`.
"""

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sim/yield"))
import count_docs  # noqa: E402


@pytest.fixture
def tree(tmp_path):
    """A copy of everything `check` reads."""
    for rel in (count_docs.DOC_DIR, count_docs.REPORT_DIR):
        shutil.copytree(ROOT / rel, tmp_path / rel)
    for rel in (count_docs.LE1M_RESULT, count_docs.PER_RESULT, count_docs.MANIFEST):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    return tmp_path


def edit(tree, rel, change):
    d = json.loads((tree / rel).read_text())
    change(d)
    (tree / rel).write_text(json.dumps(d))


def test_committed_evidence_matches_the_results():
    assert count_docs.check(ROOT) == []


@pytest.mark.parametrize("row, points", [
    ("le1m_uniform", 1), ("le1m_cfo", 7), ("le1m_drift", 12), ("le1m_clock", 3),
    ("per_snr", 1), ("per_cfo", 9), ("per_clock", 3)])
def test_graded_point_set(row, points):
    result = count_docs.load(ROOT, count_docs.result_path(row))
    assert len(count_docs.build_document(row, result)["measurements"]) == points


def first_point(d):
    return d["measurements"][0]


@pytest.mark.parametrize("change", [
    lambda d: first_point(d)["criteria"][0].update(numerator=0),
    lambda d: first_point(d)["criteria"][0].update(denominator=10**9),
    lambda d: first_point(d)["criteria"][-1].update(threshold=0.5),
    lambda d: first_point(d)["criteria"][-1].update(comparator=">="),
    lambda d: first_point(d)["negative_control"].update(numerator=1),
    lambda d: first_point(d).update(seed="1"),
    lambda d: d["measurements"].pop(),
    lambda d: d["measurements"].append(copy.deepcopy(first_point(d))),
])
@pytest.mark.parametrize("row", ["le1m_drift", "per_cfo"])
def test_altered_count_document_is_rejected(tree, row, change):
    edit(tree, count_docs.doc_path(row), change)
    assert any(m.startswith(f"{row}: ") for m in count_docs.check(tree))


@pytest.mark.parametrize("change, needle", [
    (lambda d: d["operating_points"][0]["criteria"][0].update(numerator=0), "counts or limit"),
    (lambda d: d["operating_points"][0]["criteria"][0].update(verdict="pass"), "verdict"),
    (lambda d: d["operating_points"][0]["criteria"][0]["estimate"]
        ["confidence_interval"].update(low=0.0), "cp_lower"),
    (lambda d: d["operating_points"][0]["negative_control"].update(numerator=0), "negative control"),
    (lambda d: d["operating_points"].pop(), "operating points differ"),
    (lambda d: d.update(status="pass"), "report status"),
])
def test_altered_report_is_rejected(tree, change, needle):
    edit(tree, count_docs.report_path("per_cfo"), change)
    assert any(needle in m for m in count_docs.check(tree))


def test_count_at_the_strict_limit_fails(tree):
    """The recorded klt run: equal to the limit fails `<`, passes `<=`."""
    report = count_docs.load(ROOT, count_docs.BOUNDARY_REPORT)
    got = report["operating_points"][0]["criteria"]
    assert [(c["comparator"], c["verdict"]) for c in got] == [
        ("<", "fail"), ("<=", "pass")] * 2
    assert all(c["value"] == c["threshold"] for c in got)
    edit(tree, count_docs.BOUNDARY_REPORT, lambda d: d["operating_points"][0]
         ["criteria"][0].update(verdict="pass"))
    assert any("strict-limit" in m for m in count_docs.check(tree))
