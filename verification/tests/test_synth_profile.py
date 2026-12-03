"""Stub-driven controls for flow/synth/profile.sh (issue #236).

profile.sh had no coverage under `make parser-test`, which is how #201 shipped
two post-collection parser/harness bugs (flow/synth/README.md, Case B / Case C).
This module pins its three modes with a COPY of the script in a tmp_path
fixture repo whose PATH resolves `yosys`, `yosys-abc` and `time` to stub
scripts: no real Yosys is ever launched.

- route runs (`plain`, `-n`, `-r noabc_minmap -L <lib>`, `-r noabc_abc9`):
  profile.json rows and header, the default full-filelist sweep, the `-o`
  default with its route suffix, and the exact `-p` string (one
  `read_verilog -sv` per filelist line, built once as READS, then the route)
- classification: exit 0 -> ok, exit 124 -> timeout, SIGKILL -> timeout (137),
  exit 1 -> error (named on stderr, null cells/flops), plus a real `timeout`
  kill under `-t`
- TIMEV: GNU time absent -> peak_rss_kb null and no time wrapper; present ->
  peak_rss_kb read from the `time -v` report, `time` directly around
  `timeout`, status passing through
- stat counting: generic `$_DFF*` / `$_DLATCH*` always count, liberty
  `df*` / `edf*` / `sdf*` / `dl*` only under the named liberty's prefix,
  hierarchy resets restart the count, and absent cell totals report null
- `-d`: diag.json case A (probe env reaches yosys), case B (kept input.blif
  size + sha), case C (one yosys-abc session: ok / timeout / error / no
  genlib / skipped) and the `_tmp_yosys-abc-*` cleanup, which leaves any other
  directory alone
- `routes-batch.sh` (issue #325): the merged profile.json holds exactly the
  rows of the four step-2 routes the batch ran, in route-name order, with the
  route execution order and the per-route artifacts unchanged; a standalone
  profile an earlier run left in a sibling `routes/<name>/` directory is not
  merged and stays byte for byte intact
- `routes-batch.sh` (issue #327): a literal newline in ROUTES_OUT still writes
  the top-level profile.json with the same rows in the same (route, module)
  order as an ordinary directory name, and the #325 stale-report exclusion
  holds there too
- `&` in the liberty path (issue #329): each mapping route and the batch
  runner's SYNTH_LIB override hand yosys the path exactly as named, at every
  pass that reads it, while the report headers keep `<module>` / `<liberty>`

The script resolves its repo root from its own location (so the copy is
self-contained) and pins TIMEV to the literal `/usr/bin/time`, an absolute
path no PATH stub can shadow: only the TIMEV rows repoint that one literal
(exactly one match, asserted) at the stub or at a path that does not exist.
Every other row runs the script byte for byte.
"""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "flow" / "synth" / "profile.sh"
BATCH_SCRIPT = REPO_ROOT / "flow" / "synth" / "routes-batch.sh"
ROUTES = ["noabc_map", "noabc_mapfast", "noabc_abc9", "noabc_minmap"]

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
LIBERTY = "lib/sky130_fd_sc_hd__tt_025C_1v80.lib"
# The same liberty under a directory with an `&` (issue #329): Bash 5.2's
# ${var//pat/rep} reads an `&` in the replacement as the match itself, so a
# placeholder fill handed yosys `trial<LIB>A/...` while the report, whose
# header must stay `<module>` / `<liberty>`, named `trial&A/...`.
AMP_LIBERTY = "lib/trial&A/sky130_fd_sc_hd__tt_025C_1v80.lib"

# `stat` output as yosys -t writes it into the tee -o file: timestamped lines
# in the committed records' layout.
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
# dfxtp + edfxtp + sdfxtp + dlxtp
SKY130_FLOPS = 5 + 4 + 1 + 3
ABC_TMPDIR = "_tmp_yosys-abc-STUB01"
ABC_CMDS = ["strash", "&get -n; &fraig -x; &put", "scorr", "dc2", "dretime",
            "strash", "&get -n; &dch -f; &nf; &put"]
