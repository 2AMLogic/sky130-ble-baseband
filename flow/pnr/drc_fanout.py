"""Fanout of the nets a TritonRoute DRC report names, read from the DEF NETS section.

    flow/pnr/drc_fanout.py DRC_REPORT DEF
"""
import collections
import re
import sys

drc_path, def_path = sys.argv[1], sys.argv[2]
text = open(def_path).read()
block = re.search(r"\nNETS (\d+) ;(.*?)\nEND NETS", text, re.S).group(2)
fanout = {}
for m in re.finditer(r"\n\s*-\s+(\S+)\s((?:\([^)]*\)\s*)+)", block):
    fanout[m.group(1)] = m.group(2).count("(")
print("nets", len(fanout))
hist = collections.Counter()
for n in fanout.values():
    hist["1" if n < 2 else "2" if n == 2 else "3-4" if n <= 4 else "5-9" if n <= 9 else "10-19" if n <= 19 else "20-49" if n <= 49 else "50+"] += 1
print("all nets by pin count", sorted(hist.items()))
drc = open(drc_path).read()
kinds = collections.Counter()
net_kinds = collections.Counter()
for m in re.finditer(r"violation type:\s*(Short|Metal Spacing|Cut Spacing)\n\s*srcs:\s*([^\n]*)\n[^\n]*on Layer met1", drc):
    names = re.findall(r"net:(\S+)", m.group(2))
    bucket = []
    for name in names:
        n = fanout.get(name)
        if n is None:
            bucket.append("?")
            continue
        bucket.append("1" if n < 2 else "2" if n == 2 else "3-4" if n <= 4 else "5-9" if n <= 9 else "10-19" if n <= 19 else "20-49" if n <= 49 else "50+")
    kinds[(m.group(1), "+".join(sorted(bucket)))] += 1
    for name in names:
        net_kinds[name] += 1
for key, cnt in kinds.most_common(25):
    print(f"{cnt:7d} {key}")
print("distinct nets in met1 violations", len(net_kinds))
big = sum(1 for name, c in net_kinds.items() if fanout.get(name, 0) >= 20)
print("of which >=20 pins", big)
print("top nets", [(n, fanout.get(n), c) for n, c in net_kinds.most_common(12)])
