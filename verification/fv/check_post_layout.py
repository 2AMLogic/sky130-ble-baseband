"""Validate the committed post-layout evidence (T1 item 7, issue #44).

    python3 verification/fv/check_post_layout.py

Standard library only, so the signoff CI job and `make lint` run it without
klt, OpenROAD, the PDK or a simulator. It fails unless:

- the record (manifests/reports/post-layout/record.json) binds the exported
  SDF to the item-2 route outputs -- the as-built netlist and the routed
  database carry the digests of the route-outputs receipt -- to the pinned
  Liberty corner (flow/sta/liberties.json), to the committed OpenRCX rules
  and to the pinned PDK revision, binds the netlist the simulator read to
  that as-built netlist (`simulation_netlist`: scalar_netlist.py's record of
  a derivation in which only net naming changed, by the committed script),
  names the clock, the corner and the
  extraction, and records the STA basis of the same OpenROAD session (worst
  setup and hold slack, violator counts) and the read_spef driver counts and the export scripts and transcript;
- every post-layout request is the one `suite.py` generates, and every
  report is the run of one of them: a well-formed klt functional-
  verification envelope with no absolute host path whose `environment.sdf`
  says `annotated: true`, at the recorded corner, on the `interconnect`
  population, with a retained delay time unit and a nonzero typical
  interconnect delay in the digest-bound export. Its ordered sources
  and canonical request digest match the inputs. Its archived build and
  simulation logs match klt's digests and contain no annotation failures;
- every run is bound to the bench, harness and trace oracles it executed
  (`oracle_digests`: captured by `run_post_layout.sh run` when each simulation
  starts, recorded under `oracle` and `runs.*.oracle_sha256`, and compared with
  the checkout's files here), so a changed assertion cannot ride on old
  reports;
- every report was produced by the pinned tools: Icarus (flow/versions.mk),
  cocotb (requirements.txt) and klt (the KLT_PIN of run_post_layout.sh);
- the ten tests of the pre-layout `top` report are each covered by exactly
  one passing report (one test, passed, none failed or skipped), with a
  failing negative control per PHY and direction for its deliberately changed word or octet;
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
import zlib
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
# The netlist the simulator reads: the routed netlist with every pin on an internal vector bit
# moved to a scalar wire (scalar_netlist.py), and the record binding the two files.
SIM_NETLIST = "flow/build/post-layout/baseband_top.scalar.v"
DERIVATION = "flow/build/post-layout/baseband_top.scalar.json"
DERIVATION_TOOL = "verification/fv/scalar_netlist.py"
DERIVATION_SCHEMA = "sky130-ble-baseband.simulation_netlist/1"
DERIVATION_ARCHIVE = "simulation_netlist.json"
SDF = "flow/build/post-layout/baseband_top.sdf"
MODELS = ["flow/build/post-layout/pdk/primitives.v", "flow/build/post-layout/pdk/sky130_fd_sc_hd.v"]
EXPORT_SCRIPTS = ("sdf_export_env.tcl", "sdf_export_run.tcl", "sdf_export.tcl")
LOG_FILES = {"build_log": "build_icarus.log", "test_log": "test_icarus.log"}
NEGATIVE_TESTS = ("top_le1m_tx", "top_le1m_rx", "top_oqpsk_tx", "top_oqpsk_rx")
GL_ENV = {"TOP_GATE_LEVEL": "1", "TOP_CLK_NS": "31.25"}
SCHEMA = "sky130-ble-baseband.post_layout/1"
# The dropped classes klt may report on this run besides the requested one;
# each is a zero-delay or simulator-side class that changes no applied delay.
ZERO_DELAY_INTERCONNECT_DROPS = ("zero_delay_alias_port_interconnect",
                                 "zero_delay_physical_only_interconnect",
                                 "zero_delay_bus_port_source_interconnect",
                                 "zero_delay_internal_bus_net_interconnect")
BENIGN_DROPPED = ("timingcheck", *ZERO_DELAY_INTERCONNECT_DROPS)
SDF_TIME_UNIT = re.compile(r"(?:1|10|100)(?:s|ms|us|ns|ps|fs)")
SDF_INTERCONNECT_TOKEN = re.compile(
    rb'"(?:[^"\\]|\\.)*"|//[^\r\n]*|/\*[\s\S]*?\*/|\(\s*(INTERCONNECT)(?=\s)'
)
SDF_INTERCONNECT_BODY = re.compile(
    rb"\s+(?:\\.|[^\s()\\])+\s+(?:\\.|[^\s()\\])+\s*((?:\([^()]*\)\s*)+)\)"
)
SDF_DELAY_VALUE = re.compile(rb"\(([^()]*)\)")


# The files whose content decides a post-layout verdict besides the netlist,
# models and SDF the request names: the bench wrapper, the integrated-top
# bench and harness, the shared RX helper, and the model and channel modules
# that produce the trace oracles. A directory entry covers its Python files
# and the traces it carries.
ORACLE_PATHS = ("verification/fv/bench_top_one.py", "verification/top", "verification/rx_common.py",
                "sim/model", "sim/channel")
ORACLE_SUFFIXES = (".py", ".json", ".npy", ".npz", ".txt", ".hex", ".csv")


def oracle_digests(root=None):
    """{repository path: sha256} of every ORACLE_PATHS file, sorted by path."""
    root = Path(ROOT if root is None else root)
    files = []
    for entry in ORACLE_PATHS:
        path = root / entry
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files += [p for p in path.rglob("*") if p.is_file() and p.suffix in ORACLE_SUFFIXES
                      and "__pycache__" not in p.parts]
    return {p.relative_to(root).as_posix(): sha256(p) for p in sorted(files)}


def oracle_sha256(digests):
    return hashlib.sha256(json.dumps(digests, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def tool_pins(root=None):
    """The pinned tool versions the evidence must carry: {icarus, cocotb, klt}."""
    root = Path(ROOT if root is None else root)
    def grep(path, pattern):
        m = re.search(pattern, (root / path).read_text(), re.M)
        return m.group(1).strip() if m else None
    return {"icarus": grep("flow/versions.mk", r"^ICARUS_VERSION *:= *(\S+)"),
            "cocotb": grep("requirements.txt", r"^cocotb==(\S+)"),
            "klt": grep("verification/fv/run_post_layout.sh", r'^KLT_PIN="klayout-tools==([^"]+)"')}


def flow_pins():
    pins = dict(re.findall(r"^(\w+) *:= *(\S+)", (ROOT / "flow/versions.mk").read_text(), re.M))
    required = {"OPENROAD_VERSION", "LIB_CORNER", "PDK_FAMILY", "PDK_VARIANT", "PDK_REV", "STD_CELL_LIB"}
    if missing := required.difference(pins):
        raise ValueError(f"flow/versions.mk is missing {', '.join(sorted(missing))}")
    return pins


def pdk_pins(pins):
    return {"family": pins["PDK_FAMILY"], "variant": pins["PDK_VARIANT"],
            "revision": pins["PDK_REV"], "cell_library": pins["STD_CELL_LIB"]}


def sha256(path, opener=open):
    h = hashlib.sha256()
    with opener(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sdf_entry(path):
    """Hash the OpenROAD export and count arcs with positive typ delay in those exact bytes."""
    data = path.read_bytes()
    total = nonzero_typ = 0
    for token in SDF_INTERCONNECT_TOKEN.finditer(data):
        if token[1] is None:
            continue  # quoted header or comment
        entry = SDF_INTERCONNECT_BODY.match(data, token.end())
        if entry is None:
            raise ValueError(f"unreadable INTERCONNECT entry at byte {token.start()}")
        total += 1
        delays = SDF_DELAY_VALUE.findall(entry[1])
        # OpenROAD emits flat delvals. A scalar applies at every corner, and
        # an omitted typ value in a min:typ:max triple supplies no typ delay.
        typical = [v.split(b":", 2)[1] if v.count(b":") == 2 else v for v in delays]
        if any(0 < float(v) < float("inf") for v in typical if v.strip()):
            nonzero_typ += 1
    return {"path": path.as_posix(), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "interconnect": {"total": total, "nonzero_typ": nonzero_typ}}


def interconnect_coverage(sdf):
    coverage = sdf.get("interconnect") if isinstance(sdf, dict) else None
    if (isinstance(coverage, dict) and is_count(coverage.get("total"))
            and is_count(coverage.get("nonzero_typ")) and coverage["nonzero_typ"] <= coverage["total"]):
        return coverage
    return None


def load(path, problems, what):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        problems.append(f"{path}: unreadable ({e}); expected {what}")
        return None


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
    elif on_disk and path.is_file() and path.stat().st_size != entry["bytes"]:
        problems.append(f"{RECORD}: {label} {entry['path']} has a different size from the record")


def archive_path(record):
    value = record.get("archive")
    if isinstance(value, str):
        path = Path(value)
        if path.parent == Path("flow/pnr/records") and path.name != "..":
            return path
    return None


def simulation_netlist_problems(record, problems, evidence_root):
    """The simulated netlist is scalar_netlist.py's derivation of the receipt-bound routed one."""
    block = record.get("simulation_netlist")
    label = f"{RECORD}: simulation_netlist"
    if not isinstance(block, dict) or block.get("schema") != DERIVATION_SCHEMA:
        problems.append(f"{label} must be the {DERIVATION_SCHEMA} record of the simulated netlist")
        return
    if block.get("routed") != record["inputs"].get("netlist"):
        problems.append(f"{label}.routed is not the routed netlist of inputs.netlist")
    derived = block.get("derived")
    if not isinstance(derived, dict) or derived.get("path") != SIM_NETLIST:
        problems.append(f"{label}.derived must be a record for {SIM_NETLIST}")
    else:
        _entry_problems("simulation_netlist.derived", derived, problems)
    tool = ROOT / DERIVATION_TOOL
    if block.get("tool") != DERIVATION_TOOL or not tool.is_file() or block.get("tool_sha256") != sha256(tool):
        problems.append(f"{label} was not derived by this checkout's {DERIVATION_TOOL}")
    digests = block.get("connectivity_sha256")
    if not isinstance(digests, dict) or not _digest(digests.get("routed")) \
            or digests.get("routed") != digests.get("derived"):
        problems.append(f"{label}.connectivity_sha256 must be one digest for both netlists")
    counts = block.get("counts")
    moved = counts.get("vector_bits_moved") if isinstance(counts, dict) else None
    if not is_count(moved) or any(counts.get(key) != moved for key in (
            "scalar_wires_added", "alias_assigns_added")) or not is_count(counts.get("pins_moved")):
        problems.append(f"{label}.counts must record one scalar wire and one alias per moved vector bit")
    archive = archive_path(record)
    if archive is not None:
        path = archive / DERIVATION_ARCHIVE
        if load(evidence_root / path, problems, "the archived derivation record") != block:
            problems.append(f"{label} differs from {path}")


