"""Stub-driven controls for flow/synth/profile.sh (issue #236).

profile.sh had no coverage under `make parser-test`, which is how #201 shipped
two post-collection parser/harness bugs (flow/synth/README.md, Case B / Case C).
This module pins the plain and `-n` routes with a COPY of the script in a
tmp_path fixture repo whose PATH resolves `yosys` and `time` to stub scripts:
no real Yosys is ever launched.

- route runs (`plain`, `-n`): profile.json rows and header, the default
  full-filelist sweep, the `-o` default with the `-noabc` route suffix, and the
  exact `-p` string (one `read_verilog -sv` per filelist line, built once as
  READS, then the route)
- classification: exit 0 -> ok, exit 124 -> timeout, SIGKILL -> timeout (137),
  exit 1 -> error (named on stderr, null cells/flops), plus a real `timeout`
  kill under `-t`
- TIMEV: GNU time absent -> peak_rss_kb null and no time wrapper; present ->
  peak_rss_kb read from the `time -v` report, `time` directly around
  `timeout`, status passing through
- stat counting: generic `$_DFF*` / `$_DLATCH*` always count and liberty cells
  never do, hierarchy resets restart the count, and absent cell totals report
  null

The script resolves its repo root from its own location (so the copy is
self-contained) and pins TIMEV to the literal `/usr/bin/time`, an absolute
path no PATH stub can shadow: only the TIMEV rows repoint that one literal
(exactly one match, asserted) at the stub or at a path that does not exist.
Every other row runs the script byte for byte.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "flow" / "synth" / "profile.sh"

# Filelist: comment and blank lines are dropped, `# reuse:` is not a read.
FILELIST = ("# block: ctl\n"
            "rtl/ctl/mod_ok.v\n"
            "\n"
            "rtl/ctl/mod_tmo.v\n"
            "rtl/ctl/mod_kill.v\n"
            "rtl/ctl/mod_err.v\n"
            "# reuse: rtl/ctl/mod_ok.v\n")
MODULES = ["mod_ok", "mod_tmo", "mod_kill", "mod_err"]
# What profile.sh hands yosys for the file reads: ` read_verilog -sv <f>; `
# per entry, each entry's own leading blank kept (the format on record).
READS = (" read_verilog -sv rtl/ctl/mod_ok.v; "
         " read_verilog -sv rtl/ctl/mod_tmo.v; "
         " read_verilog -sv rtl/ctl/mod_kill.v; "
         " read_verilog -sv rtl/ctl/mod_err.v; ")

# `stat` output as yosys -t writes it into the tee -o file: timestamped lines
# in the committed records' layout. The liberty cell lines are there to show
# they do not count: the profile is generic, with no liberty named.
STAT = """\
[00041.458301] 40. Printing statistics.
[00041.472951] === mod_ok ===
[00041.472977]     46726 cells
[00041.472979]     14623   $_AND_
[00041.472981]      9176   $_DFFE_PP_
[00041.472982]         5   $_DFF_P_
[00041.472983]         7   $_SDFFE_PN0P_
[00041.472984]         2   $_DLATCH_P_
[00041.472985]      5803   $_MUX_
[00041.472986]         5   sky130_fd_sc_hd__dfxtp_1
[00041.472987]         4   sky130_fd_sc_hd__edfxtp_1
[00041.472988]         1   sky130_fd_sc_hd__sdfxtp_1
[00041.472989]         3   sky130_fd_sc_hd__dlxtp_1
[00041.472990]        10   sky130_fd_sc_hd__nand2_1
[00041.472991]        10   otherlib__dfxtp_1
"""
# $_DFFE_PP_ + $_DFF_P_ + $_SDFFE_PN0P_ + $_DLATCH_P_
GENERIC_FLOPS = 9176 + 5 + 7 + 2

STUB_YOSYS = r'''#!/usr/bin/env bash
# stub yosys: answers -V, records every run, then acts on the module of its -p
# string: *tmo exits 124, *kill SIGKILLs itself, *hang sleeps, *err exits 1
[ "$1" = -V ] && { echo "Yosys 0.67 (git sha1 STUB)"; exit 0; }
log= cmd=
while [ $# -gt 0 ]; do
  case $1 in -l) log=$2; shift 2 ;; -p) cmd=$2; shift 2 ;; *) shift ;; esac
done
m=$(printf '%s\n' "$cmd" \
     | sed -n 's/.*-top \([A-Za-z0-9_]*\).*/\1/p' | head -1)
printf 'COLUMNS=%s\nTMPDIR=%s\nMODULE=%s\nCMD=%s\n--\n' \
  "${COLUMNS-}" "${TMPDIR-}" "$m" "$cmd" >> "$STUB_RECORD"
echo "[00000.1] stub yosys" > "$log"
case $m in
  *tmo) exit 124 ;;
  *kill) kill -KILL $$ ;;
  *hang) exec sleep 5 ;;
  *err) echo "[00000.2] ERROR: stub" >> "$log"; exit 1 ;;
esac
# route runs end in `tee -o <stat file> stat`
st=$(printf '%s\n' "$cmd" | sed -n 's/.*tee -o \([^ ]*\) stat.*/\1/p')
[ -n "$st" ] && cat "$STUB_STAT" > "$st"
exit 0
'''

STUB_TIME = r'''#!/usr/bin/env bash
# stub GNU time: -v -o FILE CMD... -> records its full argv, reports a fixed peak
# RSS, passes CMD's exit status through
printf '%s\n' "$*" >> "$STUB_TIME_RECORD"
out=
while [ $# -gt 0 ]; do
  case $1 in -v) shift ;; -o) out=$2; shift 2 ;; -*) shift ;; *) break ;; esac
done
"$@"; rc=$?
[ -n "$out" ] && printf 'Command being timed: "%s"\n' "$1" > "$out"
[ -n "$out" ] && printf '\tMaximum resident set size (kbytes): 4242\n' >> "$out"
[ -n "$out" ] && printf '\tExit status: %d\n' "$rc" >> "$out"
exit $rc
'''


def make_tree(tmp_path, timev=None):
    """A fixture repo: a copy of profile.sh under flow/synth/ (the script
    cd's to its own grandparent and reads rtl/baseband.f there), the filelist,
    the stat payload and the stub bin/ ahead of PATH.
    `timev=None` keeps the script byte for byte (the host's /usr/bin/time
    decides); "stub" / "missing" repoint its `TIMEV=/usr/bin/time` literal at
    bin/time / at a path that does not exist. Returns (script, env)."""
    (tmp_path / "flow" / "synth").mkdir(parents=True)
    (tmp_path / "rtl").mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    text = SCRIPT.read_text()
    if timev is not None:
        literal = "TIMEV=/usr/bin/time\n"
        assert text.count(literal) == 1, "profile.sh's TIMEV pin moved"
        target = bin_dir / "time" if timev == "stub" else tmp_path / "no-gnu-time"
        text = text.replace(literal, f"TIMEV={target}\n")
    script = tmp_path / "flow" / "synth" / "profile.sh"
    script.write_text(text)
    script.chmod(0o755)
    (tmp_path / "rtl" / "baseband.f").write_text(FILELIST)
    (tmp_path / "stat.txt").write_text(STAT)
    for name, body in (("yosys", STUB_YOSYS), ("time", STUB_TIME)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
           "HOME": str(tmp_path),
           "STUB_RECORD": str(tmp_path / "yosys.record"),
           "STUB_TIME_RECORD": str(tmp_path / "time.record"),
           "STUB_STAT": str(tmp_path / "stat.txt")}
    return script, env


def run(script, env, *args, stub=None):
    return subprocess.run(["bash", str(script), *args], capture_output=True,
                          text=True, timeout=60, cwd=script.parents[2],
                          env={**env, **(stub or {})})


def load(tmp_path, rel):
    return json.loads((tmp_path / rel).read_text())


def yosys_runs(tmp_path):
    """The stub yosys' recorded runs: one dict per invocation (COLUMNS, TMPDIR,
    MODULE as the stub saw them; CMD = the -p string)."""
    rec = tmp_path / "yosys.record"
    runs = []
    if rec.exists():
        for block in rec.read_text().split("--\n")[:-1]:
            runs.append(dict(line.split("=", 1) for line in block.splitlines()))
    return runs


def read_lines(tmp_path, name):
    p = tmp_path / name
    return p.read_text().splitlines() if p.exists() else []


def test_plain_default_sweep_rows_statuses_and_p_strings(tmp_path):
    script, env = make_tree(tmp_path)
    r = run(script, env, "-o", "out")
    assert r.returncode == 0
    assert r.stdout == "wrote out/profile.json\n"
    assert "profile: mod_err: error (see out/logs/mod_err.log)" in r.stderr
    d = load(tmp_path, "out/profile.json")
    assert d["tool"] == "Yosys 0.67 (git sha1 STUB)"
    assert d["command"] == "synth -top <module> (generic, no -flatten, no liberty)"
    # no liberty named: the JSON string "null", as the committed records have it
    assert (d["timeout_s"], d["noabc"], d["route"], d["liberty"]) == (600, False, "plain", "null")
    rows = {row["module"]: row for row in d["rows"]}
    assert list(rows) == MODULES                      # module = filelist basename
    for m, status in zip(MODULES, ["ok", "timeout", "timeout", "error"]):
        row = rows[m]
        assert (row["status"], row["noabc"], row["route"], row["timeout_s"]) == (
            status, False, "plain", 600)
        assert isinstance(row["wall_s"], float)
        # the host's /usr/bin/time decides: a measured peak, or no wrapper
        rss = row["peak_rss_kb"]
        assert rss is None or (isinstance(rss, int) and rss > 0)
    assert (rows["mod_ok"]["cells"], rows["mod_ok"]["flops"]) == (46726, GENERIC_FLOPS)
    for m in ("mod_tmo", "mod_kill", "mod_err"):
        assert (rows[m]["cells"], rows[m]["flops"]) == (None, None)
    runs = yosys_runs(tmp_path)
    assert [x["CMD"] for x in runs] == [
        READS + f"hierarchy -check -top {m}; synth -top {m}; "
                f"tee -o out/logs/{m}.stat stat"
        for m in MODULES]
    assert all((x["COLUMNS"], x["TMPDIR"]) == ("", "") for x in runs)
    assert (tmp_path / "out/logs/mod_ok.stat").read_text() == STAT
    log = (tmp_path / "out/logs/mod_ok.log").read_text()
    assert log.startswith("[00000.1] stub yosys\n")


def test_n_flag_selects_noabc_route_and_default_outdir(tmp_path):
    script, env = make_tree(tmp_path)
    r = run(script, env, "-n", "mod_ok")
    assert r.returncode == 0
    written = list((tmp_path / "flow/synth/records").glob("*-noabc/profile.json"))
    assert len(written) == 1 and written[0].parent.name.endswith("-noabc")
    out = f"flow/synth/records/{written[0].parent.name}"
    assert r.stdout == f"wrote {out}/profile.json\n"
    d = load(tmp_path, f"{out}/profile.json")
    assert d["command"] == "synth -top <module> -noabc (generic, no -flatten, no liberty)"
    assert (d["route"], d["noabc"], d["timeout_s"]) == ("noabc", True, 600)
    assert [(row["module"], row["status"], row["route"], row["noabc"])
            for row in d["rows"]] == [("mod_ok", "ok", "noabc", True)]
    assert yosys_runs(tmp_path)[0]["CMD"] == (
        READS + f"hierarchy -check -top mod_ok; synth -top mod_ok -noabc; "
                f"tee -o {out}/logs/mod_ok.stat stat")


def test_timev_absent_records_null_rss_and_no_wrapper(tmp_path):
    script, env = make_tree(tmp_path, timev="missing")
    r = run(script, env, "-o", "out", "mod_ok", "mod_tmo")
    assert r.returncode == 0
    rows = {row["module"]: row for row in load(tmp_path, "out/profile.json")["rows"]}
    assert [(rows[m]["status"], rows[m]["peak_rss_kb"])
            for m in ("mod_ok", "mod_tmo")] == [("ok", None), ("timeout", None)]
    assert not (tmp_path / "out/logs/mod_ok.time").exists()
    assert read_lines(tmp_path, "time.record") == []


def test_timev_present_wraps_timeout_and_passes_status_through(tmp_path):
    script, env = make_tree(tmp_path, timev="stub")
    r = run(script, env, "-o", "out", "mod_ok", "mod_tmo")
    assert r.returncode == 0
    rows = {row["module"]: row for row in load(tmp_path, "out/profile.json")["rows"]}
    assert [(rows[m]["status"], rows[m]["peak_rss_kb"])
            for m in ("mod_ok", "mod_tmo")] == [("ok", 4242), ("timeout", 4242)]
    assert read_lines(tmp_path, "time.record") == [
        f"-v -o out/logs/{m}.time timeout -k 5 600 yosys -q -t -d -l out/logs/{m}.log "
        f"-p " + READS + f"hierarchy -check -top {m}; synth -top {m}; "
                         f"tee -o out/logs/{m}.stat stat"
        for m in ("mod_ok", "mod_tmo")]


def test_real_timeout_kill_under_t(tmp_path):
    script, env = make_tree(tmp_path)
    r = run(script, env, "-t", "0.2", "-o", "out", "mod_hang")
    assert r.returncode == 0
    row = load(tmp_path, "out/profile.json")["rows"][0]
    assert (row["module"], row["status"], row["timeout_s"]) == ("mod_hang", "timeout", 0.2)
    assert row["wall_s"] >= 0.2


@pytest.mark.parametrize(
    "stat_text, expected_flops",
    [
        # no `cells` line -> null; each `=== design hierarchy ===` restarts the count
        (("=== a ===\n    10 cells\n       3   $_DFF_P_\n"
          "=== design hierarchy ===\n=== b ===\n       4   $_DFF_P_\n"),
         4),
        ("", 0),
    ],
    ids=["hierarchy-reset-no-cells", "empty-stat"],
)
def test_stat_null_cells_and_reset_per_hierarchy(tmp_path, stat_text, expected_flops):
    script, env = make_tree(tmp_path)
    stat_file = tmp_path / "custom.stat"
    stat_file.write_text(stat_text)
    r = run(script, env, "-o", "out", "mod_ok", stub={"STUB_STAT": str(stat_file)})
    assert r.returncode == 0, r.stderr
    row = load(tmp_path, "out/profile.json")["rows"][0]
    assert (row["status"], row["cells"], row["flops"]) == ("ok", None, expected_flops)
    assert row["cells"] is None and type(row["flops"]) is int
