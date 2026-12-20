"""Check an open_pdks installation or a KLT provenance stamp against the flow pins."""

import json
import sys
from pathlib import Path


def check_identity(node, sources, variant, revision):
    if node != variant:
        sys.exit(f"ERROR: physical PDK is {node!r}, expected {variant}")
    # KLT joins the nonempty lines of SOURCES with "; " in pdk.version.
    entries = sources.replace(";", "\n").splitlines() if isinstance(sources, str) else []
    records = (line.split() for line in entries)
    stamps = [record for record in records if record[:1] == ["open_pdks"]]
    if stamps != [["open_pdks", revision]]:
        sys.exit(f"ERROR: PDK stamp {sources!r} must identify open_pdks {revision}")


if __name__ == "__main__":
    tree, variant, revision = sys.argv[1:]
    tree = Path(tree)
    try:
        nodeinfo = json.loads((tree / ".config/nodeinfo.json").read_text())
        check_identity(nodeinfo["node"], (tree / "SOURCES").read_text(), variant, revision)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"ERROR: cannot identify PDK at {tree}: {exc}")