def simulated_sources(record):
    """The ordered {path, sha256} entries every request compiles, or None when the record lacks them."""
    inputs, block = record.get("inputs"), record.get("simulation_netlist")
    if not isinstance(inputs, dict) or not isinstance(inputs.get("cell_models"), list) \
            or not isinstance(block, dict):
        return None
    entries = [block.get("derived"), *inputs["cell_models"]]
    if not all(isinstance(e, dict) and isinstance(e.get("path"), str) and _digest(e.get("sha256"))
               for e in entries):
        return None
    return entries


def record_problems(record, problems, evidence_root, *, allow_zero_delay=False):
    if not isinstance(record, dict):
        problems.append(f"{RECORD}: expected a record object")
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
    receipt = load(ROOT / RECEIPT, problems, "the route-outputs receipt")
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
    if not isinstance(models, list) or len(models) != len(MODELS) \
            or not all(isinstance(m, dict) for m in models) \
            or [m.get("path") for m in models] != MODELS:
        problems.append(f"{RECORD}: inputs.cell_models must record {MODELS}")
    else:
        for m in models:
            _entry_problems("inputs.cell_models", m, problems)
    simulation_netlist_problems(record, problems, evidence_root)
    try:
        pins = flow_pins()
    except (OSError, ValueError) as exc:
        problems.append(f"{RECORD}: cannot verify extraction pins: {exc}")
        return
    liberties = load(ROOT / LIBERTIES, problems, "the Liberty record")
    lib = inputs.get("liberty")
    if not isinstance(lib, dict) or not isinstance(lib.get("corner"), str) or not _digest(lib.get("sha256")):
        problems.append(f"{RECORD}: inputs.liberty must name the corner and the Liberty sha256")
    elif isinstance(liberties, dict) and liberties.get("liberties", {}).get(lib["corner"]) != "sha256:" + lib["sha256"]:
        problems.append(f"{RECORD}: inputs.liberty is not the {lib['corner']} Liberty {LIBERTIES} records")
    expected_file = f"{pins['STD_CELL_LIB']}__{pins['LIB_CORNER']}.lib"
    if not isinstance(lib, dict) or (lib.get("corner"), lib.get("file")) != (pins["LIB_CORNER"], expected_file):
        problems.append(f"{RECORD}: inputs.liberty differs from the flow/versions.mk pins")
    rules = inputs.get("rcx_rules")
    if not isinstance(rules, dict) or rules.get("path") != RULES.as_posix() or not _digest(rules.get("sha256")):
        problems.append(f"{RECORD}: inputs.rcx_rules must be {RULES.as_posix()} with its sha256")
    elif not (ROOT / RULES).is_file() or sha256(ROOT / RULES) != rules["sha256"]:
        problems.append(f"{RECORD}: {RULES} does not hash to the recorded rules sha256")
    if inputs.get("pdk") != pdk_pins(pins):
        problems.append(f"{RECORD}: inputs.pdk differs from the flow/versions.mk pins")
    if export.get("tool") != "openroad" or export.get("version") != pins["OPENROAD_VERSION"]:
        problems.append(f"{RECORD}: sdf_export tool or version differs from the OpenROAD pin")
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
            _entry_problems(f"sdf_export.{key}", entry, problems, on_disk=key != "sdf")
    sdf = export.get("sdf")
    coverage = interconnect_coverage(sdf)
    if coverage is None:
        problems.append(f"{RECORD}: sdf_export.sdf must record valid INTERCONNECT coverage")
    elif not allow_zero_delay and coverage["nonzero_typ"] == 0:
        problems.append(f"{RECORD}: sdf_export.sdf must record INTERCONNECT coverage with "
                        "at least one nonzero typical delay")
    sdf_path = ROOT / SDF
    if isinstance(sdf, dict) and sdf_path.is_file():
        try:
            actual = sdf_entry(sdf_path)
        except (OSError, ValueError) as exc:
            problems.append(f"{RECORD}: sdf_export.sdf is unreadable ({exc})")
        else:
            if actual["sha256"] != sdf.get("sha256"):
                problems.append(f"{RECORD}: sdf_export.sdf on disk does not hash to the recorded sha256")
            elif actual["bytes"] != sdf.get("bytes") or actual["interconnect"] != coverage:
                problems.append(f"{RECORD}: sdf_export.sdf size or INTERCONNECT coverage differs "
                                "from the SDF on disk")
    archive = archive_path(record)
    if archive is None:
        problems.append(f"{RECORD}: expected a run directory under flow/pnr/records")
    else:
        receipt_path = archive / "export.json"
        receipt = load(evidence_root / receipt_path, problems, "the export-time OpenROAD receipt")
        captured = export.copy()
        if isinstance(captured.get("transcript"), dict):
            captured["transcript"] = {"sha256": captured["transcript"].get("sha256")}
        if receipt != {"inputs": inputs, "sdf_export": captured}:
            problems.append(f"{RECORD}: inputs or SDF export differ from {receipt_path}")
        transcript = export.get("transcript")
        path = archive / "sdf_export.log.gz"
        if not isinstance(transcript, dict) or transcript.get("path") != str(path):
            problems.append(f"{RECORD}: expected OpenROAD transcript at {path}")
        else:
            try:
                if sha256(evidence_root / path, gzip.open) != transcript.get("sha256"):
                    problems.append(f"{path}: OpenROAD transcript digest mismatch")
            except (OSError, EOFError, zlib.error) as e:
                problems.append(f"{path}: unreadable OpenROAD transcript ({e})")
        scripts = export.get("scripts")
        for name in EXPORT_SCRIPTS:
            path = archive / name
            if not isinstance(scripts, dict) or not (evidence_root / path).is_file() \
                    or scripts.get(name) != sha256(evidence_root / path):
                problems.append(f"{path}: missing export script or digest mismatch")
        source_script = ROOT / "flow/pnr/sdf_export.tcl"
        if not source_script.is_file() or not isinstance(scripts, dict) or (
                scripts.get(source_script.name) != sha256(source_script)):
            problems.append(f"{RECORD}: archived extraction script differs from flow/pnr/sdf_export.tcl")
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


