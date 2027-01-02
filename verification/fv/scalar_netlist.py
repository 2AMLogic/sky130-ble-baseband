"""Derive the post-layout simulation netlist from the routed netlist (issue #44).

    python3 verification/fv/scalar_netlist.py derive ROUTED DERIVED RECORD
    python3 verification/fv/scalar_netlist.py check  ROUTED DERIVED RECORD

Icarus Verilog 13.0 cannot insert the interconnect delay of an SDF
INTERCONNECT entry whose net is one bit of a multi-bit internal wire
(flow/pnr/records/2026-12-21-sdf-zosgg075/diagnostics/repro/README.md). The
correction klayout-tools documents (2AMLogic/klayout-tools#11977, #12252) is
to connect every pin on such a bit to a scalar wire in the netlist that is
simulated. `derive` writes that netlist: every instance pin (and assign
operand) on bit `i` of an internal vector `v` moves to a new scalar wire named
`\\v[i] `, and one `assign v[i] = \\v[i] ;` keeps the vector driven, so the
names the benches probe still resolve. The routed netlist and the SDF are not
edited: an SDF INTERCONNECT names instance pins, and no instance, cell or pin
changes.

`check` proves that only net naming changed. It parses the two files
separately and requires the same module, ports and declarations, the same
instances in the same order with the same cells and pin names, and on every
pin either the same net or the one scalar wire of the vector bit the routed
netlist has there; the only additions are those scalar wires and their alias
assigns. It also compares a digest of the connectivity that carries no
internal net name (each internal net is numbered by first use; port bits keep
their names). RECORD holds both file digests, the counts and that digest.

Standard library only. The input is the single flat module OpenROAD's
write_verilog emits; any other construct is refused, never passed through.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

SCHEMA = "sky130-ble-baseband.simulation_netlist/1"
TOKEN = re.compile(r"(\s+|//[^\n]*|/\*.*?\*/)|(\\\S+)|([A-Za-z_][A-Za-z0-9_$]*)|([0-9]+)|([()\[\],;:.=])",
                   re.S)
WS, ESCAPED, SIMPLE, NUMBER, PUNCT = 1, 2, 3, 4, 5
DIRECTIONS = ("input", "output", "inout")


class NetlistError(ValueError):
    pass


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def statements(text):
    """The module's statements in order, each a list of (kind, text, start, end) tokens.

    A generator: the caller reads one statement and drops it before the next, so the tokens of
    the whole file are never held at once. Unreadable text and a last statement that does not
    end are refused when the scan reaches them, so a caller must read to the end.
    """
    current, position = [], 0
    for match in TOKEN.finditer(text):
        if match.start() != position:
            raise NetlistError(f"unreadable text at byte {position}: {text[position:position + 40]!r}")
        position = match.end()
        kind = match.lastindex
        if kind == WS:
            continue
        current.append((kind, match.group(), match.start(), match.end()))
        if match.group() == ";" or (match.group() == "endmodule" and len(current) == 1):
            yield current
            current = []
    if position != len(text) or current:
        raise NetlistError(f"unreadable text at byte {position}")


def name_of(token):
    """An identifier's name: `\\a ` and `a` are the same identifier."""
    kind, text = token[:2]
    if kind == ESCAPED:
        return text[1:]
    if kind == SIMPLE:
        return text
    raise NetlistError(f"expected an identifier at byte {token[2]}, found {text!r}")


def reference(tokens, at):
    """A net reference `name` or `name[bit]` at tokens[at]: ((name, bit), span, next index)."""
    name = name_of(tokens[at])
    start, end = tokens[at][2], tokens[at][3]
    if tokens[at + 1][1] != "[":
        return (name, None), (start, end), at + 1
    if tokens[at + 2][0] != NUMBER or tokens[at + 3][1] != "]":
        raise NetlistError(f"unsupported select on {name!r} at byte {start}")
    return (name, int(tokens[at + 2][1])), (start, tokens[at + 3][3]), at + 4


