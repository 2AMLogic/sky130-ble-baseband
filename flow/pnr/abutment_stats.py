"""Run lengths of touching non-tap, non-clock cells per row of a placed DEF.

    python3 flow/pnr/abutment_stats.py ROUTED_OR_PLACED_DEF CELL_LEF
"""
import collections
import re
import sys
from itertools import pairwise
from pathlib import Path

def_path, lef_path = map(Path, sys.argv[1:])
size = {}
macro = None
with lef_path.open() as lef:
    for line in lef:
        if line.startswith("MACRO "):
            macro = line.split()[1]
        elif line.startswith("  SIZE ") and macro:
            size[macro] = float(line.split()[1])
            macro = None
text = def_path.read_text()
m = re.search(r"COMPONENTS (\d+) ;(.*?)END COMPONENTS", text, re.DOTALL)
rows = collections.defaultdict(list)
for master, x, y in re.findall(r"-\s+\S+\s+(\S+)\s+\+ PLACED \( (\d+) (\d+) \)", m.group(2)):
    if master.endswith("tapvpwrvgnd_1") or any(kind in master for kind in ("fill", "clkbuf", "clkload", "dlycell")):
        continue
    rows[int(y)].append((int(x), round(size[master] * 1000)))

run_hist = collections.Counter()
for cells in rows.values():
    cells.sort()
    length = 1
    for (x, width), (next_x, _) in pairwise(cells):
        if next_x - (x + width) <= 5:
            length += 1
        else:
            run_hist[length] += 1
            length = 1
    run_hist[length] += 1

n = sum(map(len, rows.values()))
if sum(length * count for length, count in run_hist.items()) != n:
    sys.exit("run lengths do not account for every included cell")
# Every adjacent pair contributes one left contact and one right contact.
contacts = sum((length - 1) * count for length, count in run_hist.items())
both = sum((length - 2) * count for length, count in run_hist.items() if length > 2)


def fraction(count):
    return count / n if n else 0.0


print("signal/other non-tap instances", n)
print(f"cells {n}: abutted both sides {fraction(both):.1%}, left {fraction(contacts):.1%}, "
      f"right {fraction(contacts):.1%}, isolated {fraction(run_hist[1]):.1%}")
for lo, hi in ((1, 1), (2, 4), (5, 9), (10, 19), (20, 49), (50, None)):
    selected = {length: count for length, count in run_hist.items() if length >= lo and (hi is None or length <= hi)}
    cell_count = sum(length * count for length, count in selected.items())
    label = f"{lo}-{hi}" if hi else f"{lo}+"
    print(f"runs of {label} cells: {sum(selected.values())} runs, {fraction(cell_count):.1%} of cells")
long_runs = sorted(length for length in run_hist.elements() if length >= 50)
print(f"long runs (>=50 cells): {len(long_runs)} covering {fraction(sum(long_runs)):.1%} of cells; "
      f"sample run lengths {long_runs[-10:]}")
