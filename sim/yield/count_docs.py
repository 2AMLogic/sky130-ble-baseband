#!/usr/bin/env python3
"""Item 6 `klt yield` count documents from the committed sweep results (#395).

    python3 sim/yield/count_docs.py --write   # regenerate the count documents
    python3 sim/yield/count_docs.py --check   # documents and reports vs results

Stdlib only: `--check` runs in CI without klayout-tools or its yield extension.
The reports themselves are rebuilt by `sim/yield/build_reports.sh`.

One document and one report per spec row. A row is graded only at its ratified
operating point (`rows[row].ebn0_db` / `snr_db`), one count entry per grid point,
excluding the negative control and out-of-spec points. Each entry carries the
run's negative control as a separate population.
"""

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC_DIR = "sim/yield"
REPORT_DIR = "manifests/reports/yield"
PINS = json.loads((ROOT / DOC_DIR / "pins.json").read_text())
MANIFEST = "manifests/sky130-ble-baseband.json"

LE1M_RESULT = "sim/results/2026-11-15-8bdc8843f6f8/ber.json"
PER_RESULT = "sim/results/2026-11-14-1564a0ec0cfb/per.json"
LE1M_ROWS = ("le1m_uniform", "le1m_cfo", "le1m_drift", "le1m_clock")
PER_ROWS = ("per_snr", "per_cfo", "per_clock")
ROWS = LE1M_ROWS + PER_ROWS
#: Counts sitting exactly on a limit: the strict comparisons must fail.
BOUNDARY_DOC = f"{DOC_DIR}/controls/strict_limit.counts.json"
BOUNDARY_REPORT = f"{DOC_DIR}/controls/strict_limit.report.json"
#: The sweeps' payload length that takes `max_length_packet_cap`.
MAX_OCTETS = {"payload_octets": 255, "psdu_octets": 127}


def doc_path(row):
    return f"{DOC_DIR}/{row}.counts.json"


def report_path(row):
    return f"{REPORT_DIR}/{row}.json"


def result_path(row):
    return LE1M_RESULT if row in LE1M_ROWS else PER_RESULT


def criterion(name, unit, numerator, denominator, statistic, comparator, threshold):
    return {"name": name, "unit": unit, "numerator": numerator,
            "denominator": denominator, "statistic": statistic,
            "comparator": comparator, "threshold": threshold}


def criteria(row, p):
    if row in LE1M_ROWS:  # decisions 0009 and 0011
        return [
            criterion("ber", "bit", p["errors"], p["bits"],
                      "upper_bound", "<=", 0.001),
            criterion("packet_loss", "packet",
                      p["sync_misses"] + p["undelivered_packets"], p["packets"],
                      "observed", "<=", 0.01),
        ]
    return [criterion("per", "packet", p["errors"], p["packets"],
                      "upper_bound", "<", 0.01)]


def control_point(result):
    found = [p for p in result["points"] if p["negative_control"]]
    if len(found) != 1:
        raise ValueError(f"expected one negative-control point, found {len(found)}")
    return found[0]


def control(row, result):
    p = control_point(result)
    imp = p["impairments"]
    what = (f"out-of-spec control, CFO {imp['cfo_hz'] / 1000:g} kHz, "
            f"point_index {p['point_index']}")
    if row in LE1M_ROWS:
        lost = p["sync_misses"] + p["undelivered_packets"]
        return {"unit": "bit", "numerator": p["errors"], "denominator": p["bits"],
                "description": f"{what}; packet loss {lost}/{p['packets']}"}
    return {"unit": "packet", "numerator": p["errors"],
            "denominator": p["packets"], "description": what}


def graded_points(row, result):
    key = "ebn0_db" if row in LE1M_ROWS else "snr_db"
    target = result["rows"][row][key]
    points = [p for p in result["points"]
              if p["row_id"] == row and p[key] == target
              and not p["negative_control"] and not p["out_of_spec"]]
    declared = result["rows"][row]["points"]
    if not points or len(points) != declared:
        raise ValueError(f"{row}: {len(points)} graded points, "
                         f"the result file declares {declared}")
    return points


def stop(result, p):
    imp = p["impairments"]
    longest = any(imp.get(k) == v for k, v in MAX_OCTETS.items())
    cap = result["stop_rule"]["max_length_packet_cap" if longest else "packet_cap"]
    outcome = {"errors": "stopped", "packet_cap": "capped"}[p["stopped_by"]]
    return {"outcome": outcome, "cap": cap}


def build_document(row, result):
    return {
        "provenance": {
            "seed": result["base_seed"],
            "rng": f"{result['prng']['family']} (numpy {result['prng']['numpy_version']})",
            "corner_matrix": [],
            "label": result["label"],
            "result_file": result_path(row),
            "builder": {"klayout_tools": PINS["klayout_tools"],
                        "yield_source_commit": PINS["yield_source_commit"]},
        },
        "measurements": [
            {
                "name": f"{row}/point{p['point_index']:03d}",
                # A string: sweep seeds exceed i64 (klayout-tools#11110).
                "seed": str(p["seed"]),
                "stop": stop(result, p),
                "criteria": criteria(row, p),
                "negative_control": control(row, result),
            }
            for p in graded_points(row, result)
        ],
    }


def render(document):
    return json.dumps(document, indent=2) + "\n"


def load(root, rel):
    return json.loads((Path(root) / rel).read_text())


def met(value, comparator, threshold):
    return {"<": value < threshold, "<=": value <= threshold,
            ">": value > threshold, ">=": value >= threshold}[comparator]


