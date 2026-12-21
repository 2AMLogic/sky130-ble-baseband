"""Validate the committed post-layout evidence (T1 item 7, issue #44).

    python3 verification/fv/check_post_layout.py

Standard library only, so the signoff CI job and `make lint` run it without
klt, OpenROAD, the PDK or a simulator. It fails unless:

- the record (manifests/reports/post-layout/record.json) binds the exported
  SDF to the item-2 route outputs -- the as-built netlist and the routed
  database carry the digests of the route-outputs receipt -- to the pinned
  Liberty corner (flow/sta/liberties.json), to the committed OpenRCX rules
  and to the pinned PDK revision, names the clock, the corner and the
  extraction, and records the STA basis of the same OpenROAD session (worst
  setup and hold slack, violator counts) and the read_spef driver counts;
- every post-layout request is the one `suite.py` generates, and every
  report is the run of one of them: a well-formed klt functional-
  verification envelope with no absolute host path whose `environment.sdf`
  says `annotated: true`, at the recorded corner, on the `interconnect`
  population, with the IOPATH entries klt set aside counted, and with the
  gate-level bench environment the request carries;
- the ten tests of the pre-layout `top` report are each covered by exactly
  one passing report (one test, passed, none failed or skipped), with a
  failing negative control per PHY and direction for the `expected=` reason;
- the block manifest cites the ten positive reports under item 7 with the
  source hash and the sha256 of their committed bytes (a
  re-run or hand edit of a report is refused here, before `klt signoff`
  grades it stale);
- an SDF, netlist or routed database that is on disk (a worker, not CI)
  hashes to the recorded digest, so a regenerated-but-unrecorded input is
  refused.
"""

import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "verification" / "fv"), str(ROOT / "flow" / "sta")]

from envelope_check import fv_shape_problems, host_path_problems, is_count  # noqa: E402

RECORD = Path("manifests/reports/post-layout/record.json")
REPORTS = Path("manifests/reports/post-layout")
REQUESTS = Path("manifests/requests/post-layout")
RECEIPT = Path("flow/pnr/records/2026-12-20/attempt9-route-outputs-artifact.json")
LIBERTIES = Path("flow/sta/liberties.json")
RULES = Path("flow/pnr/rcx_patterns.rules")
MANIFEST = Path("manifests/sky130-ble-baseband.json")
RTL_TOP = Path("manifests/reports/fv/top.json")
NETLIST = "flow/build/pnr/out/baseband_top.v"
ODB = "flow/build/pnr/out/baseband_top_route.odb"
SDF = "flow/build/post-layout/baseband_top.sdf"
MODELS = ["flow/build/post-layout/pdk/primitives.v", "flow/build/post-layout/pdk/sky130_fd_sc_hd.v"]
MODEL_COUNT = 2
NEGATIVE_TESTS = ("top_le1m_tx", "top_le1m_rx", "top_oqpsk_tx", "top_oqpsk_rx")
NEGATIVE_REASON = r"expected="
GL_ENV = {"TOP_GATE_LEVEL": "1", "TOP_CLK_NS": "31.25"}
SCHEMA = "sky130-ble-baseband.post_layout/1"
# The dropped classes klt may report on this run besides the requested one;
# each is a zero-delay or simulator-side class that changes no applied delay.
BENIGN_DROPPED = ("timingcheck", "zero_delay_alias_port_interconnect",
                  "zero_delay_physical_only_interconnect", "zero_delay_bus_port_source_interconnect")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load(path, problems, what):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        problems.append(f"{path}: unreadable ({e}); expected {what}")
        return None


def _rel(path):
    """A path as the manifest and the record spell it: repo-relative."""
    path = Path(path)
    return path.relative_to(ROOT).as_posix() if path.is_absolute() else path.as_posix()


def _digest(v):
    return isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v)


def _entry_problems(label, entry, problems, on_disk=True):
    """A {path, sha256, bytes} record: well-formed, and hashing to the file when it is on disk."""
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) \
            or not _digest(entry.get("sha256")) or not is_count(entry.get("bytes")):
        problems.append(f"{RECORD}: {label} is not a {{path, sha256, bytes}} record")
        return
    path = ROOT / entry["path"]
    if on_disk and path.is_file() and sha256(path) != entry["sha256"]:
        problems.append(f"{RECORD}: {label} {entry['path']} on disk does not hash to the recorded "
                        f"sha256 (a stale input; regenerate and re-record)")


