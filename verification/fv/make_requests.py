"""Generate the klt functional-verification requests (issue #202).

    $(PYTHON) verification/fv/make_requests.py --out manifests/requests/fv
    $(PYTHON) verification/fv/make_requests.py --check

Every request's `sources` come from `rtl/baseband.f` through
`verification/rtl_sources.py` (via suite.py), so the file list still has one
place it is declared. The generated documents are committed: they are the
exact inputs the committed reports were produced from. `--check` regenerates
them in memory and byte-compares -- a hand-edited request, a `rtl/baseband.f`
change or a suite.py change without regeneration fails
`make fv-requests-check` (part of `make lint`), so the committed requests can
never silently drift from the file list.

The post-layout requests (issue #44, `manifests/requests/post-layout/`) are
generated and checked the same way from `suite.POST_LAYOUT`: the routed
gate-level netlist, the PDK cell models and the exported SDF, all under the
gitignored `flow/build/` that `verification/fv/run_post_layout.sh` fills.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import suite  # noqa: E402


def documents():
    """{(request file name): request document}, positives then negatives."""
    docs = {f"{b['name']}.json": suite.request(b) for b in suite.POSITIVE}
    docs.update({n["name"] + ".json": suite.request(suite.positive_by_name(n["base"]),
                                                    extra_env=n["env"])
                 for n in suite.NEGATIVE})
    return docs


def _by_name(name):
    return next(b for b in suite.POST_LAYOUT if b["name"] == name)


def post_layout_documents():
    """The post-layout set, same shape: one request per top test, and its negative control."""
    docs = {f"{b['name']}.json": suite.post_layout_request(b) for b in suite.POST_LAYOUT}
    docs.update({n["name"] + ".json": suite.post_layout_request(_by_name(n["base"]),
                                                                extra_env=n["env"])
                 for n in suite.POST_LAYOUT_NEGATIVE})
    return docs


def _render(docs):
    return {name: json.dumps(doc, indent=2) + "\n" for name, doc in docs.items()}


def rendered_documents():
    """{(request file name): the file's exact text}, what `write` commits."""
    return _render(documents())


def rendered_post_layout_documents():
    return _render(post_layout_documents())


def _write_set(outdir, rendered):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in sorted(rendered.items()):
        (out / name).write_text(text)


def write(outdir):
    _write_set(outdir, rendered_documents())
    _write_set(suite.POST_LAYOUT_REQUESTS_DIR, rendered_post_layout_documents())


def _compare(outdir, rendered, what):
    out = Path(outdir)
    committed = {p.name for p in out.glob("*.json")} if out.is_dir() else set()
    problems = []
    for name in sorted(committed - rendered.keys()):
        problems.append(f"{outdir}/{name}: committed but no longer generated; "
                        f"delete it (suite changed)")
    for name in sorted(rendered.keys() - committed):
        problems.append(f"{outdir}/{name}: generated but not committed; "
                        f"run 'make fv-requests'")
    for name in sorted(committed & rendered.keys()):
        if rendered[name] != (out / name).read_text():
            problems.append(f"{outdir}/{name}: differs from the generated "
                            f"document; run 'make fv-requests'")
    return problems


def check(outdir):
    """Regenerate both sets in memory and compare against the committed files."""
    problems = _compare(outdir, rendered_documents(), "fv")
    problems += _compare(suite.POST_LAYOUT_REQUESTS_DIR, rendered_post_layout_documents(),
                         "post-layout")
    if problems:
        for p in problems:
            print(f"ERROR: {p}", file=sys.stderr)
        return 1
    n_pos, n_neg = len(suite.POSITIVE), len(suite.NEGATIVE)
    print(f"fv-requests OK: {n_pos} requests + {n_neg} negative controls, "
          f"all match rtl/baseband.f through verification/rtl_sources.py; "
          f"{len(suite.POST_LAYOUT)} post-layout request(s) + "
          f"{len(suite.POST_LAYOUT_NEGATIVE)} negative control(s) match suite.py")
    return 0


def main(argv):
    out, mode = suite.REQUESTS_DIR, "write"
    it = iter(argv)
    for a in it:
        if a == "--out":
            out = next(it, None)
            if out is None:
                return _usage("--out needs a directory")
        elif a == "--check":
            mode = "check"
        else:
            return _usage(f"unknown argument {a}")
    if mode == "check":
        return check(out)
    write(out)
    print(f"wrote {len(documents())} request documents to {out} and "
          f"{len(post_layout_documents())} to {suite.POST_LAYOUT_REQUESTS_DIR}")
    return 0


def _usage(msg):
    print(f"ERROR: {msg}\n"
          f"usage: {Path(__file__).name} [--out DIR] [--check]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
