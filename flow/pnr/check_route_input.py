"""Check the tie-mapped route input against the item-1 netlist it derives from.

    flow/pnr/check_route_input.py ITEM1 ROUTE_INPUT STAT_ITEM1 STAT_ROUTE_INPUT CELL_PORTS_JSON

Prints a JSON summary and exits 0 only when the route input is the item-1
netlist plus tie cells: same modules and ordered port lists, every non-tie
cell pin and module port with the same upstream drivers after the tie-cell
outputs are read back as
the constants they drive, no other constant bit in any connection,
and tie cells where the item-1 netlist had constant drivers.
"""

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

TIE = "sky130_fd_sc_hd__conb_1"
CELL = re.compile(r"^\s+(\S+)\s+(\S+)\s*\(\s*$")
CELL_END = re.compile(r"^\s*\);\s*$")
PORT = re.compile(r"^\s+\.(\w+)\((.*)\),?\s*$")
ASSIGN = re.compile(r"^\s*assign\s+(.*?)\s*=\s*(.*?);\s*$")
DECL = re.compile(r"^\s*(input|output|inout|wire)\s+(?:signed\s+)?(?:\[(\d+):(\d+)\]\s+)?"
                  r"(\\\S+ ?|\w+)\s*;\s*$")
SIGNED = re.compile(r"^\s*(?:input|output|inout|wire|reg|logic)\s+signed\b", re.M)


def _fail(message):
    sys.exit(f"ERROR: route input: {message}")


def _tokens(expr):
    """Concatenation tokens: '{', '}' and (kind, ...) tuples."""
    out, i = [], 0
    while i < len(expr):
        c = expr[i]
        if c.isspace():
            i += 1
        elif c in "{},":
            out.append(c)
            i += 1
        elif c == "\\":
            j = expr.find(" ", i)
            j = len(expr) if j < 0 else j
            rest = re.match(r"\s*\[\s*(\d+)\s*(?::\s*(\d+)\s*)?\]", expr[j:])
            if rest:
                out.append(("net", expr[i:j], rest.group(1), rest.group(2)))
                i = j + rest.end()
            else:
                out.append(("net", expr[i:j], None, None))
                i = j
        else:
            m = re.match(r"(\d*)'\s*[sS]?([bBhHdDoO])([0-9a-fA-F_xXzZ]+)", expr[i:])
            if m:
                out.append(("lit",) + m.groups())
                i += m.end()
                continue
            m = re.match(r"([A-Za-z_][\w$]*)\s*(?:\[\s*(\d+)\s*(?::\s*(\d+)\s*)?\])?", expr[i:])
            if not m:
                _fail(f"cannot parse {expr!r}")
            out.append(("net", m.group(1), m.group(2), m.group(3)))
            i += m.end()
    return out


def _literal_bits(width, base, digits):
    digits = digits.replace("_", "")
    if base in "bB":
        bits = digits
    else:
        value = int(digits, {"h": 16, "H": 16, "d": 10, "D": 10}.get(base, 8))
        bits = f"{value:b}"
    if width:
        bits = bits[-int(width):].rjust(int(width), "0")
    return [("const", b) for b in bits.upper()]


def _indices(msb, lsb):
    step = 1 if msb < lsb else -1
    return range(msb, lsb + step, step)


def _item_bits(tokens, widths):
    if len(tokens) == 1 and tokens[0][0] == "lit":
        return _literal_bits(*tokens[0][1:])
    if len(tokens) != 1 or tokens[0][0] != "net":
        _fail(f"unsupported tokens {tokens!r}")
    _, name, hi, lo = tokens[0]
    declared = widths.get(name)
    if hi is None:
        first, last = declared or (0, 0)
    else:
        if declared is None:
            _fail(f"select on scalar or undeclared net {name}")
        first, last = int(hi), int(lo or hi)
        msb, lsb = declared
        indices = _indices(msb, lsb)
        if first not in indices or last not in indices:
            _fail(f"{name} select [{first}:{last}] outside declared range [{msb}:{lsb}]")
        if first != last and (first < last) != (msb < lsb):
            _fail(f"{name} select [{first}:{last}] reverses declared range [{msb}:{lsb}]")
    return [("net", name, i) for i in _indices(first, last)]


def _bits(expr, widths):
    """The bits of a connection expression, msb first."""
    tokens = _tokens(expr)
    if tokens[:1] != ["{"]:
        return _item_bits(tokens, widths)
    if tokens[-1:] != ["}"] or "{" in tokens[1:-1]:
        _fail(f"unsupported concatenation {expr!r}")
    out, item = [], []
    for token in tokens[1:-1] + [","]:
        if token == ",":
            out += _item_bits(item, widths)
            item = []
        else:
            item.append(token)
    return out