def record_problems(record, problems):
    if record is None:
        return
    if record.get("schema") != SCHEMA:
        problems.append(f"{RECORD}: schema is {record.get('schema')!r}, expected {SCHEMA!r}")
    if record.get("route_outputs_receipt") != RECEIPT.as_posix():
        problems.append(f"{RECORD}: route_outputs_receipt is not {RECEIPT.as_posix()}")
    inputs = record.get("inputs")
    export = record.get("sdf_export")
    annotation = record.get("annotation")
    if not (isinstance(inputs, dict) and isinstance(export, dict) and isinstance(annotation, dict)):
        problems.append(f"{RECORD}: needs inputs, sdf_export and annotation blocks")
        return
    receipt = load(RECEIPT, problems, "the route-outputs receipt")
    by_name = {e.get("name"): e for e in receipt.get("entries", [])} if isinstance(receipt, dict) else {}
    for key, name, path in (("netlist", NETLIST, NETLIST), ("odb", ODB, ODB)):
        entry, want = inputs.get(key), by_name.get(name)
        if not isinstance(entry, dict) or not _digest(entry.get("sha256")) \
                or not is_count(entry.get("bytes")) or entry.get("path") != path:
            problems.append(f"{RECORD}: inputs.{key} must be a {{path, sha256, bytes}} record for {path}")
            continue
        _entry_problems(f"inputs.{key}", entry, problems)
        if want is None:
            problems.append(f"{RECEIPT}: names no {name}")
        elif (entry["sha256"], entry["bytes"]) != (want.get("sha256"), want.get("size")):
            problems.append(f"{RECORD}: inputs.{key} is not the bytes {RECEIPT} names for {name}")
    models = inputs.get("cell_models")
    if not isinstance(models, list) or len(models) != MODEL_COUNT \
            or not all(isinstance(m, dict) for m in models) \
            or [m.get("path") for m in models] != MODELS:
        problems.append(f"{RECORD}: inputs.cell_models must record {MODELS}")
    else:
        for m in models:
            _entry_problems("inputs.cell_models", m, problems)
    liberties = load(LIBERTIES, problems, "the Liberty record")
    lib = inputs.get("liberty")
    if not isinstance(lib, dict) or not isinstance(lib.get("corner"), str) or not _digest(lib.get("sha256")):
        problems.append(f"{RECORD}: inputs.liberty must name the corner and the Liberty sha256")
    elif isinstance(liberties, dict) and liberties.get("liberties", {}).get(lib["corner"]) != "sha256:" + lib["sha256"]:
        problems.append(f"{RECORD}: inputs.liberty is not the {lib['corner']} Liberty {LIBERTIES} records")
    rules = inputs.get("rcx_rules")
    if not isinstance(rules, dict) or rules.get("path") != RULES.as_posix() or not _digest(rules.get("sha256")):
        problems.append(f"{RECORD}: inputs.rcx_rules must be {RULES.as_posix()} with its sha256")
    elif (ROOT / RULES).is_file() and sha256(ROOT / RULES) != rules["sha256"]:
        problems.append(f"{RECORD}: {RULES} does not hash to the recorded rules sha256")
    pdk = inputs.get("pdk")
    if not isinstance(pdk, dict) or not isinstance(pdk.get("revision"), str) \
            or pdk.get("variant") != "sky130A" or pdk.get("cell_library") != "sky130_fd_sc_hd":
        problems.append(f"{RECORD}: inputs.pdk must name the sky130A revision and cell library")
    if not isinstance(export.get("tool"), str) or not isinstance(export.get("version"), str):
        problems.append(f"{RECORD}: sdf_export must name the exporting tool and version")
    if not isinstance(lib, dict) or export.get("corner") != lib.get("corner"):
        problems.append(f"{RECORD}: sdf_export.corner is not the Liberty corner")
    if export.get("clock_period_ns") != 31.25 or export.get("propagated_clock") is not True \
            or not isinstance(export.get("setup_uncertainty_ns"), (int, float)):
        problems.append(f"{RECORD}: sdf_export must record the 31.25 ns clock, its setup uncertainty "
                        f"and the propagated clock")
    if not isinstance(export.get("extraction"), str) or not isinstance(export.get("script"), str):
        problems.append(f"{RECORD}: sdf_export must name the extraction and the script")
    for key, path in (("spef", "flow/build/post-layout/baseband_top.spef"), ("sdf", SDF)):
        entry = export.get(key)
        if not isinstance(entry, dict) or entry.get("path") != path:
            problems.append(f"{RECORD}: sdf_export.{key} must be a record for {path}")
        else:
            _entry_problems(f"sdf_export.{key}", entry, problems)
    transcript = export.get("transcript")
    if not isinstance(transcript, dict) or not isinstance(transcript.get("path"), str) \
            or not _digest(transcript.get("sha256")):
        problems.append(f"{RECORD}: sdf_export.transcript must record the OpenROAD transcript's path and sha256")
    else:
        path = ROOT / transcript["path"]
        if not path.is_file():
            problems.append(f"{RECORD}: OpenROAD transcript {transcript['path']!r} is missing")
        else:
            data = path.read_bytes()
            data = gzip.decompress(data) if path.suffix == ".gz" else data
            if hashlib.sha256(data).hexdigest() != transcript["sha256"]:
                problems.append(f"{RECORD}: OpenROAD transcript {transcript['path']} does not hash to "
                                f"the recorded sha256")
    basis = export.get("sta_basis")
    if not isinstance(basis, dict):
        problems.append(f"{RECORD}: sdf_export.sta_basis is missing")
    else:
        for key in ("setup_worst_slack_ns", "hold_worst_slack_ns", "setup_tns_ns", "hold_tns_ns"):
            if isinstance(basis.get(key), bool) or not isinstance(basis.get(key), (int, float)):
                problems.append(f"{RECORD}: sdf_export.sta_basis.{key} must be a number")
        for key in ("setup_violators", "hold_violators"):
            if not is_count(basis.get(key)):
                problems.append(f"{RECORD}: sdf_export.sta_basis.{key} must be a count")
    counts = export.get("parasitic_annotation")
    if not isinstance(counts, dict) or not all(is_count(counts.get(k)) for k in (
            "unannotated_drivers", "partially_unannotated_drivers")):
        problems.append(f"{RECORD}: sdf_export.parasitic_annotation must record the read_spef driver counts")
    if annotation.get("corner") != "typ" or annotation.get("entries") != "interconnect" \
            or not isinstance(annotation.get("why"), str) or not annotation["why"].strip():
        problems.append(f"{RECORD}: annotation must record the typ corner, the interconnect population "
                        f"and why")