def input_problems(label, report, record, request, problems):
    """Match klt 0.10.15's resolve_run_inputs, including combined_content_hash."""
    provenance = report.get("provenance")
    if not isinstance(provenance, dict):
        problems.append(f"{label}: missing provenance")
        return
    doc = load(request, problems, "the committed klt request")
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    request_hash = hashlib.sha256(canonical).hexdigest()
    if not isinstance(doc, dict) or provenance.get("request_sha256") != request_hash:
        problems.append(f"{label}: provenance.request_sha256 differs from the canonical request")
    entries = simulated_sources(record)
    if entries is None:
        return  # reported by record_problems
    sources = [{"path": e["path"], "scope": "repo", "sha256": e["sha256"]} for e in entries]
    env = report.get("environment")
    if not isinstance(env, dict) or env.get("sources") != sources:
        problems.append(f"{label}: environment.sources differs from the ordered simulation netlist "
                        "and cell models")
    # Sorted by digest value; the build order is checked on environment.sources above.
    digests = "".join(sorted(e["sha256"] for e in entries))
    combined = "sha256:" + hashlib.sha256(digests.encode()).hexdigest()
    if provenance.get("input") != {"role": "source", "content_hash": combined}:
        problems.append(f"{label}: provenance.input differs from the recorded sources")


