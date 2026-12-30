"""Pin the electrical-check evidence of the committed STA reports.

    flow/sta/electrical_check.py

`sta_check.py` grades timing and does not read `electrical_checks`. This holds
each committed report under `manifests/reports/sta/` to the coverage and
violation count `flow/sta/electrical.json` records per corner and class, so a
tool bump or rerun that changes either fails until that file is edited in the
same diff. It does not grade the violations. Read-only and stdlib-only.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PINS = Path("flow/sta/electrical.json")
REPORTS = Path("manifests/reports/sta")
CLASSES = ("max_transition", "max_capacitance", "min_pulse_width", "min_period")


def observed(report):
    """{corner: {class: [coverage, violation_count]}} of one report."""
    result = {}
    for corner in report["corners"]:
        checks = corner.get("electrical_checks") or {}
        result[corner["corner"]] = {
            name: [(checks.get(name) or {}).get("coverage"), (checks.get(name) or {}).get("violation_count")]
            for name in CLASSES
        }
    return result


def differences(report, pinned):
    """One message per corner and class where the report and its pin disagree."""
    found = observed(report)
    return [f"{corner} {name}: report has {found.get(corner, {}).get(name)}, "
            f"pinned {pinned.get(corner, {}).get(name)}"
            for corner in sorted(found.keys() | pinned.keys())
            for name in CLASSES
            if found.get(corner, {}).get(name) != pinned.get(corner, {}).get(name)]


def main():
    pins = json.loads((ROOT / PINS).read_text())
    stems = {path.stem for path in (ROOT / REPORTS).glob("*.json")}
    problems = [f"{stem}: present in only one of {REPORTS}/ and {PINS}" for stem in sorted(stems ^ pins.keys())]
    for stem in sorted(stems & pins.keys()):
        report = json.loads((ROOT / REPORTS / f"{stem}.json").read_text())
        problems += [f"{stem}: {message}" for message in differences(report, pins[stem])]
    if problems:
        sys.exit(f"ERROR: STA electrical checks differ from {PINS}:\n" + "\n".join(problems))
    print(f"STA electrical checks match {PINS}: {', '.join(sorted(stems))}")


if __name__ == "__main__":
    main()