def _parse(path):
    """module name -> ports, widths, (cell type, instance, pin, bits) list, assign bit pairs."""
    modules, current, header, cell = {}, None, None, None
    for line in Path(path).read_text().splitlines():
        if cell is not None:
            if CELL_END.match(line):
                current["cells"].append(cell)
                cell = None
            else:
                m = PORT.match(line)
                if not m or m.group(1) in cell[2]:
                    _fail(f"{path}: invalid cell pin: {line.strip()!r}")
                cell[2][m.group(1)] = m.group(2)
            continue
        if line.startswith("module "):
            name, header = line[len("module "):].split("(", 1)
            name = name.strip()
            if current is not None or name in modules:
                _fail(f"{path}: unexpected module {name}")
            current = modules[name] = {"ports": [], "widths": {}, "cells": [], "assigns": []}
        elif header is not None:
            header += " " + line
        if header is not None:
            if header.rstrip().endswith(");"):
                ports = header.rstrip()[:-2].strip()
                current["header"] = [name.strip() for name in ports.split(",")] if ports else []
                header = None
            continue
        if current is None or not line.strip():
            continue
        if line.strip() == "endmodule":
            current = None
            continue
        m = DECL.match(line)
        if m:
            direction, msb, lsb, name = m.groups()
            name = name.strip()
            bounds = (int(msb), int(lsb)) if msb is not None else None
            if current["widths"].setdefault(name, bounds) != bounds:
                _fail(f"{path}: inconsistent declared ranges for {name}")
            if direction != "wire":
                current["ports"].append((direction, msb, lsb, name))
            continue
        m = ASSIGN.match(line)
        if m:
            current["assigns"].append(m.groups())
            continue
        m = CELL.match(line)
        if not m:
            _fail(f"{path}: unsupported mapped-netlist statement: {line.strip()!r}")
        cell = [m.group(1), m.group(2), {}]
    if current is not None or header is not None or cell is not None:
        _fail(f"{path}: incomplete module")
    for name, module in modules.items():
        declarations = {port[3]: port for port in module["ports"]}
        header = module["header"]
        if len(header) != len(module["ports"]) or set(header) != declarations.keys():
            _fail(f"{path}: {name}: module header differs from port declarations")
        module["ports"] = [declarations[port] for port in header]
        module["pins"] = [
            (ctype, inst, pin, tuple(_bits(expr, module["widths"])))
            for ctype, inst, pins in module["cells"] for pin, expr in pins.items()
        ]
        pairs = Counter()
        for lhs, rhs in module["assigns"]:
            dest, source = _bits(lhs, module["widths"]), _bits(rhs, module["widths"])
            if len(dest) != len(source):
                _fail(f"{path}: assign width mismatch: {lhs} = {rhs}")
            pairs.update(zip(dest, source))
        module["assigns"] = pairs
    return modules


def _constant(bit):
    return bit[0] == "const"


def _connectivity(module, ties, directions):
    """Compare each bit's upstream drivers, through directed continuous assigns.

    Non-tie drivers are identified by their pin or input port; tie drivers
    and literals by their value. Internal wire names can change through Yosys.
    Undriven nets retain the set of connected endpoints so dangling connections
    are compared too.
    """
    assigns = {}
    for lhs, rhs in module["assigns"].elements():
        if lhs == rhs:
            continue
        if assigns.setdefault(lhs, rhs) != rhs:
            _fail(f"{module['name']}: multiple assignments drive {lhs!r}")

    endpoints = {}
    drivers = {bit: {value} for bit, value in ties.items()}

    def add(bit, endpoint, drives):
        endpoints[endpoint] = bit
        if drives:
            drivers.setdefault(bit, set()).add(endpoint)

    for ctype, inst, pin, bits in module["pins"]:
        direction = directions.get(ctype, {}).get(pin)
        if direction not in ("input", "output", "inout"):
            _fail(f"{module['name']}: unknown direction of {ctype}.{pin}")
        for pos, bit in enumerate(bits):
            add(bit, (ctype, inst, pin, pos), direction in ("output", "inout"))
    for direction, msb, lsb, name in module["ports"]:
        for idx in _indices(int(msb or 0), int(lsb or 0)):
            add(("net", name, idx), ("port", name, idx), direction in ("input", "inout"))

    resolved = {}

    def resolve(bit):
        if bit[0] == "const":
            return frozenset((bit,)), bit
        chain, visited = [], set()
        while bit not in resolved and bit in assigns:
            if bit in visited:
                _fail(f"{module['name']}: circular assignments at {bit!r}")
            visited.add(bit)
            chain.append(bit)
            bit = assigns[bit]
        if bit[0] == "const":
            upstream, root = frozenset((bit,)), bit
        else:
            upstream, root = resolved.get(bit, (frozenset(drivers.get(bit, ())), bit))
        for alias in reversed(chain):
            upstream = upstream.union(drivers.get(alias, ()))
            resolved[alias] = upstream, root
        return upstream, root

    pins, undriven = {}, {}
    for endpoint, bit in endpoints.items():
        upstream, root = resolve(bit)
        pins[endpoint] = (upstream, root)
        if not upstream:
            undriven.setdefault(root, []).append(endpoint)
    return {
        endpoint: upstream if upstream else tuple(sorted(undriven[root]))
        for endpoint, (upstream, root) in pins.items()
    }


