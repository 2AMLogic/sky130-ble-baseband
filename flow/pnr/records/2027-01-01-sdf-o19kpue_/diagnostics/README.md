# Diagnostics of the 2027-01-01 pilot (issue #44)

The pilot is `../attempt.json` (`runs.top_le1m_tx`) and
`../top_le1m_tx/pilot.json`: the annotated `top_le1m_tx` request on the
simulation netlist derived from the routed one (`../simulation_netlist.json`),
klt 0.10.15, Icarus Verilog 13.0, one worker, stopped 3,600 s after the
simulator launched. Outcome: **timeout during `$sdf_annotate`**. No test
clock was simulated and there is no report.

## What the simulator was given

klt's SDF passes, by `INTERCONNECT` entries (`runs.top_le1m_tx.klt_generated`
in the attempt record):

| pass | entries | set aside |
|------|--------:|-----------|
| `klt_sdf_interconnect_only.sdf` | 310,447 | the 303,378 `IOPATH` and 21,035 `TIMINGCHECK` entries (`entries: "interconnect"`) |
| `klt_sdf_alias_dropped.sdf` | 310,440 | 7, all zero at every corner |
| `klt_sdf_internal_bus_net_dropped.sdf` | 287,443 | 22,997, all zero at every corner |
| `klt_sdf_safe.sdf` + `klt_sdf_deferred_bus_ports.sdf` | 284,544 + 2,899 | none: the two `$sdf_annotate` calls of `klt_sdf_annotate.v` |

Of the 287,443 entries given to the simulator, 140,585 are zero at every
corner and 146,858 are not. No entry with a nonzero delay was set aside.

## Annotation diagnostics

None. The simulation transcript holds no `VPI error`, `SDF ERROR` or
`SDF WARNING`, and the build transcript holds only Icarus's
`Timing checks are not supported` warnings. The entry the 2026-12-21 pilot
could not insert, `u_host\/_6_.Y` to `u_host\/u_irq\/_093_.B1`, is entry
1,784 of `klt_sdf_safe.sdf` at byte 176,328. The simulator had read past it
34 CPU-seconds after launch.

## Annotation progress: `annotation-progress.txt`

Icarus prints nothing while it annotates, so the supervisor samples the
simulator's read offset in the SDF it holds open (`/proc/<pid>/fdinfo`), with
its CPU time. `annotation_progress.py` turns the offsets of
`../top_le1m_tx/pilot.json` into entries read, given the `klt_sdf_safe.sdf`
of the invocation (scratch, 55,107,532 bytes):

```sh
python3 annotation_progress.py ../top_le1m_tx/pilot.json \
    ../../../../build/post-layout/run.f8dPO92C/top_le1m_tx/klt_sdf_safe.sdf
```

- The simulator launched at 19:31:32Z and was first seen reading the SDF at
  19:32:03Z. It was still reading the first file when it was stopped at
  20:31:32Z.
- At the last sample (20:30:42Z, 57 min 20 s of CPU) it had read 177,648 of
  the 284,544 entries of the first file: 62 % of the entries, 36.5 % of the
  bytes, because the later entries carry longer names. The 2,899-entry second
  file was not begun.
- The CPU time per entry rose throughout, from 3.0 ms over the first tenth
  of the entries read to 43.2 ms over the last.
- A least-squares fit `cpu_s = c + a*k + b*k^2` puts the end of the first
  file at about 8,800 CPU-seconds (2.4 hours). That is an extrapolation of a
  rate that was still rising, not a measurement.

## Why: `annotation-scaling/`

Icarus resolves each endpoint of an `INTERCONNECT` entry by name:
`get_port_handle` in `vpi/sys_sdf.c` calls `vpi_handle_by_name`, and vvp's
`find_name` in `vvp/vpi_priv.cc` is a linear search over every object of the
scope (tag `v13_0`). The routed netlist is one flat module, so every one of
its 130,965 cell instances and about 130,800 nets is in the one scope each
entry is resolved in, twice.

`annotation-scaling/measure.py` reproduces the growth without the PDK: a flat
chain of N buffers with escaped names, one entry per net, and a bench that
calls `$sdf_annotate` and finishes. `results.txt` is its output on this host
(Icarus 13.0); the annotation time is the `vvp` CPU time with the call minus
the time without it. Doubling the instances and the entries together
multiplies it by about four.

## Host

`host-load.log`: one line a minute from 19:46Z to the end of the run. The
step's control group is limited to one CPU (`cpu.max` 100000 100000) on a
16-CPU host whose one-minute load average was 30 to 129 (median 61). The
simulator had 57 min 20 s of CPU in the 60 minutes; nothing else of weight ran
in the step while it did. The limit and what could lift it are filed as
2AMLogic/klayout-tools#12559.

## `cancelled-first-run/`

A first launch at 19:04Z is not a measurement and is kept only so the record
is complete. Fifteen minutes in, a second simulator process was started in
the same one-CPU control group for a diagnostic and took about half of the
CPU for ten minutes, so the run was no longer one worker. It was cancelled at
19:25:40Z (953 s after its simulator launched) and the pilot was started
again with nothing else running. `pilot.json` is its record (`cancelled`);
`sdf-progress.log` is four samples of its read offset taken after the
diagnostic had been stopped. It printed no annotation diagnostic either.
