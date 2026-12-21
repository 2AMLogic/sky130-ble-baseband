# flow/lvs — LVS of the routed `baseband_top` against its as-built netlist

This directory holds the T1 item-4 compare: the committed stream
`layout/baseband_top.oas` against the as-built gate-level netlist of the
route that wrote it, with every standard cell a pin-only black box and the
library's four supply pins each declared. **No report is committed yet.**
The request, the driver and the evidence checker are complete and tested;
the run itself has not completed inside one builder session, because the
inline extraction of this layout takes longer than the session allows
([Measured](#measured)). Everything but the run was exercised end to end on a
scratch clone with a stand-in `klt` for the compare and the real `klt signoff`
for grading: item 4 graded `met`. The verdict of record therefore still grades item 4
`unmet` / `no_evidence`, and nothing under `manifests/` cites this directory.

## What the compare establishes, and what it does not

`klt lvs` with `reference.form: "gate-level-verilog"` reports two verdicts.
`status` is the signal-connectivity compare: the layout, extracted with every
`sky130_fd_sc_hd` cell abstracted to its labelled pins, against the netlist
the route wrote. `power_connectivity.status` is the per-instance check that
each supply pin the library declares reaches the net the request names
(`options.power_connectivity.expected_nets`), which is the only form that
catches a uniformly miswired design. It is a pin-to-net check, not a rail or
grid continuity check: that stays with `klt ring-check`, `klt power` and the
DRC deck (#40, #47).

## Where things are

| Path | What it is |
|---|---|
| `flow/lvs/request.json` | The LVS request (`klt.lvs.request/1`), committed as invoked. |
| `flow/lvs/run.sh` | The driver: `inputs`, `lvs`, `record`, `verdict`, `check`, `verify`. |
| `flow/lvs/lvs_check.py` | Reads a report against its request, the two receipts, the item-2 binding, the block manifest's citation and the run record. Standard library only. |
| `flow/lvs/publish.py` | Validate, stage, grade and publish a run. |
| `flow/lvs/records/<date>/` | Evidence of the attempts recorded below. |

Scratch, under the gitignored `flow/build/lvs/`: `baseband_top.json` the
report of the last run, `baseband_top.stderr.log` its progress output,
`execution.json` the execution record captured before klt starts, and
`completed/` the same three files with `elapsed_s` once the report has passed
`lvs_check.py`.

Published evidence will be `manifests/reports/lvs/baseband_top.json` (the
report as klt wrote it), cited under item 4, and `flow/lvs/records/<date>/`
with `record.json` and the progress output.

## Running it

```sh
flow/lvs/run.sh inputs    # as-built netlist from the artifact store, checked against its receipt
flow/lvs/run.sh lvs       # inputs, pins, `klt lvs flow/lvs/request.json`; keeps a passing run under flow/build/lvs/completed/
flow/lvs/run.sh record    # publish a completed run: report, record, citation, verdict of record
flow/lvs/run.sh verdict   # regenerate the verdict of record the way CI grades it, without flow/build/
flow/lvs/run.sh check     # no klt or PDK: the committed evidence against the request, receipts and manifest
flow/lvs/run.sh verify    # inputs, then `klt lvs --check` on the committed report
```

`inputs` obtains the reference from the artifact store through
`flow/pnr/records/2026-12-20/attempt9-route-outputs-artifact.json`: the
as-built netlist `baseband_top.v`, 24,019,078 bytes with SHA-256
`11953b60…f905e`, written to `flow/build/pnr/out/`, the path the request
names. `lvs` records the request's SHA-256, the checkout HEAD, the host and
the tool and PDK identities before klt starts, runs klt with progress output
to stderr, and keeps the run only if `lvs_check.py` passes on the fresh
report, so a mismatch or a failed power check never becomes a completed run.
`record` re-validates it, copies it to `manifests/reports/lvs/`, cites it under
item 4 bound to the stream's digest, and regenerates the verdict of record in
a staged tree without `flow/build/`, which is how CI sees the repository.
`check` is what the signoff CI job will run; it reads the committed report and
the committed stream, never the netlist. `verify` re-hashes both of the
committed report's inputs through klt and needs the artifact store.

Tools are the `flow/versions.mk` pins and the klayout-tools signoff pin with
the KLayout pin `flow/pnr/run.sh` names; `PDK_ROOT` overrides the PDK root.

## The request

| Setting | Value |
|---|---|
| Layout | `layout/baseband_top.oas`, the committed item-2 stream (deck `sky130`, top `baseband_top`), every `sky130_fd_sc_hd__*` cell abstracted to its labelled pins |
| Reference | the as-built `baseband_top.v` of the route, `form: gate-level-verilog`, pin orders from `sky130_fd_sc_hd` in `sky130A` |
| Supply pins | `VPWR`, `VGND`, `VPB`, `VNB`, each with the net it must reach |
| Other options | none: no flattening, no device combining, top-level pins anchored (the form's default), `portable_paths: true` |

The layout is the OASIS rather than the 174 MB GDS because it is the stream
in git: `klt lvs` hashes it into `provenance.input.content_hash`, the same
digest the item-2 envelope binds, so item 4 rests on exactly the stream
item 2 attests, and `klt lvs --check` and `klt signoff` can re-hash it from
any clone. The conversion preserved the cells, instances, geometry and label
texts ([layout/README.md](../../layout/README.md)); it did not preserve the
`NETNAME` properties OpenROAD writes on routed shapes (the shapes keep their
property ids, the layout carries no property values), so the request does not
set `layout.def_net_names`: it would recover nothing from this stream, and net
names come from labels. That costs no rigor — the compare is topological — but
it fixes the supply nets' names. Every cell labels its rail pins `VPWR` and
`VGND` on `met1`, and the top cell labels the two stripes `VDD` and `VSS` on
`met4`, so KLayout names each rail after both labels, sorted and comma-joined:
`VDD,VPWR` and `VSS,VGND`. The well ties `VPB` and `VNB` are labelled on the
well layers, and the tap cells that join the wells to the rails are abstracted
away, so they are declared to reach their own names. `lvs_check.py` refuses a
report whose `unchecked_expected_pins` is not empty, so a declared pin the
layout never exercised cannot pass as coverage.

The reference is the same run's as-built netlist rather than the item-1
netlist itself: OpenROAD adds tie cells, the clock tree, 461 diodes and its
repair buffers after synthesis, so the item-1 netlist cannot match the layout
instance for instance. The chain back to item 1 is the one the item-2 record
already holds: `flow/pnr/check_route_input.py` proves the route input is the
item-1 netlist plus tie cells, and the receipt binds the as-built netlist to
the OpenROAD run that wrote the GDS the committed OASIS was converted from.

## Measured

On a shared 22-vCPU worker (load average 2–5, one unrelated `klt drc` of the
same stream running beside it), klt 0.9.2 with KLayout 0.30.14:

| Step | Result |
|---|---|
| Read `layout/baseband_top.oas` (16,545,768 bytes, 134 cells, 1,602,060 instances in the top cell: 469,446 standard cells and 1,132,614 via cells) | 4.7 s |
| `klt extract --abstract-cells 'sky130_fd_sc_hd__*'` on it: `device_extraction` | did not complete in 157 min and was stopped when the session ended; peak RSS 4.7 GiB, one core at 100 %, heartbeat every 30 s |
| The same with `--no-netlist` (census only) | still in `device_extraction` after 60 min when stopped |
| First driver launch | stopped before klt started: the execution record took the driver's own lock (fixed in `publish.py`) |
| `flow/lvs/run.sh lvs`, `record` and `check` on a scratch clone, a stand-in `klt` answering `lvs` with a report of the committed request | `lvs` retained the run under `completed/`; `record` published the report, the record, the item-4 citation and the regenerated verdict of record, in which `klt signoff` 0.9.2 grades T1 item 4 `met` with `input_verified: true` (5 of 11 T1 items); `check` passed on the published tree. Two driver defects were found this way and fixed: the execution record took the driver's own lock before klt started, and the publisher indexed its citation strings as objects. |

The heartbeat names the stage but not a stage fraction, so a slow extraction
and a hung one differ only by the clock. The previous builder attempt on
#41 ended at the three-hour step timeout without a report.

## What remains

1. `flow/lvs/run.sh lvs` in a session that can hold the extraction and the
   compare, then `flow/lvs/run.sh record`. Check `power_connectivity` and
   `unchecked_expected_pins` in the fresh report before publishing; the
   checker refuses anything but `match` on both.
2. With the report committed: add `lvs-check` to `make lint`, a re-check step
   to `.github/workflows/signoff.yml`, and the item-4 paragraphs to
   `manifests/README.md`, `layout/README.md` and `README.md`. Those files are
   in the item-1 and item-10 inventories, so both attestations are redone in
   the same change.