def declaration(tokens):
    """`wire [h:l] a;` or `input a;`: (range or None, name). One name per statement."""
    at, span = 1, None
    if tokens[at][1] == "[":
        if (tokens[at + 1][0], tokens[at + 2][1], tokens[at + 3][0], tokens[at + 4][1]) != (
                NUMBER, ":", NUMBER, "]"):
            raise NetlistError(f"unsupported range at byte {tokens[at][2]}")
        span = (int(tokens[at + 1][1]), int(tokens[at + 3][1]))
        at += 5
    if len(tokens) != at + 2:
        raise NetlistError(f"unsupported declaration at byte {tokens[0][2]}")
    return span, name_of(tokens[at])


def module_item(net, tokens):
    """One statement of the module body, added to `net`: a declaration, an assign or an instance."""
    head = tokens[0][1]
    if tokens[0][0] == SIMPLE and head in DIRECTIONS:
        span, name = declaration(tokens)
        if name in net["ports"]:
            raise NetlistError(f"port {name!r} declared twice")
        net["ports"][name] = (head, span)
    elif tokens[0][0] == SIMPLE and head == "wire":
        span, name = declaration(tokens)
        if name in net["wires"] or name in net["ports"]:
            raise NetlistError(f"wire {name!r} declared twice")
        net["wires"][name] = span
        net["last_wire_end"] = tokens[-1][3]
    elif tokens[0][0] == SIMPLE and head == "assign":
        left, left_span, at = reference(tokens, 1)
        if tokens[at][1] != "=":
            raise NetlistError(f"unsupported assign at byte {tokens[0][2]}")
        right, right_span, at = reference(tokens, at + 1)
        if tokens[at][1] != ";":
            raise NetlistError(f"unsupported assign at byte {tokens[0][2]}")
        net["assigns"].append(((left, left_span), (right, right_span)))
    else:
        cell, instance = name_of(tokens[0]), name_of(tokens[1])
        if tokens[2][1] != "(":
            raise NetlistError(f"unsupported statement at byte {tokens[0][2]}")
        pins, at = [], 3
        while tokens[at][1] != ")":
            if tokens[at][1] != "." or tokens[at + 2][1] != "(":
                raise NetlistError(f"unsupported connection in {instance!r}")
            pin = name_of(tokens[at + 1])
            at += 3
            ref = span = None
            if tokens[at][1] != ")":
                ref, span, at = reference(tokens, at)
                if tokens[at][1] != ")":
                    raise NetlistError(f"unsupported expression on {instance!r}.{pin}")
            pins.append((pin, ref, span))
            at += 1
            if tokens[at][1] == ",":
                at += 1
        if [t[1] for t in tokens[at:]] != [")", ";"]:
            raise NetlistError(f"unsupported statement at byte {tokens[0][2]}")
        net["instances"].append((cell, instance, pins))


def parse(text):
    """The flat module: header, ports, wires, instances and assigns, with source spans.

    One pass over statements(), holding the tokens of one statement at a time. What is refused
    is what reading every statement first refused, in that order: unreadable text anywhere,
    then anything but one `module ... endmodule`, then the first unsupported statement of the
    body. So the body's first refusal is held until the text has been read to its end.
    """
    net = {"header": None, "ports": {}, "wires": {}, "instances": [], "assigns": [],
           "last_wire_end": None, "endmodule_start": None}
    count = boundaries = 0
    first = last = refusal = None
    for tokens in statements(text):
        last = tokens[0][1]
        boundary = last in ("module", "endmodule")
        count, boundaries = count + 1, boundaries + boundary
        if count == 1:
            first, net["header"] = last, [t[1] for t in tokens]
        elif boundary:
            net["endmodule_start"] = tokens[0][2]
        elif first == "module" and boundaries == 1 and refusal is None:
            try:
                module_item(net, tokens)
            except Exception as exc:  # raised below, unless the rest of the text is refused first
                refusal = exc
    if count < 2 or first != "module" or last != "endmodule":
        raise NetlistError("expected one module ... endmodule")
    if boundaries != 2:
        raise NetlistError("expected exactly one module")
    if refusal is not None:
        raise refusal
    return net


