#!/usr/bin/env python3
"""Fail when a committed attestation, or its verdict citation, is out of date.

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
VERDICT = "manifests/sky130-ble-baseband.signoff.json"


def attested(envelope):
    """(path, recorded sha256) for every file the envelope names."""
    for check in envelope["attestation"]["checks"]:
        if "path" in check and "content_hash" in check:
            yield check["path"], check["content_hash"]
    bound = envelope["provenance"]["input"]
    for entry in bound.get("paths", [bound]):
        yield entry["path"]["path"], entry["content_hash"]


def problems(root):
    found = []
    verdict = json.loads((root / VERDICT).read_text())
    citations = {item["citation"]["file"]: item["citation"]
                 for item in verdict["items"] if item.get("citation")}
    envelopes = sorted(root.glob("manifests/item*-attestation.json"))
    if not envelopes:
        return ["no attestation envelopes under manifests/"]
    for file in envelopes:
        name = file.relative_to(root).as_posix()
        envelope = json.loads(file.read_text())
        for path, recorded in sorted(set(attested(envelope))):
            source = root / path
            if not source.is_file():
                found.append(f"{name}: {path} is missing")
            elif "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest() != recorded:
                found.append(f"{name}: {path} changed since it was attested")
        cited = citations.get(name)
        if cited and cited["content_hash"] != envelope["provenance"]["input"]["content_hash"]:
            found.append(f"{VERDICT}: citation of {name} is stale")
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
