"""Regression coverage for the klt-free attestation freshness check."""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "verification"))
import attestation_check as check  # noqa: E402


@pytest.fixture
def tree(tmp_path):
    """The committed manifests plus every file they attest."""
    shutil.copytree(ROOT / "manifests", tmp_path / "manifests")
    for file in ROOT.glob("manifests/item*-attestation.json"):
        for path, _ in check.attested(check.json.loads(file.read_text())):
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / path, tmp_path / path)
    return tmp_path


def test_committed_attestations_are_current(tree):
    assert check.problems(tree) == []


def test_edited_makefile_is_reported(tree):
    with (tree / "Makefile").open("a") as makefile:
        makefile.write("# edit\n")
    assert check.problems(tree) == [
        "manifests/item1-attestation.json: Makefile changed since it was attested"]


def test_stale_verdict_citation_is_reported(tree):
    verdict = tree / check.VERDICT
    data = check.json.loads(verdict.read_text())
    next(i for i in data["items"] if i["id"] == 1)["citation"]["content_hash"] = "sha256:0"
    verdict.write_text(check.json.dumps(data))
    assert check.problems(tree) == [
        f"{check.VERDICT}: item 1 citation of manifests/item1-attestation.json is stale"]


def test_stale_manifest_pin_is_reported(tree):
    """The item-1 pin that was left behind when the item was first re-attested."""
    manifest = tree / check.MANIFEST
    data = check.json.loads(manifest.read_text())
    data["evidence"]["1"]["content_hash"] = "sha256:0"
    manifest.write_text(check.json.dumps(data))
    assert check.problems(tree) == [
        f"{check.MANIFEST}: item 1 pin of manifests/item1-attestation.json is stale"]


def test_missing_cited_envelope_is_reported(tree):
    (tree / "manifests/item1-attestation.json").unlink()
    assert check.problems(tree) == [
        "manifests/item1-attestation.json: cited for item 1 but missing"]


def test_missing_verdict_citation_is_reported(tree):
    verdict = tree / check.VERDICT
    data = check.json.loads(verdict.read_text())
    del next(i for i in data["items"] if i["id"] == 1)["citation"]
    verdict.write_text(check.json.dumps(data))
    assert check.problems(tree) == [
        f"{check.VERDICT}: item 1 does not cite manifests/item1-attestation.json"]


def test_deleted_manifest_citation_is_reported(tree):
    manifest = tree / check.MANIFEST
    data = check.json.loads(manifest.read_text())
    del data["evidence"]["1"]
    manifest.write_text(check.json.dumps(data))
    assert check.problems(tree) == [
        f"{check.MANIFEST}: item 1 does not cite manifests/item1-attestation.json"]


def test_swapped_manifest_citations_are_reported(tree):
    manifest = tree / check.MANIFEST
    data = check.json.loads(manifest.read_text())
    evidence = data["evidence"]
    evidence["1"], evidence["9"] = evidence["9"], evidence["1"]
    manifest.write_text(check.json.dumps(data))
    found = check.problems(tree)
    for item, other in ((1, 9), (9, 1)):
        name = f"manifests/item{other}-attestation.json"
        assert f"{check.VERDICT}: item {item} does not cite {name}" in found
        assert f"{name}: attests item {other}, cited for item {item}" in found