def deliberate_mismatch(test, message):
    if not isinstance(message, str):
        return False
    if test.endswith("_tx"):
        match = re.fullmatch(r"tx_dev word 100: got=(-?\d+) expected=(-?\d+)", message)
        return bool(match and int(match[2]) == int(match[1]) + 1)
    phy = test.split("_")[1]
    match = re.fullmatch(rf"{phy}: RX_DATA octets: got='((?:[0-9a-f]{{2}})+)' "
                         r"expected='((?:[0-9a-f]{2})+)'", message)
    if not match:
        return False
    got, expected = bytes.fromhex(match[1]), bytes.fromhex(match[2])
    return (got[0] ^ 1) == expected[0] and got[1:] == expected[1:]


def annotation_summary(sdf, export_sdf):
    dropped = sdf["dropped"]
    counts = {k: v.get("count") for k, v in dropped.items() if isinstance(v, dict)}
    summary = {"sdf_corner": sdf.get("corner"), "sdf_entries": sdf.get("entries"),
               "sdf_time_unit": sdf.get("time_unit"), "dropped": counts}
    coverage = interconnect_coverage(export_sdf)
    # The allow-listed interconnect drops have zero delay at every corner.
    zero_delay_drops = [counts.get(k, 0) for k in ZERO_DELAY_INTERCONNECT_DROPS]
    if coverage is not None and all(is_count(n) for n in zero_delay_drops):
        summary["retained_interconnect"] = coverage["total"] - sum(zero_delay_drops)
    return summary