CASE_C = "C-abc-standalone"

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
case $cmd in *-nocleanup*)
  # abc -nocleanup -showtmp: the extraction banner names the kept temp dir
  # (relative to the repo root) and TMPDIR hosts the genlib staging dir
  t=${STUB_ABC_TMPDIR-_tmp_yosys-abc-STUB01}
  mkdir -p "$t"; printf 'stub input.blif for %s\n' "$m" > "$t/input.blif"
  echo "[00003.5] ABC: Extracting gate netlist of module \`\\$m' to \`$t/input.blif'.." >> "$log"
  [ -n "${TMPDIR-}" ] && [ -z "${STUB_ABC_NOGENLIB-}" ] && mkdir -p "$TMPDIR/_stage" \
    && echo 'GATE fake 1 0' > "$TMPDIR/_stage/stdcells.genlib"
  ;;
esac
exit 0
'''

STUB_ABC = r'''#!/usr/bin/env bash
# stub yosys-abc: `-c 'source "<script>"'` replays the echo/time/write lines
# and succeeds silently on the real ABC commands. STUB_ABC_FAIL=<cmd> fails
# that command, STUB_ABC_KILL=<cmd> aborts the session with status 124
# part-way through that step (what `timeout` reports for a killed run). Each
# `time` reports 0.<n> s, n counting from the first call, so a step's wall_s
# identifies the `time` attributed to it.
[ "$1" = -q ] && { echo "UC Berkeley, ABC 1.01 (compiled stub)"; exit 0; }
s=${2#source \"}; s=${s%\"}
cat "$s" >> "$STUB_ABC_RECORD"
n=0
while IFS= read -r line; do
  if [ "$line" = "${STUB_ABC_FAIL-}" ]; then echo "** cmd error: $line"; continue; fi
  [ "$line" = "${STUB_ABC_KILL-}" ] && exit 124
  case $line in
    'echo '*) echo "${line#echo }" ;;
    time) n=$((n+1)); echo "elapse: 0.$n seconds" ;;
    write_blif\ *) f=${line#write_blif }; printf '.model stub\n.end\n' > "${f//\"/}" ;;
  esac
done < "$s"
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
    """A fixture repo: copies of profile.sh and routes-batch.sh under
    flow/synth/ (each script cd's to its own grandparent and reads
    rtl/baseband.f there), the filelist, a dummy liberty, the stat payload and
    the stub bin/ ahead of PATH.
    `timev=None` keeps the script byte for byte (the host's /usr/bin/time
    decides); "stub" / "missing" repoint its `TIMEV=/usr/bin/time` literal at
    bin/time / at a path that does not exist. Returns (script, env)."""
    (tmp_path / "flow" / "synth").mkdir(parents=True)
    (tmp_path / "rtl").mkdir()
    (tmp_path / "lib").mkdir()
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
    batch = script.with_name("routes-batch.sh")
    batch.write_text(BATCH_SCRIPT.read_text())
    batch.chmod(0o755)
    (tmp_path / "rtl" / "baseband.f").write_text(FILELIST)
    (tmp_path / LIBERTY).write_text("library(sky130_fd_sc_hd) {\n  cell (dfxtp_1) { }\n}\n")
    (tmp_path / "stat.txt").write_text(STAT)
    for name, body in (("yosys", STUB_YOSYS), ("yosys-abc", STUB_ABC), ("time", STUB_TIME)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
           "HOME": str(tmp_path),
           "STUB_RECORD": str(tmp_path / "yosys.record"),
           "STUB_ABC_RECORD": str(tmp_path / "abc.record"),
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


def without_wall(row):
    return {k: v for k, v in row.items() if k != "wall_s"}


def without_measurements(row):
    return {k: v for k, v in row.items() if k not in ("wall_s", "peak_rss_kb")}


def run_batch(script, env, out, modules, lib=LIBERTY):
    """routes-batch.sh from the fixture repo with its KEY=VALUE shard arguments:
    `out` as ROUTES_OUT, `modules` as ROUTES_MODULES and `lib` as SYNTH_LIB
    (its default names flow/build/synth-batch-lib/, absent here)."""
    return subprocess.run(
        ["bash", str(script.with_name("routes-batch.sh")), f"ROUTES_OUT={out}",
         f"ROUTES_MODULES={modules}", f"SYNTH_LIB={lib}"],
        capture_output=True, text=True, timeout=120, cwd=script.parents[2], env=env,
        check=False)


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


@pytest.mark.parametrize("route_args, route, command, tail, timeout_s", [
    (("-r", "noabc_minmap", "-L", LIBERTY), "noabc_minmap",
     "synth -top <module> -noabc; dfflibmap -liberty <liberty>; "
     "abc -liberty <liberty> -script +strash;,map",
     f"hierarchy -check -top mod_ok; synth -top mod_ok -noabc; "
     f"dfflibmap -liberty {LIBERTY}; abc -liberty {LIBERTY} -script +strash;,map; ",
     300),
    (("-r", "noabc_abc9", "-L", LIBERTY), "noabc_abc9",
     "synth -top <module> -abc9",
     f"read_liberty -lib {LIBERTY}; hierarchy -check -top mod_ok; "
     "synth -top mod_ok -abc9; ",
     300),
])
def test_mapping_routes_substitute_the_liberty_and_count_its_flops(
        tmp_path, route_args, route, command, tail, timeout_s):
    script, env = make_tree(tmp_path)
    r = run(script, env, *route_args, "-o", "out", "mod_ok")
    assert r.returncode == 0, r.stderr
    d = load(tmp_path, "out/profile.json")
    assert (d["route"], d["liberty"], d["timeout_s"], d["noabc"]) == (
        route, LIBERTY, timeout_s, False)
    assert d["command"] == command
    assert [row["module"] for row in d["rows"]] == ["mod_ok"]
    row = d["rows"][0]
    # liberty flops count under the liberty's prefix (file basename before __)
    assert (row["status"], row["cells"], row["flops"], row["route"],
            row["timeout_s"]) == ("ok", 46726, GENERIC_FLOPS + SKY130_FLOPS, route,
                                  timeout_s)
    assert yosys_runs(tmp_path)[0]["CMD"] == READS + tail + "tee -o out/logs/mod_ok.stat stat"


@pytest.mark.parametrize("route, command, route_cmd, lib_uses", [
    ("noabc_map",
     "synth -top <module> -noabc; dfflibmap -liberty <liberty>; abc -liberty <liberty>",
     "hierarchy -check -top mod_ok; synth -top mod_ok -noabc; "
     "dfflibmap -liberty {lib}; abc -liberty {lib}; ", 2),
    ("noabc_mapfast",
     "synth -top <module> -noabc; dfflibmap -liberty <liberty>; abc -fast -liberty <liberty>",
     "hierarchy -check -top mod_ok; synth -top mod_ok -noabc; "
     "dfflibmap -liberty {lib}; abc -fast -liberty {lib}; ", 2),
    ("noabc_abc9",
     "synth -top <module> -abc9",
     "read_liberty -lib {lib}; hierarchy -check -top mod_ok; "
     "synth -top mod_ok -abc9; ", 1),
    ("noabc_minmap",
     "synth -top <module> -noabc; dfflibmap -liberty <liberty>; "
     "abc -liberty <liberty> -script +strash;,map",
     "hierarchy -check -top mod_ok; synth -top mod_ok -noabc; "
     "dfflibmap -liberty {lib}; abc -liberty {lib} -script +strash;,map; ", 2),
])
def test_mapping_routes_pass_an_ampersand_liberty_path_literally(
        tmp_path, route, command, route_cmd, lib_uses):
    script, env = make_tree(tmp_path)
    amp = tmp_path / AMP_LIBERTY
    amp.parent.mkdir()
    amp.write_text((tmp_path / LIBERTY).read_text())
    r = run(script, env, "-r", route, "-L", AMP_LIBERTY, "-o", "out", "mod_ok")
    assert r.returncode == 0, r.stderr
    d = load(tmp_path, "out/profile.json")
    # the report names the file -L named, under the header as on record
    assert d["liberty"] == AMP_LIBERTY
    assert d["command"] == command
    row = d["rows"][0]
    assert (row["module"], row["status"], row["route"]) == ("mod_ok", "ok", route)
    assert (row["cells"], row["flops"]) == (46726, GENERIC_FLOPS + SKY130_FLOPS)
    # and yosys gets that very path at every pass that reads the liberty
    cmd = yosys_runs(tmp_path)[0]["CMD"]
    assert cmd == READS + route_cmd.format(lib=AMP_LIBERTY) + "tee -o out/logs/mod_ok.stat stat"
    assert cmd.count(AMP_LIBERTY) == lib_uses and "<LIB>" not in cmd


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


def test_bad_route_and_n_with_route_exit_2_before_any_run(tmp_path):
    script, env = make_tree(tmp_path)
    r = run(script, env, "-r", "bogus")
    assert r.returncode == 2 and "profile: unknown route 'bogus'" in r.stderr
    r = run(script, env, "-n", "-r", "noabc_minmap", "-L", LIBERTY)
    assert r.returncode == 2 and "profile: -n cannot be combined with -r noabc_minmap" in r.stderr
    assert yosys_runs(tmp_path) == []
    assert not (tmp_path / "out").exists()


def test_alternate_liberty_prefix_counts_only_its_own_flops(tmp_path):
    script, env = make_tree(tmp_path)
    otherlib = "lib/otherlib__tt_025C_1v80.lib"
    (tmp_path / otherlib).write_text("library(otherlib) {\n  cell (dfxtp_1) { }\n}\n")
    r = run(script, env, "-r", "noabc_minmap", "-L", otherlib, "-o", "out", "mod_ok")
    assert r.returncode == 0, r.stderr
    row = load(tmp_path, "out/profile.json")["rows"][0]
    # another liberty: generic + otherlib flops only, no sky130 cells
    assert (row["status"], row["cells"], row["flops"]) == ("ok", 46726, GENERIC_FLOPS + 10)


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


def test_diag_cases_ok_with_time_and_cleanup(tmp_path):
    script, env = make_tree(tmp_path, timev="stub")
    r = run(script, env, "-d", "-o", "out", "mod_ok")
    assert r.returncode == 0 and r.stdout == "wrote out/diag.json\n"
    d = load(tmp_path, "out/diag.json")
    assert (d["tool"], d["timeout_s"]) == ("Yosys 0.67 (git sha1 STUB)", 300)
    a, b, c = d["cases"]
    assert without_wall(a) == {"module": "mod_ok", "case": "A-env", "status": "ok",
                               "peak_rss_kb": 4242, "env": "COLUMNS=1000 TMPDIR=/tmp stdbuf"}
    blif = "stub input.blif for mod_ok\n"
    assert without_wall(b) == {"module": "mod_ok", "case": "B-keeptmp", "status": "ok",
                               "peak_rss_kb": 4242, "abc_tmpdir": ABC_TMPDIR,
                               "input_blif_exists": True, "input_blif_bytes": len(blif),
                               "input_blif_sha256_16":
                                   hashlib.sha256(blif.encode()).hexdigest()[:16]}
    assert isinstance(a["wall_s"], float) and isinstance(b["wall_s"], float)
    assert without_wall(c) == {"module": "mod_ok", "case": CASE_C, "status": "ok",
                               "commands": [{"cmd": cmd, "wall_s": round(0.2 + 0.1 * i, 1),
                                             "status": "ok"}
                                            for i, cmd in enumerate(ABC_CMDS)]}
    runs = yosys_runs(tmp_path)
    assert [(x["COLUMNS"], x["TMPDIR"]) for x in runs] == [
        ("1000", "/tmp"), ("", "out/diag/mod_ok")]
    assert runs[0]["CMD"] == READS + "hierarchy -check -top mod_ok; synth -top mod_ok"
    assert runs[1]["CMD"] == (READS + "hierarchy -check -top mod_ok; synth -top mod_ok -noabc; "
                              "abc -nocleanup -showtmp")
    assert read_lines(tmp_path, "time.record") == [
        f"-v -o out/diag/mod_ok/case{c}.time timeout -k 5 300 yosys -q -t -d "
        f"-l out/diag/mod_ok/case{c}.log -p {cmd}"
        for c, cmd in (("A", runs[0]["CMD"]), ("B", runs[1]["CMD"]))]
    # one yosys-abc session: the kept blif and the genlib, then the marked script
    genlib = "out/diag/mod_ok/_stage/stdcells.genlib"
    abc = (tmp_path / "abc.record").read_text()
    assert abc.startswith(f'echo __CASEC_BEGIN__\nread_blif "{ABC_TMPDIR}/input.blif"\n'
                          f'read_library "{genlib}"\ntime\n')
    assert abc.endswith('write_blif "out/diag/mod_ok/caseC-out.blif"\necho __CASEC_DONE__\n')
    assert abc.count("echo __CASEC_STEP_START__") == 7
    # the kept ABC temp dir and the case C scratch go; logs and the genlib stay
    assert not (tmp_path / ABC_TMPDIR).exists()
    assert (tmp_path / genlib).exists()
    assert (tmp_path / "out/diag/mod_ok/caseC.log").exists()
    assert not (tmp_path / "out/diag/mod_ok/caseC.script").exists()
    assert not (tmp_path / "out/diag/mod_ok/caseC-out.blif").exists()


@pytest.mark.parametrize("stub, status, commands", [
    ({"STUB_ABC_FAIL": "dc2"}, "error",
     [("strash", 0.2, "ok"), ("&get -n; &fraig -x; &put", 0.3, "ok"),
      ("scorr", 0.4, "ok"), ("dc2", None, "error")]),
    ({"STUB_ABC_KILL": "&fraig -x"}, "timeout",
     [("strash", 0.2, "ok"), ("&get -n; &fraig -x; &put", None, "timeout")]),
])
def test_diag_case_c_error_and_timeout(tmp_path, stub, status, commands):
    script, env = make_tree(tmp_path)
    r = run(script, env, "-d", "-o", "out", "mod_ok", stub=stub)
    assert r.returncode == 0, r.stderr
    a, b, c = load(tmp_path, "out/diag.json")["cases"]
    assert (a["status"], b["status"]) == ("ok", "ok")
    assert (c["case"], c["status"]) == (CASE_C, status)
    assert len(c["commands"]) == len(commands)
    for got, (cmd, wall, st) in zip(c["commands"], commands):
        assert (got["cmd"], got["status"]) == (cmd, st)
        if st == "timeout":
            # the budget left after the steps that completed
            assert isinstance(got["wall_s"], float) and got["wall_s"] >= 0.0
        else:
            assert got["wall_s"] == wall
    assert not (tmp_path / ABC_TMPDIR).exists()


def test_diag_statuses_without_blif_skip_case_c(tmp_path):
    script, env = make_tree(tmp_path, timev="missing")     # no GNU time: RSS null in every row
    r = run(script, env, "-d", "-o", "out", "mod_ok", "mod_tmo", "mod_err")
    assert r.returncode == 0
    cases = {(c["module"], c["case"][0]): c for c in load(tmp_path, "out/diag.json")["cases"]}
    assert (cases[("mod_ok", "A")]["status"], cases[("mod_ok", "B")]["status"]) == ("ok", "ok")
    assert all(c["peak_rss_kb"] is None for (m, case), c in cases.items() if case in "AB")
    assert not (tmp_path / "out/diag/mod_ok/caseA.time").exists()
    for m, status in (("mod_tmo", "timeout"), ("mod_err", "error")):
        assert (cases[(m, "A")]["status"], cases[(m, "B")]["status"]) == (status, status)
        assert without_wall(cases[(m, "B")]) == {
            "module": m, "case": "B-keeptmp", "status": status, "peak_rss_kb": None,
            "abc_tmpdir": "null", "input_blif_exists": False, "input_blif_bytes": None,
            "input_blif_sha256_16": "null"}
        assert cases[(m, "C")] == {"module": m, "case": CASE_C, "status": "skipped",
                                   "wall_s": None, "commands": []}
    # only mod_ok reached yosys-abc
    assert (tmp_path / "abc.record").read_text().count("echo __CASEC_BEGIN__") == 1


def test_diag_case_c_without_genlib_is_an_error_and_cleanup_stays_guarded(tmp_path):
    script, env = make_tree(tmp_path)
    r = run(script, env, "-d", "-o", "out", "mod_ok",
            stub={"STUB_ABC_NOGENLIB": "1", "STUB_ABC_TMPDIR": "not_an_abc_dir"})
    assert r.returncode == 0, r.stderr
    a, b, c = load(tmp_path, "out/diag.json")["cases"]
    assert (a["status"], b["status"]) == ("ok", "ok")
    assert b["abc_tmpdir"] == "not_an_abc_dir"
    assert c == {"module": "mod_ok", "case": CASE_C, "status": "error", "wall_s": 0.0,
                 "commands": [{"cmd": "read_library", "wall_s": None, "status": "error"}]}
    assert "stdcells.genlib not found" in (tmp_path / "out/diag/mod_ok/caseC.log").read_text()
    assert read_lines(tmp_path, "abc.record") == []
    # the cleanup is guarded on the abc pass's naming: this dir is left alone
    assert (tmp_path / "not_an_abc_dir/input.blif").exists()


def test_routes_batch_merges_only_the_routes_it_ran(tmp_path):
    script, env = make_tree(tmp_path)
    leaves = ["mod_ok", "mod_tmo"]
    merge_order = sorted(ROUTES)
    r = run_batch(script, env, "rec", " ".join(leaves))
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    assert r.stdout == (
        "== step 1: stall diagnostics (profile.sh -d), 300s cap per run\n"
        "wrote rec/diag.json\n"
        "== step 2: trial routes (profile.sh -r), 300s cap per run\n"
        + "".join(f"wrote rec/routes/{route}/profile.json\n" for route in ROUTES)
        + "wrote rec/profile.json\n")
    meta = (tmp_path / "rec/run-meta.txt").read_text().splitlines()
    assert "yosys: Yosys 0.67 (git sha1 STUB)" in meta
    assert "yosys-abc: UC Berkeley, ABC 1.01 (compiled stub)" in meta
    assert f"liberty: {LIBERTY}" in meta
    clean = load(tmp_path, "rec/profile.json")
    assert {k: v for k, v in clean.items() if k != "rows"} == {
        "tool": "Yosys 0.67 (git sha1 STUB)", "timeout_s": 300, "liberty": LIBERTY,
        "note": "issue 201 step-2 trial routes, sequential inside one repo-script "
                "shard; cells/flops are mapped liberty counts for the noabc_map* "
                "routes; cell counts are not timing claims"}
    assert [(row["route"], row["module"], row["status"]) for row in clean["rows"]] == [
        (route, m, status) for route in merge_order
        for m, status in (("mod_ok", "ok"), ("mod_tmo", "timeout"))]
    per_route = {route: load(tmp_path, f"rec/routes/{route}/profile.json")["rows"]
                 for route in ROUTES}
    assert [without_measurements(row) for row in clean["rows"]] == [
        without_measurements(row) for route in merge_order for row in per_route[route]]

    standalone = tmp_path / "rec/routes/noabc/profile.json"
    r = run(script, env, "-n", "-o", "rec/routes/noabc", "mod_ok")
    assert r.returncode == 0, r.stderr
    assert [row["route"] for row in json.loads(standalone.read_text())["rows"]] == ["noabc"]
    before = standalone.read_bytes()

    r = run_batch(script, env, "rec", " ".join(leaves))
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    reused = load(tmp_path, "rec/profile.json")
    assert [without_measurements(row) for row in reused["rows"]] == [
        without_measurements(row) for row in clean["rows"]]
    assert {k: v for k, v in reused.items() if k != "rows"} == {
        k: v for k, v in clean.items() if k != "rows"}
    assert standalone.read_bytes() == before


def test_routes_batch_merges_with_a_newline_in_the_outdir(tmp_path):
    script, env = make_tree(tmp_path)
    leaves = ["mod_ok", "mod_tmo"]
    expected = [(route, m) for route in sorted(ROUTES) for m in leaves]
    r = run_batch(script, env, "rec", " ".join(leaves))
    assert r.returncode == 0, r.stderr
    ordinary = load(tmp_path, "rec/profile.json")
    assert [(row["route"], row["module"]) for row in ordinary["rows"]] == expected

    out = "rec\nname"
    # a standalone profile an earlier run left beside the batch's routes
    standalone = tmp_path / out / "routes/noabc/profile.json"
    r = run(script, env, "-n", "-o", f"{out}/routes/noabc", "mod_ok")
    assert r.returncode == 0, r.stderr
    before = standalone.read_bytes()

    r = run_batch(script, env, out, " ".join(leaves))
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    assert r.stdout == (
        "== step 1: stall diagnostics (profile.sh -d), 300s cap per run\n"
        f"wrote {out}/diag.json\n"
        "== step 2: trial routes (profile.sh -r), 300s cap per run\n"
        + "".join(f"wrote {out}/routes/{route}/profile.json\n" for route in ROUTES)
        + f"wrote {out}/profile.json\n")
    merged = load(tmp_path, f"{out}/profile.json")
    assert [(row["route"], row["module"]) for row in merged["rows"]] == expected
    # cells/flops are not compared across the two names: the stub yosys lifts
    # the stat path out of the -p string with a line-based sed, so it replays
    # no stat when the path holds a newline
    per_route = {route: load(tmp_path, f"{out}/routes/{route}/profile.json")["rows"]
                 for route in ROUTES}
    assert [without_measurements(row) for row in merged["rows"]] == [
        without_measurements(row) for route in sorted(ROUTES) for row in per_route[route]]
    assert {k: v for k, v in merged.items() if k != "rows"} == {
        k: v for k, v in ordinary.items() if k != "rows"}
    assert standalone.read_bytes() == before


def test_routes_batch_passes_an_ampersand_synth_lib_through(tmp_path):
    script, env = make_tree(tmp_path)
    amp = tmp_path / AMP_LIBERTY
    amp.parent.mkdir()
    amp.write_text((tmp_path / LIBERTY).read_text())
    r = run_batch(script, env, "rec", "mod_ok", lib=AMP_LIBERTY)
    assert r.returncode == 0, r.stderr
    merged = load(tmp_path, "rec/profile.json")
    assert merged["liberty"] == AMP_LIBERTY
    assert f"liberty: {AMP_LIBERTY}" in (tmp_path / "rec/run-meta.txt").read_text()
    # the four step-2 routes are the runs that read the liberty (step 1's
    # diagnostics name none); each gets the override as it was passed
    step2 = [x["CMD"] for x in yosys_runs(tmp_path) if "liberty" in x["CMD"]]
    assert len(step2) == len(ROUTES)
    assert all(AMP_LIBERTY in cmd and "<LIB>" not in cmd for cmd in step2)
    per_route = [load(tmp_path, f"rec/routes/{route}/profile.json") for route in ROUTES]
    assert all(d["liberty"] == AMP_LIBERTY for d in per_route)
