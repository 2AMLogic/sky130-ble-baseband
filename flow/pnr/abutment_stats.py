"""Abutment statistics of a placed DEF: run lengths of touching non-tap, non-clock cells per row.

    flow/pnr/abutment_stats.py ROUTED_OR_PLACED_DEF CELL_LEF
"""
import collections
import re
import sys

def_path, lef_path = sys.argv[1], sys.argv[2]
size = {}
macro = None
for line in open(lef_path):
    if line.startswith("MACRO "):
        macro = line.split()[1]
    elif line.startswith("  SIZE ") and macro:
        parts = line.split()
        size[macro] = float(parts[1])
        macro = None
text = open(def_path).read()
m = re.search(r"COMPONENTS (\d+) ;(.*?)END COMPONENTS", text, re.S)
rows = collections.defaultdict(list)
for name, master, x, y in re.findall(r"-\s+(\S+)\s+(\S+)\s+\+ PLACED \( (\d+) (\d+) \)", m.group(2)):
    if master.endswith("tapvpwrvgnd_1") or "fill" in master or "clkbuf" in master or "clkload" in master or "dlycell" in master:
        continue
    rows[int(y)].append((int(x), int(round(size[master] * 1000)), master))
print("signal/other non-tap instances", sum(map(len, rows.values())))
run_hist = collections.Counter()
both = left = right = alone = 0
runs = []
for y, cells in rows.items():
    cells.sort()
    run = [cells[0]]
    for i, (x, w, master) in enumerate(cells):
        prev_end = cells[i - 1][1] + cells[i - 1][0] if i else None
        next_start = cells[i + 1][0] if i + 1 < len(cells) else None
        l = prev_end is not None and x - prev_end <= 5
        r = next_start is not None and next_start - (x + w) <= 5
        if l and r:
            both += 1
        if l:
            left += 1
        if r:
            right += 1
        if not l and not r:
            alone += 1
        if l:
            run.append((x, w, master))
        else:
            if len(run) >= 1:
                runs.append((y, run))
            run = [(x, w, master)]
    runs.append((y, run))
total = both + 0
n = sum(map(len, rows.values()))
print(f"cells {n}: abutted both sides {both / n:.1%}, left {left / n:.1%}, right {right / n:.1%}, isolated {alone / n:.1%}")
for lo, hi in ((1, 1), (2, 4), (5, 9), (10, 19), (20, 49), (50, 9999)):
    sel = [r for _, r in runs if lo <= len(r) <= hi]
    print(f"runs of {lo}-{hi} cells: {len(sel)} runs, {sum(map(len, sel)) / n:.1%} of cells")
long = [(y, r) for y, r in runs if len(r) >= 50]
print("long runs (>=50 cells):", len(long), "covering", f"{sum(len(r) for _, r in long) / n:.1%}", "of cells; sample run lengths", sorted(len(r) for _, r in long)[-10:])
