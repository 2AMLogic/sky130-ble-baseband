"""Shared evidence-envelope invariants for the signoff gate (issue #208).

    python3 verification/fv/envelope_check.py \
        --manifest manifests/sky130-ble-baseband.json --want-klt <version>

Every envelope the block manifest cites is one of three kinds:

- a klt report with a `provenance` block, whose `klt_version` must equal the
  pinned release the caller installed (`--want-klt`), or the envelope was
  re-attested off-pin and the evidence provenance is broken;
- a klt functional-verification report (`"tests" in d and "test_count" in d`,
  the same classifier the gate always used). Its verdict depends on no PDK
  and no rule deck, and a report written before 2AMLogic/klayout-tools#5550
  carries no provenance block at all. Such an envelope is shape-checked
  (status/counts/tests, the same envelope shape klt signoff itself
  validates) and must contain no absolute host path -- the same invariant
  `make fv-check` enforces on the reports directory, so committed evidence
  cannot name the machine that produced it. Each FV citation must include
  a `report_hash` binding the SHA-256 of the report's exact bytes (with a
  `sha256:` prefix). Klt 0.10.0 uses the RTL input digest for
  `content_hash`, which can be shared by distinct bench configurations.

- a `klt yield` report of count entries (item 6, issue #395). It has no
  `provenance` block, and it is built with a newer klt than the grading pin
  (the yield extension from source, `sim/yield/pins.json`). Instead of
  `--want-klt`, its `source.provenance.builder` must equal those pins, it must
  name no absolute host path, and its citation must bind both the report
  bytes (`report_hash`) and the count document it graded (`content_hash`).
  `sim/yield/count_docs.py --check` compares its numbers with the sweep
  results. Like the FV one, the exemption ends if a `provenance` block
  appears.

The functional-verification provenance exemption is self-retiring, not
lenient: it applies only while `provenance` is absent or null. At the
klayout-tools==0.10.0 pin (#372) `klt functional-verification` writes the
block, so every committed FV report is held to the same `klt_version == want`
assertion as every other envelope; only a legacy report without one is exempt.

Pure Python stdlib on purpose: `.github/workflows/signoff.yml` runs this on
bare system Python with only klayout-tools installed (no `.venv`, no
cocotb), so this module must not import `check_reports.py` or `suite.py`
(`suite` imports `run_mac` -> `cocotb`). The dependency runs the other way:
`check_reports.py` imports the FV shape validator, the host-path check and
the count predicate from here (`fv_shape_problems`, `host_path_problems`,
`is_count`), so `make fv-check` and this gate apply one copy of each
invariant.
Envelope paths in the manifest are repo-relative: run from the repo root.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

# Match any leading POSIX path, any embedded multi-segment POSIX path or known
# host root (e.g. inside an assertion message), file:/// URIs, or Windows drive
# paths, while ignoring relative paths like `flow/build/fv/...` or `replay/case=0`.
_ABS_HOST_PATH_RE = re.compile(
    r"(?:^/"
    r"|(?<![A-Za-z0-9_./-])/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+"
    r"|(?<![A-Za-z0-9_./-])/(?:home|Users|tmp|var|opt|root|etc|usr|srv|mnt|media|private|workspace|runner|github)(?:/|\b)"
    r"|file:///"
    r"|(?<![A-Za-z0-9_])[A-Za-z]:[/\\])"
)


def _walk_strings(node, field=""):
    if isinstance(node, str):
        yield field, node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_strings(v, f"{field}.{k}" if field else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk_strings(v, f"{field}[{i}]")


def is_fv_envelope(d):
    """The classifier the signoff gate always used: a klt functional-
    verification report carries `tests` plus `test_count`."""
    return isinstance(d, dict) and "tests" in d and "test_count" in d


YIELD_PINS = Path(__file__).resolve().parents[2] / "sim/yield/pins.json"


def is_yield_count_report(d):
    """A `klt yield` report that graded count entries only. One that also
    analysed sample measurements is not this kind."""
    return (isinstance(d, dict) and isinstance(d.get("operating_points"), list)
            and bool(d["operating_points"]) and d.get("measurement_count") == 0)


def yield_count_problems(d):
    """Messages naming every way a count-entry report is off its build pins."""
    problems = []
    if d.get("status") not in ("pass", "fail"):
        problems.append(f"status is {d.get('status')!r}, expected 'pass' or 'fail'")
    pins = json.loads(YIELD_PINS.read_text())
    source = d.get("source")
    prov = source.get("provenance") if isinstance(source, dict) else None
    builder = prov.get("builder") if isinstance(prov, dict) else None
    want = {k: pins[k] for k in ("klayout_tools", "yield_source_commit")}
    if builder != want:
        problems.append(f"source.provenance.builder is {builder!r}, expected "
                        f"the pins in sim/yield/pins.json {want!r}")
    return problems


def is_count(v):
    """A klt count: a non-negative int. bool is an int subclass, so `true`
    is not a count."""
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def fv_shape_problems(d):
    """Messages naming every way `d` is not a well-formed klt
    functional-verification envelope (status/counts/tests); empty when it is
    one. Shared with `check_reports.py`, so `make fv-check` and this gate
    cannot drift apart."""
    problems = []
    if d.get("status") not in ("pass", "fail"):
        problems.append(f"status is {d.get('status')!r}, "
                        "expected 'pass' or 'fail'")
    counts = {}
    for k in ("test_count", "passed_count", "failed_count", "skipped_count"):
        v = d.get(k)
        if not is_count(v):
            problems.append(f"{k} is {v!r}, expected a non-negative int")
        else:
            counts[k] = v
    tests = d.get("tests")
    if not isinstance(tests, list):
        problems.append(f"tests is {tests!r}, expected a list")
        tests = None
    if len(counts) == 4 and tests is not None:
        total = counts["passed_count"] + counts["failed_count"] + counts["skipped_count"]
        if not (total == counts["test_count"] == len(tests)):
            problems.append("counts disagree with tests[]: "
                            f"passed+failed+skipped={total}, "
                            f"test_count={counts['test_count']}, "
                            f"len(tests)={len(tests)}")
    if tests is not None:
        for t in tests:
            if not isinstance(t, dict):
                problems.append(f"test {t!r} has status None")
                continue
            name = t.get("name")
            status = t.get("status")
            if status not in ("passed", "failed", "skipped"):
                problems.append(f"test {name!r} has status {status!r}")
            err = t.get("error_message")
            if err is not None and not isinstance(err, str):
                problems.append(f"test {name!r} has error_message {err!r}, "
                                "expected a string or null")
    return ["not a well-formed klt functional-verification envelope "
            f"(status/counts/tests): {detail}" for detail in problems]


def host_path_problems(d):
    """One message per string in `d` that is or embeds an absolute host path.

    Every offending field is reported, not just the first: one envelope can
    embed several host paths, and each names a leak to fix. Shared with
    `check_reports.py`.
    """
    return [f"absolute host path at {field}: {s!r}"
            for field, s in _walk_strings(d) if _ABS_HOST_PATH_RE.search(s)]


def _provenance_problems(f, d, want):
    prov = d.get("provenance")
    if prov is None:
        return [(f, f"does not record a provenance.klt_version (unreadable or "
                   f"not a klt signoff envelope); expected the installed "
                   f"version '{want}'")]
    got = prov.get("klt_version") if isinstance(prov, dict) else None
    if got is None:
        return [(f, f"provenance block carries no klt_version; expected the "
                   f"installed version '{want}'")]
    if got != want:
        return [(f, f"provenance.klt_version is '{got}' but this job "
                   f"installed klt '{want}' - re-attest with the pinned "
                   f"release")]
    return []


def check_envelope(f, d, want):
    """Validate one loaded envelope against the installed klt version.

    Returns a list of (file, message) problem tuples; empty means the
    envelope is fine. `f` is the envelope's cited path (used verbatim in
    GitHub Actions `::error file=...::` diagnostics).
    """
    problems = []
    if not isinstance(d, dict):
        return [(f, f"envelope is a JSON {type(d).__name__}, not an object; "
                    f"expected a klt envelope")]
    if is_fv_envelope(d):
        problems += [(f, m) for m in
                     fv_shape_problems(d) + host_path_problems(d)]
        # Self-retiring exemption: an FV report is exempt from the
        # klt_version assertion only for as long as it actually lacks a
        # provenance block. A present one (dict or not) is held to it.
        if d.get("provenance") is not None:
            problems += _provenance_problems(f, d, want)
    elif is_yield_count_report(d) and d.get("provenance") is None:
        problems += [(f, m) for m in
                     yield_count_problems(d) + host_path_problems(d)]
    else:
        problems += _provenance_problems(f, d, want)
    return problems


def check_manifest(manifest_path, want):
    """Check every envelope the block manifest cites.

    Returns (problems, envelope_count, fv_count): `problems` is a list of
    (file, message) tuples, empty when everything passes. An unreadable,
    schema-drifted or empty manifest yields a single fatal problem -- the
    check never passes vacuously over a manifest it could not read.
    """
    problems = []
    f = str(manifest_path)
    try:
        with open(manifest_path) as fh:
            manifest = json.load(fh)
    except (OSError, ValueError) as e:
        return [(f, f"unreadable ({e}); expected the block manifest")], 0, 0
    if not isinstance(manifest, dict):
        return [(f, "schema-drifted: top level is not a JSON object")], 0, 0
    evidence = manifest.get("evidence")
    if not isinstance(evidence, dict) or not evidence:
        return [(f, "cites no evidence envelopes (evidence map missing, "
                    "schema-drifted, or empty)")], 0, 0
    envelope_count = 0
    fv_count = 0
    for item, entry in sorted(evidence.items()):
        for e in entry if isinstance(entry, list) else [entry]:
            if not isinstance(e, dict) or not isinstance(e.get("file"), str) \
                    or not e["file"]:
                problems.append((f, f"evidence[{item!r}] entry has no 'file' "
                                    f"string (schema drift)"))
                continue
            ef = e["file"]
            try:
                report_bytes = Path(ef).read_bytes()
                d = json.loads(report_bytes)
            except (OSError, ValueError) as e2:
                problems.append((ef, f"unreadable as JSON ({e2})"))
                continue
            envelope_count += 1
            is_fv = is_fv_envelope(d)
            fv_count += 1 if is_fv else 0
            problems += check_envelope(ef, d, want)
            is_yield = is_yield_count_report(d)
            if is_yield:
                try:
                    actual = "sha256:" + hashlib.sha256(
                        Path(d["samples"]).read_bytes()).hexdigest()
                except (KeyError, TypeError, OSError) as e3:
                    problems.append((ef, f"count document unreadable ({e3})"))
                else:
                    if e.get("content_hash") != actual:
                        problems.append((ef, f"citation content_hash is {e.get('content_hash')!r}, "
                                             f"but the count document hashes to {actual}"))
            if is_fv or is_yield or "report_hash" in e:
                actual = "sha256:" + hashlib.sha256(report_bytes).hexdigest()
                if e.get("report_hash") != actual:
                    problems.append((ef, f"citation report_hash is {e.get('report_hash')!r}, "
                                         f"but report bytes hash to {actual}"))
    if envelope_count == 0 and not problems:
        problems.append((f, "cites no evidence envelopes (every evidence "
                            "entry is an empty list)"))
    return problems, envelope_count, fv_count


def yield_count_citations(manifest_path):
    """How many citations of an already-checked manifest are count-entry
    yield reports (those without provenance, so not held to `--want-klt`)."""
    evidence = json.loads(Path(manifest_path).read_text())["evidence"]
    reports = [json.loads(Path(e["file"]).read_bytes())
               for entry in evidence.values()
               for e in (entry if isinstance(entry, list) else [entry])]
    return sum(is_yield_count_report(d) and d.get("provenance") is None
               for d in reports)


def main(argv):
    manifest = None
    want = None
    args = iter(argv)
    for a in args:
        if a == "--manifest":
            manifest = next(args, None)
        elif a == "--want-klt":
            want = next(args, None)
        else:
            print(f"unknown argument: {a}", file=sys.stderr)
            print(f"usage: {Path(__file__).name} --manifest <path> "
                  f"--want-klt <version>", file=sys.stderr)
            return 2
    if not manifest or not want:
        print(f"usage: {Path(__file__).name} --manifest <path> "
              f"--want-klt <version>", file=sys.stderr)
        return 2
    problems, total, fv = check_manifest(manifest, want)
    if problems:
        for f, m in problems:
            print(f"::error file={f}::{m}")
        print(f"envelope-check FAILED: {len(problems)} problem(s) across the "
              f"evidence cited by {manifest}", file=sys.stderr)
        return 1
    counted = yield_count_citations(manifest)
    print(f"envelope-check OK: {total} envelope(s) cited by {manifest} "
          f"({fv} functional-verification, {total - fv - counted} "
          f"provenance-pinned) match klt {want}; {counted} yield count-entry "
          f"report(s) match sim/yield/pins.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