def document_problems(row, document, result):
    expected = build_document(row, result)
    if document == expected:
        return []
    names = [m.get("name") for m in document.get("measurements", [])]
    want = [m["name"] for m in expected["measurements"]]
    if names != want:
        return [f"graded point set differs from {result_path(row)}: "
                f"missing {sorted(set(want) - set(names))}, "
                f"extra {sorted(set(names) - set(want))}"]
    bad = [m["name"] for m, e in zip(document["measurements"], expected["measurements"])
           if m != e]
    return [f"differs from {result_path(row)} at {bad or 'run-level fields'}"]


def report_problems(row, report, document, result):
    """Messages naming every way `report` is not the report of `document`."""
    problems = []
    source = report.get("source") or {}
    if report.get("samples") != doc_path(row):
        problems.append(f"samples is {report.get('samples')!r}, not {doc_path(row)!r}")
    if source.get("provenance") != document["provenance"]:
        problems.append("source.provenance differs from the count document")
    ops = report.get("operating_points") or []
    if [o.get("name") for o in ops] != [m["name"] for m in document["measurements"]]:
        return problems + ["operating points differ from the count document"]
    points = graded_points(row, result)
    any_failed = False
    uppers = []
    for op, entry, point in zip(ops, document["measurements"], points):
        name = entry["name"]
        for key in ("seed", "stop"):
            if op.get(key) != entry[key]:
                problems.append(f"{name}: {key} differs from the count document")
        got = op.get("criteria") or []
        if len(got) != len(entry["criteria"]):
            problems.append(f"{name}: criteria count differs from the count document")
            continue
        failed = False
        for g, c in zip(got, entry["criteria"]):
            if any(g.get(k) != v for k, v in c.items()):
                problems.append(f"{name}/{c['name']}: counts or limit differ "
                                "from the count document")
                continue
            interval = g["estimate"]["confidence_interval"]
            value = {"observed": c["numerator"] / c["denominator"],
                     "upper_bound": interval["high"]}[c["statistic"]]
            passed = met(g["value"], c["comparator"], c["threshold"])
            failed |= not passed
            if g["value"] != value or g["verdict"] != ("pass" if passed else "fail"):
                problems.append(f"{name}/{c['name']}: value or verdict inconsistent")
        any_failed |= failed
        if op.get("status") != ("fail" if failed else "pass"):
            problems.append(f"{name}: status inconsistent with its criteria")
        # The first criterion is the error rate the sweep put an interval on.
        first = got[0]["estimate"]["confidence_interval"]
        uppers.append(first["high"])
        for end, key in (("low", "cp_lower"), ("high", "cp_upper")):
            if not math.isclose(first[end], point[key], rel_tol=1e-8, abs_tol=1e-12):
                problems.append(f"{name}: interval {end} {first[end]!r} does not "
                                f"agree with {key} {point[key]!r}")
        nc = op.get("negative_control") or {}
        if any(nc.get(k) != v for k, v in entry["negative_control"].items()):
            problems.append(f"{name}: negative control differs from the result file")
    worst = result["rows"][row]["worst_cp_upper"]
    if uppers and not math.isclose(max(uppers), worst, rel_tol=1e-8):
        problems.append(f"largest upper bound {max(uppers)!r} does not agree "
                        f"with worst_cp_upper {worst!r}")
    if report.get("status") != ("fail" if any_failed else "pass"):
        problems.append("report status inconsistent with its criteria")
    return problems


def control_fails(row, result):
    """The control population must miss the row's error-rate limit."""
    nc = control(row, result)
    limit = criteria(row, control_point(result))[0]
    # The exact upper bound is never below the observed fraction.
    return not met(nc["numerator"] / nc["denominator"],
                   limit["comparator"], limit["threshold"])


def boundary_problems(document, report):
    """The recorded `klt yield` run on counts exactly at a limit."""
    want = document["measurements"][0]["criteria"]
    ops = report.get("operating_points") or [{}]
    got = ops[0].get("criteria") or []
    if len(got) != len(want) or not want:
        return ["strict-limit control: report does not match its document"]
    problems = []
    for g, c in zip(got, want):
        expected = "fail" if c["comparator"] == "<" else "pass"
        if (any(g.get(k) != v for k, v in c.items())
                or g.get("value") != c["threshold"] or g.get("verdict") != expected):
            problems.append(f"strict-limit control {c['name']}: expected a value "
                            f"equal to the limit and verdict {expected!r}")
    return problems


def check(root=ROOT):
    problems = []
    for row in ROWS:
        result = load(root, result_path(row))
        try:
            document = load(root, doc_path(row))
            report = load(root, report_path(row))
        except (OSError, ValueError) as e:
            problems.append(f"{row}: unreadable ({e})")
            continue
        found = document_problems(row, document, result)
        if not found:
            found = report_problems(row, report, document, result)
        if not control_fails(row, result):
            found.append("negative control meets the error-rate limit")
        problems += [f"{row}: {m}" for m in found]
    problems += boundary_problems(load(root, BOUNDARY_DOC),
                                  load(root, BOUNDARY_REPORT))
    cited = load(root, MANIFEST).get("evidence", {}).get("6", [])
    got = sorted((e.get("file"), tuple(e.get("rows", []))) for e in cited)
    want = sorted((report_path(r), (r,)) for r in ROWS)
    if got != want:
        problems.append(f"{MANIFEST}: item 6 does not cite one report per row")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if args.write:
        for row in ROWS:
            document = build_document(row, load(ROOT, result_path(row)))
            (ROOT / doc_path(row)).write_text(render(document))
        return 0
    problems = check()
    for m in problems:
        print(f"::error::{m}")
    if problems:
        print(f"yield-check FAILED: {len(problems)} problem(s)", file=sys.stderr)
        return 1
    print(f"yield-check OK: {len(ROWS)} count documents and reports match the results")
    return 0


if __name__ == "__main__":
    sys.exit(main())