def vector_bit(net, ref):
    """(vector, bit) when `ref` is a bit of an internal vector wire, else None."""
    if ref is None or net["wires"].get(ref[0]) is None:
        return None
    name, bit = ref
    high, low = net["wires"][name]
    if bit is None and high == low:
        bit = low
    if bit is None or not min(high, low) <= bit <= max(high, low):
        raise NetlistError(f"unsupported reference to the internal vector {name!r}: bit {bit!r}")
    return name, bit


def scalar_name(vector, bit):
    return f"{vector}[{bit}]"


def derive(text):
    """The derived netlist text and the (vector, bit) pairs moved to scalar wires."""
    net = parse(text)
    declared = set(net["ports"]) | set(net["wires"])
    edits, moved = [], {}
    refs = [(ref, span) for _, _, pins in net["instances"] for _, ref, span in pins]
    refs += [side for assign in net["assigns"] for side in assign]
    for ref, span in refs:
        target = vector_bit(net, ref)
        if target is None:
            continue
        scalar = scalar_name(*target)
        if scalar in declared:
            raise NetlistError(f"the routed netlist already declares {scalar!r}")
        moved[target] = moved.get(target, 0) + 1
        edits.append((span[0], span[1], f"\\{scalar} "))
    order = {name: index for index, name in enumerate(net["wires"])}
    bits = sorted(moved, key=lambda target: (order[target[0]], target[1]))
    wires = "".join(f"\n wire \\{scalar_name(*target)} ;" for target in bits)
    aliases = "".join(f" assign \\{vector} [{bit}] = \\{scalar_name(vector, bit)} ;\n"
                      for vector, bit in bits)
    edits.append((net["last_wire_end"], net["last_wire_end"], wires))
    edits.append((net["endmodule_start"], net["endmodule_start"], aliases))
    out, position = [], 0
    for start, end, replacement in sorted(edits):
        out += [text[position:start], replacement]
        position = end
    out.append(text[position:])
    return "".join(out), bits


def connectivity_digest(net, instances, assigns):
    """A digest of who connects to whom that carries no internal net name."""
    digest, numbers = hashlib.sha256(), {}

    def net_id(ref):
        if ref is None:
            return "-"
        if ref[0] in net["ports"]:
            return f"port {ref[0]} {ref[1]}"
        return f"net {numbers.setdefault(ref, len(numbers))}"

    for cell, instance, pins in instances:
        digest.update(f"{cell}\0{instance}\n".encode())
        for pin, ref, _ in pins:
            digest.update(f" {pin}\0{net_id(ref)}\n".encode())
    for left, right in assigns:
        digest.update(f"assign {net_id(left)} = {net_id(right)}\n".encode())
    return digest.hexdigest()