def invocation_path(value, kind):
    """Recognize a driver-created, repository-relative invocation directory."""
    if isinstance(value, str):
        path = Path(value)
        if path.parent == Path(SDF).parent and re.fullmatch(rf"{kind}\.[a-zA-Z0-9]{{8}}", path.name):
            return path
    return None


def log_problems(label, env, run, invocation, archive, name, evidence_root, problems):
    """Re-scan both archived logs and compare their uncompressed bytes with klt's pins."""
    for key, filename in LOG_FILES.items():
        ref = env.get(key)
        source = invocation / name / filename
        if not isinstance(ref, dict) or ref.get("scope") != "repo" or ref.get("path") != str(source):
            problems.append(f"{label}: expected environment.{key} to name {source}")
            continue
        path = archive / name / (filename + ".gz")
        try:
            with gzip.open(evidence_root / path, "rb") as stream:
                digest = hashlib.sha256()
                vpi_errors = 0
                sdf_errors = 0
                for line in stream:
                    digest.update(line)
                    vpi_errors += line.count(b"VPI error:")
                    unsupported_check = line.rstrip().endswith(b": TIMINGCHECK not supported.")
                    if b"Omitting $sdf_annotate" in line or b"SDF ERROR" in line or (
                            b"SDF WARNING" in line and not unsupported_check):
                        sdf_errors += 1
        except (OSError, EOFError, zlib.error) as e:
            problems.append(f"{path}: unreadable {key} ({e})")
            continue
        if ref.get("sha256") != "sha256:" + digest.hexdigest():
            problems.append(f"{path}: {key} digest differs from the report")
        if vpi_errors or sdf_errors:
            problems.append(f"{path}: {vpi_errors} VPI errors, {sdf_errors} SDF diagnostics")
    if not is_count(run.get("vpi_errors")) or run["vpi_errors"] != 0:
        problems.append(f"{label}: evidence requires zero recorded VPI errors")