def input_content_hash(report):
    provenance = report.get("provenance")
    source = provenance.get("input") if isinstance(provenance, dict) else None
    return source.get("content_hash") if isinstance(source, dict) else None


def report_problems(label, rep, record, test, positive, problems):
    """One per-test report against the record's inputs and the suite's rules."""
    problems += [f"{label}: {m}" for m in host_path_problems(rep)]
    problems += [f"{label}: {m}" for m in fv_shape_problems(rep)]
    input_hash = input_content_hash(rep)
    if not isinstance(input_hash, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", input_hash):
        problems.append(f"{label}: invalid provenance.input.content_hash")
    env = rep.get("environment") if isinstance(rep.get("environment"), dict) else {}
    sdf = env.get("sdf")
    if not isinstance(sdf, dict):
        problems.append(f"{label}: environment.sdf is {sdf!r}, expected an annotated run's block")
    else:
        if sdf.get("annotated") is not True:
            problems.append(f"{label}: environment.sdf.annotated is {sdf.get('annotated')!r}, expected "
                            f"true (a zero-delay run is not post-layout evidence)")
        export = record.get("sdf_export")
        sdf_record = export.get("sdf") if isinstance(export, dict) else None
        digest = sdf_record.get("sha256") if isinstance(sdf_record, dict) else None
        expected_file = {"path": SDF, "scope": "repo", "sha256": f"sha256:{digest}"}
        if not _digest(digest) or sdf.get("file") != expected_file:
            problems.append(f"{label}: environment.sdf.file does not match the recorded SDF path and digest")
        if sdf.get("corner") != "typ":
            problems.append(f"{label}: environment.sdf.corner is {sdf.get('corner')!r}, expected 'typ'")
        if sdf.get("entries") != "interconnect":
            problems.append(f"{label}: environment.sdf.entries is {sdf.get('entries')!r}, expected "
                            f"'interconnect' (the supported population on the sky130 models)")
        dropped = sdf.get("dropped")
        if not isinstance(dropped, dict):
            problems.append(f"{label}: environment.sdf.dropped is {dropped!r}, expected an object")
        else:
            iopath = dropped.get("iopath_interconnect_only")
            if not isinstance(iopath, dict) or not is_count(iopath.get("count")) or iopath["count"] < 1:
                problems.append(f"{label}: environment.sdf.dropped.iopath_interconnect_only must count "
                                f"the set-aside IOPATH entries")
            for cls, entry in dropped.items():
                if cls != "iopath_interconnect_only" and cls not in BENIGN_DROPPED:
                    problems.append(f"{label}: environment.sdf.dropped carries {cls!r}, a class that "
                                    f"changes or hides delay")
                elif cls != "iopath_interconnect_only" and (not isinstance(entry, dict) or not is_count(entry.get("count"))):
                    problems.append(f"{label}: environment.sdf.dropped.{cls} has no count")
    got_env = env.get("env") if isinstance(env.get("env"), dict) else {}
    for key, want in {**GL_ENV, "TOP_TEST": test}.items():
        if got_env.get(key) != want:
            problems.append(f"{label}: environment.env.{key} is {got_env.get(key)!r}, expected {want!r}")
    if positive and got_env.get("TOP_NEGATIVE") == "1":
        problems.append(f"{label}: a positive report ran with TOP_NEGATIVE=1")
    if not positive and got_env.get("TOP_NEGATIVE") != "1":
        problems.append(f"{label}: the negative control ran without TOP_NEGATIVE=1")
    if rep.get("hdl_toplevel") != "baseband_top" or rep.get("testbench") != "bench_top_one":
        problems.append(f"{label}: not the baseband_top / bench_top_one run")
    if rep.get("engine") != "icarus":
        problems.append(f"{label}: engine is {rep.get('engine')!r}, expected 'icarus'")
    if env.get("random_seed") != 202:
        problems.append(f"{label}: random_seed is {env.get('random_seed')!r}, expected 202")
    tests = rep.get("tests") if isinstance(rep.get("tests"), list) else []
    names = [t.get("name") for t in tests if isinstance(t, dict)]
    if names != [test]:
        problems.append(f"{label}: ran {names!r}, expected exactly [{test!r}]")
    if positive:
        if rep.get("status") != "pass" or rep.get("passed_count") != 1 or rep.get("failed_count") != 0 \
                or rep.get("skipped_count") != 0:
            problems.append(f"{label}: status {rep.get('status')!r}, {rep.get('passed_count')} passed, "
                            f"{rep.get('failed_count')} failed, {rep.get('skipped_count')} skipped; "
                            f"expected the one test passed, none failed or skipped")
    else:
        if rep.get("status") != "fail" or rep.get("passed_count") != 0:
            problems.append(f"{label}: status {rep.get('status')!r}, {rep.get('passed_count')} passed; "
                            f"expected 'fail' with nothing passed (the negative control detected nothing)")
        failed = [t for t in tests if isinstance(t, dict) and t.get("status") == "failed"]
        if not failed or not all(isinstance(t.get("error_message"), str)
                                 and re.search(NEGATIVE_REASON, t["error_message"]) for t in failed):
            problems.append(f"{label}: failed for the wrong reason; no error_message matches {NEGATIVE_REASON!r}")


def main(argv):
    if argv:
        print(f"usage: {Path(__file__).name}", file=sys.stderr)
        return 2
    problems = []
    record = load(RECORD, problems, "the post-layout record")
    record_problems(record, problems)
    rtl = load(RTL_TOP, problems, "the pre-layout top report")
    tests = [t.get("name") for t in rtl.get("tests", [])] if isinstance(rtl, dict) else []
    if len(tests) < 1 or len(set(tests)) != len(tests):
        problems.append(f"{RTL_TOP}: carries {tests!r}, expected distinct test names")
    runs = record.get("runs") if isinstance(record, dict) else None
    if not isinstance(runs, dict) or sorted(runs) != sorted(tests):
        problems.append(f"{RECORD}: runs must record exactly the pre-layout top tests {sorted(tests)!r}")
        runs = {}
    if not set(NEGATIVE_TESTS).issubset(tests):
        problems.append(f"{RTL_TOP}: missing top tests for the required PHY negative controls")
    declared = {f"{t}.json" for t in tests} | {f"{t}.negative.json" for t in NEGATIVE_TESTS} | {"record.json"}
    input_hashes = {}
    if REPORTS.is_dir():
        for extra in sorted(p.name for p in REPORTS.glob("*.json") if p.name not in declared):
            problems.append(f"{REPORTS / extra}: committed file not declared by the post-layout record")
    for test in tests:
        entry = runs.get(test)
        if not isinstance(entry, dict):
            continue
        for kind, suffix, positive in (("positive", "", True), ("negative", ".negative", False)):
            if not positive and test not in NEGATIVE_TESTS:
                continue
            path = REPORTS / f"{test}{suffix}.json"
            rep = load(path, problems, f"the {kind} post-layout report of {test}")
            run = entry.get(kind)
            if isinstance(rep, dict):
                report_problems(path, rep, record, test, positive, problems)
                if positive:
                    input_hashes[_rel(path)] = input_content_hash(rep)
            elif rep is not None:
                problems.append(f"{path}: expected a functional-verification report object")
            if not isinstance(run, dict):
                problems.append(f"{RECORD}: runs.{test}.{kind} is missing")
                continue
            if run.get("report") != _rel(path):
                problems.append(f"{RECORD}: runs.{test}.{kind}.report is {run.get('report')!r}, "
                                f"expected {_rel(path)}")
            elif path.is_file() and run.get("report_sha256") != sha256(path):
                problems.append(f"{path}: committed bytes hash to {sha256(path)}, the record says "
                                f"{run.get('report_sha256')!r} (re-record the run)")
            if not _digest(run.get("raw_report_sha256")) or not _digest(run.get("request_sha256")) \
                    or not is_count(run.get("vpi_errors")) or not isinstance(run.get("dropped"), dict):
                problems.append(f"{RECORD}: runs.{test}.{kind} must record raw_report_sha256, "
                                f"request_sha256, vpi_errors and dropped")
            request = REQUESTS / f"{test}{suffix}.json"
            if run.get("request") != _rel(request):
                problems.append(f"{RECORD}: runs.{test}.{kind}.request is {run.get('request')!r}")
            elif not request.is_file():
                problems.append(f"{request}: request missing")
            elif run.get("request_sha256") != sha256(request):
                problems.append(f"{request}: request bytes hash to {sha256(request)}, the record says "
                                f"{run.get('request_sha256')!r}")
    manifest = load(MANIFEST, problems, "the block manifest")
    if isinstance(manifest, dict):
        cite = manifest.get("evidence", {}).get("7")
        want = sorted(_rel(REPORTS / f"{t}.json") for t in tests)
        files = [c.get("file") if isinstance(c, dict) else None for c in cite] if isinstance(cite, list) else []
        if len(files) != len(want) or sorted(f for f in files if isinstance(f, str)) != want:
            problems.append(f"{MANIFEST}: evidence.7 must cite exactly {want}")
        else:
            for c in cite:
                report = ROOT / c["file"]
                if c.get("content_hash") != input_hashes.get(c["file"]):
                    problems.append(f"{MANIFEST}: evidence.7 content_hash for {report} differs from the report input")
                if report.is_file() and c.get("report_hash") != "sha256:" + sha256(report):
                    problems.append(f"{MANIFEST}: evidence.7 report_hash for {report} differs from its committed bytes")
    if problems:
        for p in problems:
            print(f"ERROR: {p}", file=sys.stderr)
        return 1
    print(f"post-layout OK: {len(tests)} top tests passed on the routed netlist with the SDF "
          f"back-annotated (typ, interconnect entries), {len(NEGATIVE_TESTS)} negative controls failed for "
          f"the right reason, item 7 cites the {len(tests)} reports under {REPORTS}/")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
