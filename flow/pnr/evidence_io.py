"""What every flow evidence gate reads the same way: a file's digest and a pinned value.

`sha256_file` decides which bytes an evidence record is bound to and `read_pin`
which tool build it must match, so each is defined here once for the gates
under flow/lvs/, flow/pnr/ and flow/sta/. Read-only and stdlib-only: the
signoff CI job and the pinned KLayout environment both import it.
"""

import hashlib
import re


def sha256_file(path):
    """The SHA-256 of PATH's bytes, read in chunks: the route's GDS is 174 MB."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_pin(root, pattern, path, fail):
    """The one match of PATTERN in the repository file PATH under ROOT.

    Any other count is reported through FAIL, the calling gate's own, so the
    message keeps that gate's `ERROR: ...` prefix."""
    found = re.findall(pattern, (root / path).read_text(), re.M)
    if len(found) != 1:
        fail(f"{path}: expected exactly one {pattern!r} match, found {len(found)}")
    return found[0].strip()