def report_problems(label, rep, record, test, positive, problems):
    """One per-test report against the record's inputs and the suite's rules."""
    problems += [f"{label}: {m}" for m in host_path_problems(rep)]
    problems += [f"{label}: {m}" for m in fv_shape_problems(rep)]
    name = test if positive else f"{test}.negative"
    input_problems(label, rep, record, ROOT / REQUESTS / f"{name}.json", problems)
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
        provenance = rep.get("provenance")
        if not isinstance(provenance, dict) or provenance.get("sdf_sha256") != digest:
            problems.append(f"{label}: provenance.sdf_sha256 differs from the recorded SDF")
        if sdf.get("corner") != "typ":
            problems.append(f"{label}: environment.sdf.corner is {sdf.get('corner')!r}, expected 'typ'")
        if sdf.get("entries") != "interconnect":
            problems.append(f"{label}: environment.sdf.entries is {sdf.get('entries')!r}, expected "
                            f"'interconnect' (the supported population on the sky130 models)")
        time_unit = sdf.get("time_unit")
        if not isinstance(time_unit, str) or not SDF_TIME_UNIT.fullmatch(time_unit):
            problems.append(f"{label}: environment.sdf.time_unit must name the retained delay unit")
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
            coverage = interconnect_coverage(sdf_record)
            retained = annotation_summary(sdf, sdf_record).get("retained_interconnect")
            if coverage is not None and retained is not None and retained < coverage["nonzero_typ"]:
                problems.append(f"{label}: reported zero-delay drops leave fewer retained INTERCONNECT "
                                "entries than the export's nonzero typical count")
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
    pins = tool_pins()
    provenance = rep.get("provenance") if isinstance(rep.get("provenance"), dict) else {}
    for what, got, want in (("environment.engine_version", env.get("engine_version"), pins["icarus"]),
                            ("environment.cocotb_version", env.get("cocotb_version"), pins["cocotb"]),
                            ("provenance.klt_version", provenance.get("klt_version"), pins["klt"])):
        if want is None or got != want:
            problems.append(f"{label}: {what} is {got!r}, expected the pinned {want!r}")
    if rep.get("engine") != "icarus":
        problems.append(f"{label}: engine is {rep.get('engine')!r}, expected 'icarus'")
    if env.get("random_seed") != 202:
        problems.append(f"{label}: random_seed is {env.get('random_seed')!r}, expected 202")
    tests = rep.get("tests") if isinstance(rep.get("tests"), list) else []
    names = [t.get("name") for t in tests if isinstance(t, dict)]
    if names != [test]:
        problems.append(f"{label}: ran {names!r}, expected exactly [{test!r}]")
    result = "passed" if positive else "failed"
    statuses = [t.get("status") if isinstance(t, dict) else None for t in tests]
    if (statuses != [result] or rep.get("status") != ("pass" if positive else "fail")
            or any(rep.get(key + "_count") != statuses.count(key) for key in ("passed", "failed", "skipped"))):
        problems.append(f"{label}: expected the one test {result} and matching summary counts")
    elif not positive and not deliberate_mismatch(test, tests[0].get("error_message")):
        problems.append(f"{label}: failed for the wrong reason; expected the deliberate {test} mismatch")


