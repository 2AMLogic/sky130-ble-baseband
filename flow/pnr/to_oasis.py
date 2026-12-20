"""Write the engine's GDS as the OASIS the repository commits, and measure what the conversion kept.

    flow/pnr/to_oasis.py GDS OASIS          convert, read back and compare
    flow/pnr/to_oasis.py GDS OASIS --check  compare an existing pair only

Runs inside the pinned KLayout environment, the klayout-tools dependency,
where flow/pnr/report_check.py invokes it. The engine's stream is 174 MB,
too large for git; OASIS carries the same layout as drawn -- the cells, every
instance with its transformation, the polygons, paths, boxes and texts on
their layers, one database unit -- in 16.5 MB. Two things the format cannot
hold are not held: a text's size and orientation, and shapes that repeat
exactly (KLayout's writer writes those once). So the committed stream is
bound as a conversion, never as the GDS itself: after writing, the file is
read back and compared with its source cell by cell and layer by layer. Every
instance must appear with the same cell and transformation and every distinct
shape with the same geometry, a text as the same string at the same point.
The JSON record printed on success carries both digests and counts what the
source had beyond that.
"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import klayout
import klayout.db as db

# The pinned writer's defaults, set explicitly: they decide the committed bytes.
OPTIONS = {"strict_mode": True, "compression_level": 2, "standard_properties": True}


def _fail(message):
    sys.exit(f"ERROR: OASIS conversion: {message}")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _key(shape):
    """What OASIS keeps of a shape: its geometry, or a text's string and point."""
    if shape.is_text():
        text = shape.text
        return ("text", text.string, text.x, text.y)
    if shape.is_box():
        return ("box", shape.box)
    if shape.is_path():
        return ("path", shape.path)
    if shape.is_polygon():
        return ("polygon", shape.polygon)
    _fail(f"unsupported shape {shape!r}")


def _inventory(layout):
    """Cell by cell: the instances, the distinct shapes per layer, and what the source carries
    beyond them -- text attributes OASIS cannot hold, and exact repeats."""
    cells, reduced_texts, repeats = {}, 0, 0
    for cell in layout.each_cell():
        # OASIS may group placements differently from GDS. Compare each physical
        # placement with its full transform, expanding any instance arrays.
        instances = Counter()
        for instance in cell.each_inst():
            child = layout.cell(instance.cell_index).name
            for trans in instance.cell_inst.each_cplx_trans():
                instances[child, trans] += 1
        shapes = {}
        for index in layout.layer_indexes():
            distinct = set()
            for shape in cell.shapes(index).each():
                distinct.add(_key(shape))
                if shape.is_text():
                    text = shape.text
                    reduced_texts += bool(text.size or text.trans.rot or text.trans.is_mirror())
            repeats += cell.shapes(index).size() - len(distinct)
            if distinct:
                info = layout.get_info(index)
                shapes[(info.layer, info.datatype)] = distinct
        cells[cell.name] = (instances, shapes)
    return cells, reduced_texts, repeats


def verify(source, stream):
    """Fail unless STREAM holds SOURCE's layout as fully as OASIS can; return what it holds."""
    if source.dbu != stream.dbu:
        _fail(f"database unit {stream.dbu} is not the source's {source.dbu}")
    tops = sorted(cell.name for cell in source.top_cells())
    if sorted(cell.name for cell in stream.top_cells()) != tops:
        _fail(f"top cells {[cell.name for cell in stream.top_cells()]} are not the source's {tops}")
    held, _, _ = _inventory(stream)
    wanted, reduced_texts, repeats = _inventory(source)
    for name in sorted(wanted.keys() | held.keys()):
        if name not in held:
            _fail(f"cell {name} is missing")
        if name not in wanted:
            _fail(f"cell {name} is not in the source")
        (instances, shapes), (kept_instances, kept_shapes) = wanted[name], held[name]
        if kept_instances != instances:
            _fail(f"cell {name}: instances differ")
        for layer in sorted(shapes.keys() | kept_shapes.keys()):
            if kept_shapes.get(layer) != shapes.get(layer):
                _fail(f"cell {name} layer {layer[0]}/{layer[1]}: shapes differ")
    return {
        "dbu_um": stream.dbu,
        "top_cells": tops,
        "cells": stream.cells(),
        "instances": sum(instances.total() for instances, _ in held.values()),
        "shapes": dict(sorted(Counter(key[0] for _, shapes in held.values()
                                     for keys in shapes.values() for key in keys).items())),
        "texts_without_size_or_orientation": reduced_texts,
        "exact_repeats_collapsed": repeats,
    }


def read(path):
    layout = db.Layout()
    try:
        layout.read(str(path))
    except RuntimeError as exc:
        _fail(f"cannot read {path}: {exc}")
    return layout


def convert(gds, oasis):
    """Write OASIS from the GDS with the pinned writer and prove what it holds."""
    options = db.SaveLayoutOptions()
    options.format = "OASIS"
    options.oasis_strict_mode = OPTIONS["strict_mode"]
    options.oasis_compression_level = OPTIONS["compression_level"]
    options.oasis_write_std_properties = OPTIONS["standard_properties"]
    read(gds).write(str(oasis), options)
    return {
        "format": "oasis",
        "tool": "klayout",
        "version": klayout.__version__,
        "options": OPTIONS,
        "source_sha256": _sha256(gds),
        "source_bytes": Path(gds).stat().st_size,
        "sha256": _sha256(oasis),
        "bytes": Path(oasis).stat().st_size,
        **verify(read(gds), read(oasis)),
    }


def main(argv):
    check = "--check" in argv
    args = [arg for arg in argv if arg != "--check"]
    if len(args) != 2 or any(arg.startswith("-") for arg in args):
        _fail("usage: to_oasis.py GDS OASIS [--check]")
    gds, oasis = map(Path, args)
    if check:
        verify(read(gds), read(oasis))
    else:
        print(json.dumps(convert(gds, oasis), indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