def compare(routed_text, derived_text):
    """The differences that are not the scalar-wire renaming (empty when only naming changed), and counts."""
    routed, derived = parse(routed_text), parse(derived_text)
    problems = []
    if routed["header"] != derived["header"] or routed["ports"] != derived["ports"]:
        problems.append("the module header or the port declarations differ")
    added = [name for name in derived["wires"] if name not in routed["wires"]]
    if {n: s for n, s in derived["wires"].items() if n in routed["wires"]} != routed["wires"] \
            or list(derived["wires"])[:len(routed["wires"])] != list(routed["wires"]):
        problems.append("a wire declaration of the routed netlist changed")
    if any(derived["wires"][name] is not None for name in added):
        problems.append("an added wire is not scalar")

    def expected(ref):
        target = vector_bit(routed, ref)
        return ref if target is None else (scalar_name(*target), None)

    moved, pins_moved, pin_count = set(), 0, 0
    if [(c, i, [p for p, _, _ in pins]) for c, i, pins in routed["instances"]] != \
            [(c, i, [p for p, _, _ in pins]) for c, i, pins in derived["instances"]]:
        problems.append("the instances, their cells or their pin names differ")
    else:
        for (_, instance, before), (_, _, after) in zip(routed["instances"], derived["instances"]):
            for (pin, old, _), (_, new, _) in zip(before, after):
                pin_count += 1
                if new != expected(old):
                    problems.append(f"{instance}.{pin}: {old} became {new}")
                elif new != old:
                    moved.add(vector_bit(routed, old))
                    pins_moved += 1
    kept = derived["assigns"][:len(routed["assigns"])]
    for (old_left, _), (old_right, _) in routed["assigns"]:
        moved.update(t for t in (vector_bit(routed, old_left), vector_bit(routed, old_right)) if t)
    if [(expected(left[0]), expected(right[0])) for left, right in routed["assigns"]] != \
            [(left[0], right[0]) for left, right in kept]:
        problems.append("an assign of the routed netlist changed")
    aliases = [(left[0], right[0]) for left, right in derived["assigns"][len(routed["assigns"]):]]
    want = sorted(((vector, bit), (scalar_name(vector, bit), None)) for vector, bit in moved)
    if sorted(aliases) != want or len(set(aliases)) != len(aliases):
        problems.append("the added assigns are not exactly one alias per moved vector bit")
    if sorted(added) != sorted(scalar_name(*target) for target in moved):
        problems.append("the added wires are not exactly one scalar per moved vector bit")
    left_on_vectors = sum(vector_bit(derived, ref) is not None
                          for _, _, pins in derived["instances"] for _, ref, _ in pins)
    if left_on_vectors:
        problems.append(f"{left_on_vectors} pins still connect to an internal vector bit")
    digests = {"routed": connectivity_digest(routed, routed["instances"], routed["assigns"]),
               "derived": connectivity_digest(derived, derived["instances"], kept)}
    if digests["routed"] != digests["derived"]:
        problems.append("the connectivity digests differ")
    counts = {"instances": len(routed["instances"]), "pins": pin_count,
              "internal_vectors": sum(span is not None for span in routed["wires"].values()),
              "vector_bits_moved": len(moved), "pins_moved": pins_moved,
              "scalar_wires_added": len(added), "alias_assigns_added": len(aliases)}
    return problems, counts, digests


def entry(path):
    return {"path": Path(path).as_posix(), "sha256": sha256(path), "bytes": Path(path).stat().st_size}


def record_of(routed, derived, counts, digests):
    return {"schema": SCHEMA, "issue": 44, "tool": "verification/fv/scalar_netlist.py",
            "tool_sha256": sha256(__file__), "routed": entry(routed), "derived": entry(derived),
            "change": "every pin on a bit of an internal vector wire moved to a scalar wire of its own; "
                      "one alias assign per bit keeps the vector driven",
            "counts": counts, "connectivity_sha256": digests}


def main(argv):
    if len(argv) != 4 or argv[0] not in ("derive", "check"):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    command, routed, derived, record = argv[0], *(Path(p) for p in argv[1:])
    try:
        routed_text = routed.read_text(encoding="ascii")
        if command == "derive":
            text, _ = derive(routed_text)
            pending = derived.with_name(derived.name + ".tmp")
            pending.write_text(text, encoding="ascii")
            pending.replace(derived)
        problems, counts, digests = compare(routed_text, derived.read_text(encoding="ascii"))
    except (OSError, UnicodeError, NetlistError, IndexError) as exc:
        print(f"ERROR: simulation netlist: {exc}", file=sys.stderr)
        return 1
    current = record_of(routed, derived, counts, digests)
    if command == "check" and not problems:
        try:
            if json.loads(record.read_text()) != current:
                problems.append(f"{record} does not describe these two files and this script")
        except (OSError, ValueError) as exc:
            problems.append(f"{record}: unreadable ({exc})")
    if problems:
        for problem in problems[:20]:
            print(f"ERROR: simulation netlist: {problem}", file=sys.stderr)
        return 1
    if command == "derive":
        pending = record.with_name(record.name + ".tmp")
        pending.write_text(json.dumps(current, indent=2) + "\n")
        pending.replace(record)
    print(f"simulation netlist: {derived} (sha256 {current['derived']['sha256']}) is {routed} "
          f"(sha256 {current['routed']['sha256']}) with {counts['pins_moved']} pins on "
          f"{counts['vector_bits_moved']} internal vector bits moved to scalar wires; "
          f"nothing else differs")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
