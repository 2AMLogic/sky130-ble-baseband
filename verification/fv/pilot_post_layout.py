"""Supervise one post-layout FV worker and record its observed stages."""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import check_post_layout as chk


def read_marker(path):
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        return None


def digest_without_date(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for line in handle:
            digest.update(b"(DATE)\n" if line.startswith(b" (DATE ") else line)
    return digest.hexdigest()


def sdf_progress(pid):
    """The SDF the simulator holds open and its read offset in it: how far $sdf_annotate has
    got. None once it holds none (annotation is over, or has not begun)."""
    try:
        for fd in os.listdir(f"/proc/{pid}/fd"):
            target = os.readlink(f"/proc/{pid}/fd/{fd}")
            if target.endswith(".sdf"):
                fields = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/fdinfo/{fd}").read_text().splitlines())
                return {"file": os.path.basename(target), "offset": int(fields["pos"]),
                        "bytes": os.path.getsize(target)}
    except (OSError, KeyError, ValueError):
        pass
    return None


def simulator_env(directory, launch):
    vvp = shutil.which("vvp")
    if vvp is None:
        sys.exit("ERROR: vvp not on PATH")
    bin_dir = Path(directory).resolve() / "bin"
    bin_dir.mkdir()
    wrapper = bin_dir / "vvp"
    # The pinned cocotb runner launches vvp through PATH. klt also uses it
    # for a Python runtime preflight before the request's simulation.
    wrapper.write_text(f"""#!/usr/bin/env -S python3 -I
import os
import sys
import time
from pathlib import Path

launch = Path({str(launch.resolve())!r})
if os.environ.get("COCOTB_TEST_MODULES") != "klt_python_runtime_probe" and not launch.exists():
    temporary = launch.with_suffix(".launch.tmp")
    temporary.write_text(str(time.monotonic()))
    temporary.replace(launch)
vvp = {os.path.abspath(vvp)!r}
os.execv(vvp, [vvp, *sys.argv[1:]])
""")
    wrapper.chmod(0o755)
    return {**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", os.defpath)}


def annotation_stage(samples, stamp):
    """When the simulator was seen reading an SDF, and whether it was later seen past it."""
    reading = [index for index, sample in enumerate(samples) if sample[3] is not None]
    if not reading:
        return {"annotation_first_seen": None, "annotation_last_seen": None, "annotation_finished": None}
    return {"annotation_first_seen": stamp(samples[reading[0]][0]),
            "annotation_last_seen": stamp(samples[reading[-1]][0]),
            "annotation_finished": reading[-1] + 1 < len(samples)}


def main(directory, request, expected, budget, klt_version, export_receipt, derivation):
    name = Path(request).name.removesuffix(".json")
    reports = Path(directory) / "reports"
    launch = reports / f"{name}.pilot.launch"
    env = simulator_env(directory, launch)
    interrupted = None

    def cancel(signum, _frame):
        nonlocal interrupted
        interrupted = signum

    for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, cancel)

    started_at = time.time()
    start = time.monotonic()
    build = sim_started = sim_seen = deadline = next_sample = None
    samples = []
    outcome = "finished"
    with (reports / f"{name}.pilot.log").open("wb") as log, (
        reports / f"{name}.pilot.samples"
    ).open("w", buffering=1) as sample_log:
        worker = subprocess.Popen(
            ["bash", "-c", 'set -eu; run_one "$@"', "pilot-worker",
             directory, request, name, expected, "run"],
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=env,
            pass_fds=(9,),  # Keep the driver's input lock for the worker's lifetime.
        )
        try:
            (reports / f"{name}.pilot.pid").write_text(f"{worker.pid}\n")
            while interrupted is None:
                if sim_started is None and (marker := read_marker(launch)) is not None:
                    sim_started = float(marker)
                    deadline = sim_started + budget
                now = time.monotonic()
                # Honor an exit already visible at the deadline check. Keep
                # the worker PID reserved until the final group signal.
                if os.waitid(os.P_PID, worker.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                    break
                if deadline is not None and now >= deadline:
                    outcome = "timeout"
                    break
                if next_sample is None or now >= next_sample:
                    processes = subprocess.run(
                        ["ps", "-s", str(worker.pid), "-o", "stat=,comm=,time=,rss=,pid="],
                        capture_output=True, text=True,
                    )
                    for line in processes.stdout.splitlines():
                        state, command, *usage = line.split()
                        if state.startswith("Z"):
                            continue
                        if command == "iverilog" and build is None:
                            build = now
                        if command == "vvp" and sim_started is not None:
                            if sim_seen is None:
                                sim_seen = now
                            cpu, rss, pid = usage
                            sdf = sdf_progress(pid)
                            samples.append((now, cpu, int(rss), sdf))
                            sample_log.write(f"{int(started_at + now - start)} {cpu} {rss} "
                                             f"{json.dumps(sdf)}\n")
                            # Every 5 s through load and annotation, then once a minute.
                            next_sample = now + (5 if now - sim_seen < 300 else 60)
                            break
                # Enforce the same deadline when vvp has exited and klt is still working.
                sleep_s = 0.2 if deadline is None else min(0.2, deadline - time.monotonic())
                time.sleep(max(0, sleep_s))
        finally:
            # vvp can survive TERM. Stop the whole session's process group and
            # reap our direct child before returning and releasing the inputs lock.
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            worker.wait()
    end = time.monotonic()
    # Cancellation can stop monitoring before it reads a completed launch marker.
    if sim_started is None and (marker := read_marker(launch)) is not None:
        sim_started = float(marker)
    rc = read_marker(reports / f"{name}.rc")
    if interrupted is not None:
        outcome = "cancelled"
    elif outcome == "finished" and rc != expected:
        outcome = "tool_failed"

    def stamp(moment):
        if moment is not None:
            return datetime.fromtimestamp(started_at + moment - start, timezone.utc).isoformat()
        return None

    icarus = subprocess.check_output(["iverilog", "-V"], text=True, stderr=subprocess.STDOUT)
    sdf = Path(chk.SDF)
    build_s = None
    if build is not None and sim_started is not None and build <= sim_started:
        build_s = round(sim_started - build, 3)
    record = {
        "schema": "sky130-ble-baseband.post_layout_pilot/1",
        "issue": 44,
        "request": request,
        "request_sha256": read_marker(reports / f"{name}.request.sha256"),
        "budget_s": budget,
        "outcome": outcome,
        "exit_code": int(rc) if rc is not None else None,
        "tools": {"klt": klt_version.strip(), "icarus": icarus.splitlines()[0].strip(),
                  "cocotb": os.environ["COCOTB"], "numpy": os.environ["NUMPY"]},
        "inputs": {
            "netlist_sha256": chk.sha256(chk.NETLIST),
            "simulation_netlist_sha256": chk.sha256(chk.SIM_NETLIST),
            "derivation_sha256": chk.sha256(derivation),
            "cell_models_sha256": [chk.sha256(path) for path in chk.MODELS],
            "sdf": {**chk.sdf_entry(sdf), "sha256_without_date": digest_without_date(sdf)},
            "export_receipt_sha256": chk.sha256(export_receipt),
        },
        "stages": {
            "started": stamp(start),
            "build_first_seen": stamp(build),
            "simulator_started": stamp(sim_started),
            "simulator_first_seen": stamp(sim_seen),
            "ended": stamp(end),
            "to_build_s": round(build - start, 3) if build is not None else None,
            "build_s": build_s,
            "simulator_s": round(end - sim_started, 3) if sim_started is not None else None,
            **annotation_stage(samples, stamp),
        },
        # "sdf" is the file $sdf_annotate is reading and its offset; null outside annotation.
        "simulator_samples": [{"at": stamp(t), "cpu_time": cpu, "rss_kb": rss, "sdf": sdf}
                              for t, cpu, rss, sdf in samples],
    }
    out = reports / f"{name}.pilot.json"
    temporary = out.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2) + "\n")
    temporary.replace(out)
    print(f"{name}: {outcome}, exit {record['exit_code']}, stages {json.dumps(record['stages'])}")
    print(f"pilot record: {out}")
    if interrupted is not None:
        return 128 + interrupted
    if outcome == "tool_failed":
        print(f"ERROR: {name} exit status: {rc or 'missing'} (wanted {expected}); "
              f"see {reports / (name + '.pilot.log')}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    directory, request, expected, budget, klt_version, export_receipt, derivation = sys.argv[1:]
    sys.exit(main(directory, request, expected, int(budget), klt_version, export_receipt, derivation))
