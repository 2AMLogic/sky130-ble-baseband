"""$sdf_annotate progress of a pilot, from the simulator samples of its pilot.json (issue #44).

    python3 annotation_progress.py PILOT_JSON SDF

Each sample of the pilot record holds the simulator's CPU time and its read
offset in the SDF it is annotating (SDF: the file of that name the run was
given, klt_sdf_safe.sdf of the invocation). The offset is turned into the
number of INTERCONNECT entries that start before it. This prints entries read
against CPU time, the CPU time per entry over each tenth of the observed
range, and a least-squares fit cpu = c + a*n + b*n^2 with its value at the
last entry of the file. That last number is an extrapolation, not a
measurement.
"""

import bisect
import json
import re
import sys


def seconds(cpu_time):
    days, _, clock = cpu_time.rpartition("-")
    h, m, s = (int(part) for part in clock.split(":"))
    return (int(days or 0) * 24 + h) * 3600 + m * 60 + s


def fit(points):
    """Least-squares c, a, b of y = c + a*x + b*x^2."""
    sums = [sum(x ** k for x, _ in points) for k in range(5)]
    rhs = [sum(y * x ** k for x, y in points) for k in range(3)]
    rows = [[sums[i + j] for j in range(3)] + [rhs[i]] for i in range(3)]
    for i in range(3):
        rows[i] = [value / rows[i][i] for value in rows[i]]
        for j in range(3):
            if j != i:
                rows[j] = [value - rows[j][i] * lead for value, lead in zip(rows[j], rows[i])]
    return rows[0][3], rows[1][3], rows[2][3]


def main(pilot_json, sdf):
    pilot = json.load(open(pilot_json))
    samples = [(seconds(s["cpu_time"]), s["sdf"]) for s in pilot["simulator_samples"] if s.get("sdf")]
    files = sorted({s["file"] for _, s in samples})
    name = files[0]
    starts = [m.start() for m in re.finditer(rb"\(INTERCONNECT ", open(sdf, "rb").read())]
    size = next(s["bytes"] for _, s in samples if s["file"] == name)
    points = [(bisect.bisect_left(starts, s["offset"]), cpu, s["offset"]) for cpu, s in samples
              if s["file"] == name]
    print(f"pilot: outcome {pilot['outcome']}, budget {pilot['budget_s']} s, simulator "
          f"{pilot['stages']['simulator_s']} s, annotation finished: {pilot['stages']['annotation_finished']}; "
          f"SDF files seen open: {files}")
    print(f"{name}: {size} bytes, {len(starts)} INTERCONNECT entries; {len(points)} samples")
    print("cpu_s  entries_read  of_entries  offset_bytes  of_bytes")
    step = max(1, len(points) // 12)
    for n, cpu, offset in points[::step] + ([points[-1]] if (len(points) - 1) % step else []):
        print(f"{cpu:5d}  {n:12d}  {n / len(starts):10.3f}  {offset:12d}  {offset / size:8.3f}")
    last = points[-1][0]
    print("cpu milliseconds per entry over each tenth of the entries read:")
    for k in range(10):
        low, high = last * k / 10, last * (k + 1) / 10
        inside = [p for p in points if low <= p[0] <= high]
        if len(inside) >= 2 and inside[-1][0] > inside[0][0]:
            rate = 1000 * (inside[-1][1] - inside[0][1]) / (inside[-1][0] - inside[0][0])
            print(f"  {int(low):7d}..{int(high):7d}: {rate:6.1f}")
    c, a, b = fit([(n / 1000, cpu) for n, cpu, _ in points])
    total = len(starts) / 1000
    print(f"fit cpu_s = {c:.1f} + {a:.3f}*k + {b:.5f}*k^2 (k = thousands of entries); at all "
          f"{len(starts)} entries: {c + a * total + b * total * total:.0f} s (extrapolated)")


if __name__ == "__main__":
    main(*sys.argv[1:])