def _check_module(name, old, new, directions):
    if old["ports"] != new["ports"]:
        _fail(f"{name}: port list differs from the item-1 netlist")
    ties = {}
    for ctype, _inst, pin, bits in new["pins"]:
        if ctype != TIE:
            continue
        value = {"HI": ("const", "1"), "LO": ("const", "0")}.get(pin)
        if value is None or len(bits) != 1 or bits[0][0] != "net":
            _fail(f"{name}: tie cell pin {pin} drives {bits!r}")
        if ties.setdefault(bits[0], value) != value:
            _fail(f"{name}: tie conflict on {bits[0]!r}")
    if any(ctype == TIE for ctype, *_ in old["pins"]):
        _fail(f"{name}: the item-1 netlist already has tie cells")
    if any(_constant(b) for ctype, *_rest, bits in new["pins"] if ctype != TIE for b in bits) or any(
            _constant(b) for pair in new["assigns"] for b in pair):
        _fail(f"{name}: a constant bit is still connected without a tie cell")
    old["name"] = new["name"] = name
    before = _connectivity(old, {}, directions)
    after = _connectivity({**new, "pins": [p for p in new["pins"] if p[0] != TIE]}, ties, directions)
    if before != after:
        differing = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        _fail(f"{name}: netlist connectivity differs beyond the tie cells, e.g. {differing[:3]}")
    return len(ties), sum(_constant(b) for *_, bits in old["pins"] for b in bits) + sum(
        _constant(b) for pair in old["assigns"] for b in pair)


def _stat(path, module):
    """(cells including submodules, chip area in um2) from a `stat -liberty` report."""
    text = Path(path).read_text()
    hierarchy = text.split("=== design hierarchy ===", 1)
    cells = re.search(r"^\s*(\d+)\s+[\d.E+]+\s+" + re.escape(module) + r"\s*$",
                      hierarchy[1], re.M) if len(hierarchy) == 2 else None
    area = re.search(r"Chip area for top module '\\?" + re.escape(module) + r"':\s+([0-9.]+)", text)
    if not (cells and area):
        _fail(f"{path}: no hierarchy row or chip area for {module}")
    return int(cells.group(1)), float(area.group(1))


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(item1, route_input, stat_item1, stat_route_input, cell_ports):
    original, prepared = _parse(item1), _parse(route_input)
    if SIGNED.search(Path(route_input).read_text()):
        _fail("a declaration still carries the `signed` qualifier OpenSTA rejects")
    if set(original) != set(prepared):
        _fail("module set differs from the item-1 netlist")
    directions = {
        name: {pin: spec["direction"] for pin, spec in cell["ports"].items()}
        for name, cell in json.loads(Path(cell_ports).read_text())["modules"].items()
    }
    directions.update({
        name: {port[3]: port[0] for port in module["ports"]}
        for name, module in original.items()
    })
    checked = [_check_module(name, original[name], prepared[name], directions) for name in sorted(original)]
    tie_bits = sum(ties for ties, _ in checked)
    constants = sum(consts for _, consts in checked)
    cells, area = _stat(stat_item1, "baseband_top")
    prepared_cells, prepared_area = _stat(stat_route_input, "baseband_top")
    return {
        "item1_sha256": _sha256(item1),
        "item1_bytes": Path(item1).stat().st_size,
        "route_input_sha256": _sha256(route_input),
        "route_input_bytes": Path(route_input).stat().st_size,
        "modules": len(original),
        "signed_declarations_stripped": len(SIGNED.findall(Path(item1).read_text())),
        "constant_bits_in_item1": constants,
        "tie_cells": sum(ctype == TIE for m in prepared.values() for ctype, *_ in m["pins"]),
        "constant_bits_on_ties": tie_bits,
        "item1_cells": cells,
        "route_input_cells": prepared_cells,
        "item1_area_um2": area,
        "route_input_area_um2": prepared_area,
    }


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:]), indent=2))
