"""Supervise one post-layout FV worker and record its observed stages."""

import hashlib
import json
import os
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


def main(directory, request, expected, budget, klt_version, export_receipt):
    name = Path(request).name.removesuffix(".json")
    reports = Path(directory) / "reports"
    interrupted = None

    def cancel(signum, _frame):
        nonlocal interrupted
        interrupted = signum

    for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, cancel)

    started_at = time.time()
    start = time.monotonic()
    build = sim = deadline = next_sample = None
    samples = []
    outcome = "finished"
    with (reports / f"{name}.pilot.log").open("wb") as log, (
        reports / f"{name}.pilot.samples"
    ).open("w", buffering=1) as sample_log:
        worker = subprocess.Popen(
            ["bash", "-c", 'set -eu; run_one "$@"', "pilot-worker",
             directory, request, name, expected, "run"],
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            pass_fds=(9,),  # Keep the driver's input lock for the worker's lifetime.
        )
        try:
            (reports / f"{name}.pilot.pid").write_text(f"{worker.pid}\n")
            while interrupted is None:
                # Keep the worker PID reserved until the final group signal.
                if os.waitid(os.P_PID, worker.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                    break
                now = time.monotonic()
                if deadline is not None and now >= deadline:
                    outcome = "timeout"
                    break
                if next_sample is None or now >= next_sample:
                    processes = subprocess.run(
                        ["ps", "-s", str(worker.pid), "-o", "stat=,comm=,time=,rss="],
                        capture_output=True, text=True,
                    )
                    for line in processes.stdout.splitlines():
                        state, command, *usage = line.split()
                        if state.startswith("Z"):
                            continue
                        if command == "iverilog" and build is None:
                            build = now
                        if command == "vvp":
                            if sim is None:
                                sim = now
                                deadline = sim + budget
                            cpu, rss = usage
                            samples.append((now, cpu, int(rss)))
                            sample_log.write(f"{int(started_at + now - start)} {cpu} {rss}\n")
                            next_sample = now + 60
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
            "cell_models_sha256": [chk.sha256(path) for path in chk.MODELS],
            "sdf": {**chk.sdf_entry(sdf), "sha256_without_date": digest_without_date(sdf)},
            "export_receipt_sha256": chk.sha256(export_receipt),
        },
        "stages": {
            "started": stamp(start),
            "build_first_seen": stamp(build),
            "simulator_first_seen": stamp(sim),
            "ended": stamp(end),
            "to_build_s": round(build - start, 3) if build is not None else None,
            "build_s": round(sim - build, 3) if build is not None and sim is not None else None,
            "simulator_s": round(end - sim, 3) if sim is not None else None,
        },
        "simulator_samples": [{"at": stamp(t), "cpu_time": cpu, "rss_kb": rss}
                              for t, cpu, rss in samples],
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
    directory, request, expected, budget, klt_version, export_receipt = sys.argv[1:]
    sys.exit(main(directory, request, expected, int(budget), klt_version, export_receipt))
