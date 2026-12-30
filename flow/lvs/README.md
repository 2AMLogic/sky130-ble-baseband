# flow/lvs — LVS of the routed `baseband_top` against its as-built netlist

This directory holds the T1 item-4 compare: the committed stream
`layout/baseband_top.oas` against the as-built gate-level netlist of the
route that wrote it, with every standard cell a pin-only black box and the
library's four supply pins each declared. **No report is committed yet.**
A three-cell routed control passes both comparisons with the pinned tools
(klt 0.10.15). The full compare has not produced a report. With klt 0.10.0, a
worker run finished extraction in 72 min and was stopped 65 min later, and a
[`heavylong` batch job](#the-signoff-run-on-the-batch-fleet) on a dedicated
32-vCPU instance finished extraction in 116 min and then ran **6 h 3 min
with no output** until its 8 h cap killed it ([Measured](#measured)). Neither
run saved its extraction. At 0.10.15 a
[Spot job](records/2026-12-30-klt-0.10.15-spot-interrupted/attempt.json)
extracted in 24 min, saved its checkpoint, and was reclaimed while still in a
second, [flat extraction](#the-flat-substrate-pin-extraction). An
[on-demand job](records/2026-12-30-klt-0.10.15-resume-batch/attempt.json)
was submitted with that checkpoint on 2026-12-30.
Item 4 in the verdict of record remains `unmet` / `no_evidence`.

## What the compare establishes, and what it does not

`klt lvs` with `reference.form: "gate-level-verilog"` reports two verdicts.
`status` is the signal-connectivity compare: the layout, extracted with every
`sky130_fd_sc_hd` cell abstracted to its pins using labels and the library LEF, against the netlist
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

`options.keep_extracted` also writes the layout-side netlist to
`flow/lvs/.klt/lvs/baseband_top.spice` before comparison. It is a scratch
output of extracting the OASIS. The OASIS is still the report's layout
input.

Published evidence will be `manifests/reports/lvs/baseband_top.json` (the
report as klt wrote it), cited under item 4, and `flow/lvs/records/<date>/`
with `record.json` and the progress output. The publisher updates
`flow/lvs/records/current.json` in the same transaction. Its date selects
the run bound to the published report, including when earlier dated records
are still tracked.

## Running it

```sh
flow/lvs/run.sh inputs    # as-built netlist from the artifact store, checked against its receipt
flow/lvs/run.sh lvs       # inputs, pins, `klt lvs flow/lvs/request.json`; keeps a passing run under flow/build/lvs/completed/
flow/lvs/run.sh record    # publish a completed run (or `record DIR`, a collected one): report, record, citation, verdict of record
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
Publication requires that T1 item 4 grades `met` and cites the report and
stream digest with `input_verified: true`. The dated record captures
`layout_checkpoint_resumed` from the report's `layout_checkpoint.resumed`
field. A supplied checkpoint can still lead to a fresh extraction.
`check` re-hashes the archived progress log beside the selected record and
checks the checkpoint result and warning counts against the report. It runs
with the committed stream and receipts. `verify` re-hashes both of the
committed report's inputs through klt and needs the artifact store.

Tools are the `flow/versions.mk` pins and the klayout-tools signoff pin with
the KLayout pin `flow/pnr/run.sh` names. `PDK_ROOT` overrides the PDK root.
The driver verifies the installed standard-cell LEF's SHA-256 before
extraction. The request names it through `$PDK_ROOT`. Keeping the same
absolute PDK root across jobs preserves klt's checkpoint identity when the
batch checkout directory changes.

### The signoff run on the batch fleet

The full compare takes hours on one core, longer than a Builder session,
so `lvs` runs as a `repo-script` job on the Spot batch fleet's `heavylong`
profile (32-vCPU, 128 GiB or larger instances, an 8 h cap), from a host
that holds the artifact broker and the `batch-runner-submit` profile. The
job never clones and has no broker, so the submitting checkout fetches the
netlist and ships it inside the tarball at the path the request names;
`inputs` then finds it on disk and does not reach for the broker. `--pip uv`
puts `uvx` on the job's `PATH` for the driver's pinned `klt` wrapper, and
`--needs pdk:sky130A` makes the harness export `PDK_ROOT` at the image's
`sky130A`, the pinned open_pdks revision. For submission and collection,
work from the baseband repository root with `2AMLogic/2am` checked out at
`../2am`.

The first job timed out at the cap. Its collection on 2026-12-28 stopped at the
collector: it exits 1 (`Missing completed LVS run under ...`) because
`completed/` exists only for a passing run, so `record` never ran. The
download stays under `flow/build/lvs-batch/<group>.*/` and is where the
record's files come from:

```sh
completed=$(flow/lvs/collect-batch.sh rs-20261227T191452Z-6a090e1e) &&
    flow/lvs/run.sh record "$completed"
```

The outcome, the stage timings and the collected harness records are in
[`records/2026-12-28-heavylong-timeout/`](records/2026-12-28-heavylong-timeout/attempt.json);
the in-flight observation is kept beside it in
[`records/2026-12-27-heavylong-batch/`](records/2026-12-27-heavylong-batch/attempt.json).
A first run has no checkpoint and extracts the layout; klt says so in the
report's `layout_checkpoint`.

```sh
(
    set -e
    flow/lvs/run.sh inputs
    mkdir -p flow/build/lvs-batch
    stage=$(mktemp -d flow/build/lvs-batch/submit.XXXXXX)
    commit=$(git rev-parse HEAD)
    git archive --format=tar -o "$stage/source.tar" "$commit"
    tar -rf "$stage/source.tar" flow/build/pnr/out/baseband_top.v
    if [ -n "${LVS_SHARD_FILES:-}" ]; then
        git show "$commit:flow/lvs/request.json" | jq -e '.options.resume_extract == true' >/dev/null || {
            echo "Checkpoint supplied but the archived request does not enable resume_extract" >&2
            exit 1
        }
        tar -rf "$stage/source.tar" -C "$LVS_SHARD_FILES" \
            flow/lvs/.klt/lvs/baseband_top.spice \
            flow/lvs/.klt/lvs/baseband_top.spice.checkpoint.json
    fi
    gzip "$stage/source.tar"
    python3 ../2am/infra/aws/repo-script-submit.py --tarball "$stage/source.tar.gz" \
        --script flow/lvs/run.sh --shard lvs --output flow/build/lvs \
        --output flow/lvs/.klt/lvs \
        --repo 2AMLogic/sky130-ble-baseband --commit "$commit" --issue 41 \
        --requirements '' --pip uv --needs pdk:sky130A --image-profile heavylong \
        --wait-for-capacity 600 --no-wait
)
```

To collect and publish a job once it finishes, use the group ID the
submitter printed:

```sh
completed=$(flow/lvs/collect-batch.sh GROUP) &&
    flow/lvs/run.sh record "$completed"
```

The collector downloads into a fresh, group-specific directory under
`flow/build/lvs-batch/` and, after a successful download, prints the shard's
`completed/` directory. `record` reads that directory under the publication
lock. The download is never linked or copied into `flow/build/lvs/`, so a
local `lvs` run cannot write into it or be published in its place.

On a timeout, inspect the downloaded shard under `s00/files/`. klt
0.10.15 writes both `baseband_top.spice` and
`baseband_top.spice.checkpoint.json` in `flow/lvs/.klt/lvs/` once
extraction finishes. For a first run, leave `LVS_SHARD_FILES` unset. For
a retry,
set `LVS_SHARD_FILES` to that download's `s00/files` directory. The request
sets `options.resume_extract`. The
submission above packs the pair from that run beside the verified inputs. Check
`layout_checkpoint.resumed` in the resulting report. klt can fall back to
a fresh extraction and still report a match. The downloaded checkpoint
can contain absolute job paths and belongs with the batch outputs.

The harness uploads the shard's `outputs/` when the job ends or Spot
reclaims it, not while it runs, so `s00/files/flow/build/lvs/` arrives with
the progress log, the execution record and, on a passing run, `completed/`
together with `s00/run.json`, `status.json` and `harness.log`. The run
record's `flow.head` is the runner's synthetic commit over the tarball and
`flow.host` the Spot instance; the source commit and the tarball's SHA-256
are the submitting checkout's `HEAD` and `s00/run.json`
`input_sha256.source_tarball`.

## The request

| Setting | Value |
|---|---|
| Layout | `layout/baseband_top.oas`, the committed item-2 stream (deck `sky130`, top `baseband_top`), every `sky130_fd_sc_hd__*` cell abstracted to its pins using labels and the library LEF |
| Reference | the as-built `baseband_top.v` of the route, `form: gate-level-verilog`, pin orders from `sky130_fd_sc_hd` in `sky130A` |
| Supply pins | `VPWR`, `VGND`, `VPB`, `VNB`, each with the net it must reach |
| Extraction output | `options.keep_extracted: true`, `options.resume_extract: true` |
| Compare settings | Hierarchy preserved, device combining disabled, top-level pins anchored (the form's default), `portable_paths: true` |

The layout is the OASIS rather than the 174 MB GDS because it is the stream
in git: `klt lvs` hashes it into `provenance.input.content_hash`, the same
digest the item-2 envelope binds, so item 4 rests on exactly the stream
item 2 attests, and `klt lvs --check` and `klt signoff` can re-hash it from
any clone. The conversion preserved the cells, instances, geometry and label
texts ([layout/README.md](../../layout/README.md)); it did not preserve the
`NETNAME` properties OpenROAD writes on routed shapes (the shapes keep their
property ids, the layout carries no property values), so the request does not
set `layout.def_net_names`: it would recover nothing from this stream, and net
names come from labels.

The supply declaration comes from a reduced layout made with the committed
stream's inverter, flip-flop and tap cell, placed on parent `met1` rails
labelled `VDD` and `VSS`. The LEF supplies VNB where the cell's 64/59
label alone is unread by the extractor. With klt 0.10.15 and KLayout 0.30.14
the fixture reported signal and power `match`, three checked instances,
and empty `unchecked_expected_pins` and `excluded_pins`.

| Pin | Expected net | How klt checked it on the fixture |
|---|---|---|
| VPWR | `VDD` | Abstract cell's metal rail |
| VGND | `VSS` | Abstract cell's metal rail |
| VPB | `VDD` | Restored n-well conductor |
| VNB | `VGND,VSS` | Flat extraction of NMOS bulk nets, including the substrate tap |

These are the expectations for the full run. Its rail names and coverage
will be known when the comparison finishes. The checker requires all four
pins, both body-pin methods, and matching verdicts for the full layout.

The unedited control reports and their two inputs live in
`verification/tests/fixtures/lvs/`: `report.json` (extracted, no checkpoint
present), `report-resumed.json` (read from the checkpoint) and
`report-wrong-rail.json` (resumed, VPB expected on `VSS`: signal `match`,
power `mismatch`, exit 0). `klt lvs --check` on the resumed passing report
verified all four input digests. To repeat it, use a scratch Git tree and
the same relative paths as the driver. From the repository root, with
`PDK_ROOT` exported as the absolute path to the pinned installation containing `sky130A/`, run

```sh
trial=$(mktemp -d)
git init -q "$trial"
mkdir -p "$trial/flow/lvs" "$trial/layout" "$trial/flow/build/pnr/out"
cp flow/lvs/request.json "$trial/flow/lvs/"
cp verification/tests/fixtures/lvs/baseband_top.oas "$trial/layout/"
cp verification/tests/fixtures/lvs/baseband_top.v "$trial/flow/build/pnr/out/"
(cd "$trial" && uvx --from klayout-tools==0.10.15 --with klayout==0.30.14 klt lvs flow/lvs/request.json --format json > report.json)
```

The converted reference circuit is `BASEBAND_TOP`. The layout top is
`baseband_top` when extracted. A resumed run reads SPICE back and spells the
layout top `BASEBAND_TOP` and the substrate pin `VSUBS`; the checker accepts
that spelling only when `layout_checkpoint.resumed` is true and the
checkpoint was written by the pinned builds. The checker verifies the klt and
KLayout versions, the advisory flag (`klayout_version_mismatch: false`) and
the PDK stamp. It also checks the released deck's content hash and the
pin-order SPICE file's SHA-256 against the values measured with these pins.
The driver checks the installed SPICE file before extraction.

The extracted control reported three unused device classes under `topology`,
one power-only tap pruned and five boundary pins anchored. The resumed one
reported the last two only. The checker permits those disclosures and
`topology.reference_port_alias_joined` when present. It requires a complete
pin-set difference on both sides, with matching counts and no truncation. The
layout may have extra `VDD` and `VSS` ports, and the deck may synthesize the
substrate pin. Every reference port must match. The checker verifies anchoring
and the effective comparison options. The run record lists the observed
warning categories and their counts.

The reference is the same run's as-built netlist rather than the item-1
netlist itself: OpenROAD adds tie cells, the clock tree, 461 diodes and its
repair buffers after synthesis, so the item-1 netlist cannot match the layout
instance for instance. The chain back to item 1 is the one the item-2 record
already holds: `flow/pnr/check_route_input.py` proves the route input is the
item-1 netlist plus tie cells, and the receipt binds the as-built netlist to
the OpenROAD run that wrote the GDS the committed OASIS was converted from.

## Measured

On 2026-12-29 the same three-cell inputs were compared in two different
checkout directories using klt 0.10.15, KLayout 0.30.14 and the pinned
sky130A PDK. The first invocation retained the extraction. The second
read a copy of the request tree with `options.resume_extract: true`.

| LEF location and supply expectation | Resumed | Signal | Power |
|---|---|---|---|
| LEF copied into each checkout, correct rails | false (extraction inputs differ) | match | match |
| LEF at the same installed PDK path, correct rails | true | match | match |
| Same installed LEF, VPB deliberately expected on VSS | true | match | mismatch on VPB (`power.unexpected_pin_net`) |

The passing resumed report checked three instances and all four supply
pins. `klt lvs --check` verified the layout, reference, pin-order source
and deck digests. The wrong-rail control also exited 0, so publication
must check `power_connectivity.status` independently.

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
and a hung one differ only by the clock. An earlier Builder pass on #41
[reached its three-hour timeout](https://github.com/2AMLogic/sky130-ble-baseband/issues/41#issuecomment-7903874046)
without a report.

The signoff run itself (`flow/lvs/run.sh lvs`, the committed request) with
klt 0.10.0 and KLayout 0.30.14, on a shared 16-vCPU worker at load 11–30,
started at 07:08:11 UTC and stopped at 09:25:24 UTC after 8,233 s,
without a report. Its execution record and progress output are in
`records/2026-12-21-klt-0.10.0-attempt/`:

| Step | Result |
|---|---|
| `read_layout` | 7.2 s |
| `device_extraction`: `l2n_extract_netlist`, which 0.10.0 reports as a stage of its own | 287 s |
| `device_extraction` including `l2n_extract_netlist` | 4,249 s in total, peak RSS 8.5 GiB, one core at 85–97 % |
| `extract_layout` including `device_extraction` | 4,315.6 s from extraction start to finish |
| Time outside `extract_layout` | About 3,917 s (65 min 17 s) shared between work before and after extraction |

So the stage that did not complete in 157 min at 0.9.2 completes at 0.10.0,
and the runtime beyond extraction is still unknown. The heartbeat is a
Python thread, so a KLayout call that holds the interpreter can silence it.
The log announces such a call at `l2n_extract_netlist`. After that call,
`device_extraction` heartbeats arrived every 30 s through 2,905 s in stage.
The next and final heartbeat reported 4,247 s in stage (4,315 s on the
extraction clock). The last line reports `extract_layout finished in 4315.6s`.

The driver times the whole `klt lvs` command. For this request, klt reads
and converts the gate-level Verilog reference before starting extraction.
Subtracting 4,315.6 s from 8,233 s therefore gives an approximate **upper
bound** of 65 min 17 s on time spent after extraction. RSS was observed at
8.1 GiB late in the run. The log identifies neither the exact duration nor
the active operation after extraction.
[klt execution order](https://github.com/2AMLogic/klayout-tools/blob/v0.10.0/src/klayout_tools/lvs.py#L1255-L1328) ·
[Gate-level reference conversion](https://github.com/2AMLogic/klayout-tools/blob/v0.10.0/src/klayout_tools/lvs_gate_level_preparation.py#L57-L92)

This Builder pass [claimed #41 at 07:05:48 UTC](https://github.com/2AMLogic/sky130-ble-baseband/issues/41#issuecomment-7904484025),
about 2 h 20 min before the run stopped. Loom recorded the pass as
[`exited` at 09:28:18 UTC](https://github.com/2AMLogic/sky130-ble-baseband/issues/41#issuecomment-7907637783).
The reason for the run's stop is unverified.

The batch run of 2026-12-27 (`flow/lvs/run.sh lvs`, the committed request,
klt 0.10.0 and KLayout 0.30.14, on a dedicated `m6i.8xlarge` Spot instance,
nothing else on it) was collected on 2026-12-28 after the harness killed it
at the 8 h cap. Its execution record, progress output and the harness's
`run.json`, `status.json` and `harness.log` are in
`records/2026-12-28-heavylong-timeout/`:

| Step | Result |
|---|---|
| Harness `started_at` to the driver's `klt lvs` start | 25 s (the harness's clock, not the compare's) |
| `read_layout` | 7.4 s |
| `device_extraction`: `l2n_extract_netlist` | 207 s |
| `device_extraction` including `l2n_extract_netlist` | 6,890 s |
| `extract_layout` including `device_extraction` | **6,954 s** from the `klt lvs` start, one core |
| After `extract_layout` | **21,831 s (6 h 3 min) with no output**, then SIGTERM; the report is 0 bytes |
| Whole `klt lvs` invocation | 28,785 s, exit 143 (`timeout`, exit 124 in the harness's status) |
| Mean CPU over the job | 0.0314 of 32 vCPU, i.e. one core throughout; peak RSS not sampled |

So on this instance extraction is 1.6× the worker's 4,249 s, and the stage
after it has now been given 21,831 s, 5.6× the worker's 3,917 s, without
finishing or saying what it is doing. The heartbeat also went silent for
3,047 s inside `device_extraction` (the worker log shows 1,344 s), which is
a stall of the progress thread itself, not of the stage: it printed once
1.4 s before the stage finished. Nothing in the output separates the
reference conversion from the compare, so which of them needs the hours is
not known. Both gaps, and the missing checkpoint after extraction, are
[klayout-tools#11647](https://github.com/2AMLogic/klayout-tools/issues/11647).
[Harness start](https://github.com/2AMLogic/2am/blob/33df3410fb2a4ced80b78123375eac27effb0871/infra/aws/batch-fleet-harness.sh#L89-L90) ·
[Job invocation](https://github.com/2AMLogic/2am/blob/33df3410fb2a4ced80b78123375eac27effb0871/infra/aws/batch-fleet-harness.sh#L669-L675) ·
[Batch outcome record](records/2026-12-28-heavylong-timeout/attempt.json).

### The flat substrate-pin extraction

Naming `VNB` in `expected_nets` makes klt extract the whole layout a second
time, flat and unabstracted, to read the NMOS bulk nets. Under `klt lvs:` the
progress log shows it as `reference_preparation` followed by another
`read_layout` and `device_extraction`. It is not checkpointed, so
`resume_extract` does not shorten it
([klayout-tools#12259](https://github.com/2AMLogic/klayout-tools/issues/12259)).
On the 2026-12-30 Spot instance its `l2n_extract_netlist` started at 2,040 s
and had not returned at 16,051 s. It is likely also where much of the silent
6 h of the 0.10.0 batch run went, which that log cannot show.

The interrupted job's checkpoint pair is in the artifact store under
[`checkpoint-artifact.json`](records/2026-12-30-klt-0.10.15-spot-interrupted/checkpoint-artifact.json).
To resume from it, fetch both files with `klt artifact get` into a directory,
under the `flow/lvs/.klt/lvs/` names the receipt records, and set
`LVS_SHARD_FILES` to that directory in the submission above. A job that must
outlive a Spot reclaim can add `--capacity on-demand`.

## What remains

1. Collect the [on-demand job](records/2026-12-30-klt-0.10.15-resume-batch/attempt.json)
   and pass its completed directory to `flow/lvs/run.sh record` as shown
   above. Record `layout_checkpoint.resumed`. For a stop or mismatch, keep the
   progress log, `run.json` and the checkpoint pair, and record the failing
   stage or verdict before retrying. A second stop at the 8 h cap in the flat
   extraction would make klayout-tools#12259 a blocker.
2. With the report committed, add `lvs-check` to `make lint`, add a re-check step
   to `.github/workflows/signoff.yml`, and update the pending item-4 status in
   `manifests/README.md`, `layout/README.md` and `README.md`. Refresh item 1
   for the Makefile and item 10 for the workflow and inventoried READMEs in
   the same change.
