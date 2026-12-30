#!/usr/bin/env python3
"""Fail when a cited attestation, its manifest pin or verdict citation is out of date.

Each manifests/item*-attestation.json records the sha256 of every file it
attests, so editing one of them (the Makefile is an item-1 source) invalidates
the envelope and the verdict of record. The signoff CI job catches that with the
pinned klt; this catches it in `make lint` with the standard library alone, on
any host. It re-hashes files only: it does not re-run or replace `klt signoff`.
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "manifests/sky130-ble-baseband.json"
VERDICT = "manifests/sky130-ble-baseband.signoff.json"


def attested(envelope):
    """(path, recorded sha256) for every file the envelope names."""
    for check in envelope["attestation"]["checks"]:
        if "path" in check and "content_hash" in check:
            yield check["path"], check["content_hash"]
    bound = envelope["provenance"]["input"]
    for entry in bound.get("paths", [bound]):
        yield entry["path"]["path"], entry["content_hash"]


def is_attestation(name):
    return name.endswith("-attestation.json")


def required(manifest):
    """{(T1 item, envelope name): pinned digest} the block manifest cites."""
    cited = {}
    for item, evidence in manifest["evidence"].items():
        for entry in evidence if isinstance(evidence, list) else [evidence]:
            if is_attestation(entry["file"]):
                cited[int(item), entry["file"]] = entry["content_hash"]
    return cited


def graded(verdict):
    """{(T1 item, envelope name): digest} the verdict of record cites."""
    return {(item["id"], item["citation"]["file"]): item["citation"]["content_hash"]
            for item in verdict["items"]
            if item.get("citation") and is_attestation(item["citation"]["file"])}


def problems(root):
    found = []
    pins = required(json.loads((root / MANIFEST).read_text()))
    citations = graded(json.loads((root / VERDICT).read_text()))
    if not pins:
        return [f"{MANIFEST} cites no attestation envelope"]
    for item, name in sorted(pins.keys() | citations.keys()):
        if (item, name) not in pins:
            found.append(f"{MANIFEST}: item {item} does not cite {name}")
        if (item, name) not in citations:
            found.append(f"{VERDICT}: item {item} does not cite {name}")
        if not (root / name).is_file():
            found.append(f"{name}: cited for item {item} but missing")
            continue
        envelope = json.loads((root / name).read_text())
        if envelope["t1_item"] != item:
            found.append(f"{name}: attests item {envelope['t1_item']}, cited for item {item}")
        for path, recorded in sorted(set(attested(envelope))):
            source = root / path
            if not source.is_file():
                found.append(f"{name}: {path} is missing")
            elif "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest() != recorded:
                found.append(f"{name}: {path} changed since it was attested")
        digest = envelope["provenance"]["input"]["content_hash"]
        if (item, name) in pins and pins[item, name] != digest:
            found.append(f"{MANIFEST}: item {item} pin of {name} is stale")
        if (item, name) in citations and citations[item, name] != digest:
            found.append(f"{VERDICT}: item {item} citation of {name} is stale")
    return found


def main():
    found = problems(ROOT)
    for line in found:
        print(f"ERROR: {line}", file=sys.stderr)
    if found:
        print("Re-attest and regenerate the verdict of record; see manifests/README.md.",
              file=sys.stderr)
        return 1
    print("attestation check OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
