"""Check a fresh netlist against the artifact-store receipt committed for it."""

import hashlib
import json
import sys
from pathlib import Path


def main(manifest, netlist):
    artifact, = json.loads(manifest.read_text())["entries"]
    if artifact["name"] != "flow/synth/baseband_top_netlist.v":
        sys.exit(f"{manifest} names an unexpected artifact: {artifact['name']}")

    digest = hashlib.sha256()
    with netlist.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    sha = digest.hexdigest()
    if artifact["size"] != netlist.stat().st_size or artifact["sha256"] != sha:
        sys.exit(f"{netlist} differs from the stored netlist (got {sha}, expected {artifact['sha256']})")
    if artifact["uri"].rsplit("/", 1)[-1] != sha:
        sys.exit(f"{manifest} URI does not identify the verified bytes")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