def check_evidence(evidence_root):
    """Read candidate outputs from evidence_root and the pinned inputs from the checkout."""
    problems = []
    record = load(evidence_root / RECORD, problems, "the post-layout record")
    record_problems(record, problems, evidence_root)
    if isinstance(record, dict):
        if record.get("outcome") == "attempt":
            problems.append(f"{RECORD}: an attempt cannot be cited as item-7 evidence")
        oracle = record.get("oracle")
        current = oracle_digests()
        if (not isinstance(oracle, dict) or oracle.get("files") != current
                or oracle.get("sha256") != oracle_sha256(current)
                or "verification/fv/bench_top_one.py" not in current):
            problems.append(f"{RECORD}: oracle does not match the bench, harness and trace-oracle files "
                            "of this checkout (a bench or oracle edit after the runs; re-run and re-record)")
    archive = archive_path(record) if isinstance(record, dict) else None
    invocation = invocation_path(record.get("invocation"), "run") if isinstance(record, dict) else None
    if invocation is None:
        problems.append(f"{RECORD}: expected a post-layout run invocation directory")
    export = record.get("sdf_export") if isinstance(record, dict) else None
    export_sdf = export.get("sdf") if isinstance(export, dict) else None
    rtl = load(ROOT / RTL_TOP, problems, "the pre-layout top report")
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
    if (evidence_root / REPORTS).is_dir():
        for extra in sorted(p.name for p in (evidence_root / REPORTS).glob("*.json") if p.name not in declared):
            problems.append(f"{REPORTS / extra}: committed file not declared by the post-layout record")
    for test in tests:
        entry = runs.get(test)
        if not isinstance(entry, dict):
            problems.append(f"{RECORD}: missing run for {test}")
            continue
        for kind, suffix, positive in (("positive", "", True), ("negative", ".negative", False)):
            if not positive and test not in NEGATIVE_TESTS:
                continue
            path = REPORTS / f"{test}{suffix}.json"
            report_file = evidence_root / path
            rep = load(report_file, problems, f"the {kind} post-layout report of {test}")
            run = entry.get(kind)
            if isinstance(rep, dict):
                report_problems(path, rep, record, test, positive, problems)
                if positive:
                    input_hashes[path.as_posix()] = input_content_hash(rep)
            else:
                problems.append(f"{path}: expected a functional-verification report object")
            if not isinstance(run, dict):
                problems.append(f"{RECORD}: runs.{test}.{kind} is missing")
                continue
            if run.get("report") != path.as_posix():
                problems.append(f"{RECORD}: runs.{test}.{kind}.report is {run.get('report')!r}, "
                                f"expected {path.as_posix()}")
            elif report_file.is_file() and run.get("report_sha256") != sha256(report_file):
                problems.append(f"{path}: committed bytes hash to {sha256(report_file)}, the record says "
                                f"{run.get('report_sha256')!r} (re-record the run)")
            env = rep.get("environment") if isinstance(rep, dict) else None
            if isinstance(env, dict):
                if archive is not None and invocation is not None:
                    log_problems(path, env, run, invocation, archive, test + suffix, evidence_root, problems)
                sdf = env.get("sdf")
                if isinstance(sdf, dict) and isinstance(sdf.get("dropped"), dict):
                    for key, value in annotation_summary(sdf, export_sdf).items():
                        if run.get(key) != value:
                            problems.append(f"{path}: recorded {key} differs from the report")
            want_oracle = record.get("oracle", {}).get("sha256") if isinstance(record, dict) \
                and isinstance(record.get("oracle"), dict) else None
            if not _digest(want_oracle) or run.get("oracle_sha256") != want_oracle:
                problems.append(f"{path}: the run was not captured against the recorded bench and oracle "
                                f"digest (runs.{test}.{kind}.oracle_sha256)")
            if run.get("raw_report_sha256") != run.get("report_sha256"):
                problems.append(f"{path}: raw_report_sha256 differs from the published report digest")
            request = REQUESTS / f"{test}{suffix}.json"
            if run.get("request") != request.as_posix():
                problems.append(f"{RECORD}: runs.{test}.{kind}.request is {run.get('request')!r}")
            elif not (ROOT / request).is_file():
                problems.append(f"{request}: request missing")
            elif run.get("request_sha256") != sha256(ROOT / request):
                problems.append(f"{request}: request bytes hash to {sha256(ROOT / request)}, the record says "
                                f"{run.get('request_sha256')!r}")
    manifest = load(evidence_root / MANIFEST, problems, "the block manifest")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("evidence"), dict):
        problems.append(f"{MANIFEST}: expected a block manifest with an evidence map")
    else:
        cite = manifest.get("evidence", {}).get("7")
        want = sorted((REPORTS / f"{t}.json").as_posix() for t in tests)
        files = [c.get("file") if isinstance(c, dict) else None for c in cite] if isinstance(cite, list) else []
        if len(files) != len(want) or sorted(f for f in files if isinstance(f, str)) != want:
            problems.append(f"{MANIFEST}: evidence.7 must cite exactly {want}")
        else:
            for c in cite:
                report = evidence_root / c["file"]
                if c.get("content_hash") != input_hashes.get(c["file"]):
                    problems.append(f"{MANIFEST}: evidence.7 content_hash for {report} differs from the report input")
                if report.is_file() and c.get("report_hash") != "sha256:" + sha256(report):
                    problems.append(f"{MANIFEST}: evidence.7 report_hash for {report} differs from its committed bytes")
    return problems, len(tests)


def main(argv):
    if argv == ["--oracle"]:
        print(oracle_sha256(oracle_digests()))
        return 0
    if argv:
        print(f"usage: {Path(__file__).name} [--oracle]", file=sys.stderr)
        return 2
    problems, count = check_evidence(ROOT)
    if problems:
        for p in problems:
            print(f"ERROR: {p}", file=sys.stderr)
        return 1
    print(f"post-layout OK: {count} top tests passed on the routed netlist (scalar-wire derivation) with the SDF "
          f"back-annotated (typ, interconnect entries), {len(NEGATIVE_TESTS)} negative controls failed for "
          f"the right reason, item 7 cites the {count} reports under {REPORTS}/")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
