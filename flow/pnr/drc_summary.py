"""Aggregate a TritonRoute DRC report by type, layer, source kind and location.

    flow/pnr/drc_summary.py DRC_REPORT [BINS]
"""
import collections
import re
import sys

path = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 12
text = open(path).read()
record_re = re.compile(
    r"violation type:\s*(?P<type>[^\n]+)\n\s*srcs:\s*(?P<srcs>[^\n]*)\n\s*"
    r"bbox\s*=\s*\(\s*(?P<x1>[\d.]+),\s*(?P<y1>[\d.]+)\s*\)\s*-\s*\(\s*(?P<x2>[\d.]+),\s*(?P<y2>[\d.]+)\s*\)"
    r"\s*(?:on Layer\s+|Layer:\s*)(?P<layer>\S+)", re.M)
kinds = collections.Counter()
pairs = collections.Counter()
grid = collections.defaultdict(collections.Counter)
examples = collections.defaultdict(list)
masters = collections.Counter()
tok = re.compile(r"(net|inst|pin|obstruction|blkpg|bsrc):\s*(\S+)")
for m in record_re.finditer(text):
    vtype, layer = m["type"].strip(), m["layer"]
    srcs = tok.findall(m["srcs"])
    sig = []
    for kind, name in srcs:
        if kind == "net":
            sig.append("net:" + ("pg" if name in ("VDD", "VSS") else "sig"))
        elif kind == "inst":
            mm = re.match(r"(\S+)/(\S+)", name)
            if mm:
                pin = mm.group(2)
                sig.append("pin:" + ("PG" if pin in ("VPWR", "VGND", "VPB", "VNB") else pin if not pin.startswith("V") else "V*"))
                masters[re.sub(r"_\d+_?$", "", mm.group(1))] += 1
            else:
                sig.append("inst?")
        else:
            sig.append(kind)
    key = (vtype, layer, "+".join(sorted(sig)))
    kinds[key] += 1
    pairs[tuple(s for k, s in srcs)] += 1
    grid[layer][(int(float(m["x1"])) * n // 1747, int(float(m["y1"])) * n // 1747)] += 1
    if len(examples[key]) < 3:
        examples[key].append(m["srcs"][:260] + f" @ ({m['x1']},{m['y1']})-({m['x2']},{m['y2']})")
print("records", sum(kinds.values()))
print("--- by (type, layer, source kinds)")
for key, cnt in kinds.most_common(40):
    print(f"{cnt:7d}  {key}")
    for e in examples[key]:
        print("           ", e)
print("--- top offending nets")
for name, cnt in pairs.most_common(15):
    print(f"{cnt:7d}  {name}")
print("--- inst name stems in srcs", masters.most_common(10))
for layer, cells in grid.items():
    print(f"--- {layer} per {n}x{n} bin")
    for gy in range(n - 1, -1, -1):
        print("".join(f"{min(cells[(gx, gy)], 9999):5d}" for gx in range(n)))
