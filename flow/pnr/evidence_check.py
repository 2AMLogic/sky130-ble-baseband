"""The committed layout stream against the two pins that bind it.

    flow/pnr/evidence_check.py STREAM ENVELOPE MANIFEST

Fails unless the item-2 envelope attests a non-empty baseband_top stream,
its path/hash match the actual stream, and the block manifest cites it
under item 2 with the same digest.
"""

import hashlib
import json
import sys
from pathlib import Path


def _fail(message):
    sys.exit(f"ERROR: layout evidence: {message}")


def main(stream, envelope_path, manifest_path):
    envelope = json.loads(Path(envelope_path).read_text())
    manifest = json.loads(Path(manifest_path).read_text())
    if envelope.get("status") != "pass":
        _fail(f"{envelope_path} status is {envelope.get('status')!r}")
    if envelope.get("t1_item") != 2:
        _fail(f"{envelope_path} is not an item-2 attestation")
    top_checks = [c for c in envelope["attestation"]["checks"] if c["check"] == "top_cell_non_empty"]
    if len(top_checks) != 1 or not top_checks[0]["passed"] or top_checks[0]["top_cells"] != ["baseband_top"]:
        _fail(f"{envelope_path} does not attest a non-empty baseband_top stream")
    binding = envelope["provenance"]["input"]
    if binding.get("path") != {"path": Path(stream).as_posix(), "scope": "repo"}:
        _fail(f"{envelope_path} does not bind the stream path {stream}")
    digest = hashlib.sha256(Path(stream).read_bytes()).hexdigest()
    bound = binding["content_hash"]
    if bound != "sha256:" + digest:
        _fail(f"{stream} hashes to {digest} but {envelope_path} binds {bound}")
    citation = manifest["evidence"].get("2")
    if citation != {"file": Path(envelope_path).as_posix(), "content_hash": bound}:
        _fail(f"{manifest_path} cites item 2 as {citation!r}, not the envelope's {bound}")
    print(f"layout evidence OK: {stream} sha256 {digest} is bound by {envelope_path} and cited in {manifest_path}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        _fail("usage: evidence_check.py STREAM ENVELOPE MANIFEST")
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _fail(str(exc))
