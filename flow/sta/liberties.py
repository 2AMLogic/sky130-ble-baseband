"""Write the Liberty record of the six Used corners from the pinned PDK.

    flow/sta/liberties.py PDK_VARIANT_DIR REVISION > flow/sta/liberties.json

One SHA-256 per `sky130_fd_sc_hd` Liberty file the STA requests time against,
so a report's per-corner `deck.content_hash` can be read without the PDK.
`flow/sta/run.sh pins` compares a fresh record with the committed one.
"""

import hashlib
import json
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import sta_check  # noqa: E402


def liberty_record(variant_dir, revision):
    library = sta_check.LIBRARY
    liberties = {}
    for corner in sta_check.USED_CORNERS:
        path = variant_dir / "libs.ref" / library / "lib" / f"{library}__{corner}.lib"
        liberties[corner] = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    return {"schema": "sky130-ble-baseband.sta.liberties/1",
            "pdk": {"variant": variant_dir.name, "revision": revision, "cell_library": library},
            "liberties": liberties}


if __name__ == "__main__":
    from pathlib import Path
    print(json.dumps(liberty_record(Path(sys.argv[1]), sys.argv[2]), indent=2))
