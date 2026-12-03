"""BER sweep driver: grids, stop rule, row verdict, shards and the JSON contract.

The statistics, seeding and shared scaffolding these exercise through the driver
are tested directly in test_sweep_common.py."""

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SWEEP = os.path.join(HERE, "..", "sweep", "ber_sweep.py")
sys.path[:0] = [os.path.join(HERE, "..", "sweep")]
import ber_sweep  # noqa: E402
import cm_a  # noqa: E402
import sweep_common  # noqa: E402


def test_capped_point_is_an_upper_bound_and_measured_point_is_not():
    capped = ber_sweep.run_point("t", 0, cm_a.CmAParams(), 37, 3, 100, 1)
    assert capped["errors"] == 0 and capped["stopped_by"] == "packet_cap" and capped["bound_only"]
    assert capped["packets"] == 3 and capped["label"] == "simulated, CM-A"
    assert capped["cp_upper"] > 0.0 and capped["cp_lower"] == 0.0
    noisy = ber_sweep.run_point("t", 1, cm_a.CmAParams(ebn0_db=6.0, cfo_hz=0.0), 37, 200, 100, 1)
    assert noisy["errors"] >= 100 and noisy["stopped_by"] == "errors" and not noisy["bound_only"]
    assert noisy["cp_lower"] <= noisy["ber"] <= noisy["cp_upper"]


def _run(tmp_path, name, *extra):
    out = tmp_path / name / "ber.json"
    t0 = time.time()
    subprocess.run([sys.executable, SWEEP, "--quick", "--out", str(out), *extra],
                   check=True, capture_output=True, text=True)
    return out, time.time() - t0


@pytest.fixture(scope="module")
def quick(tmp_path_factory):
    """One default quick run: report path, stdout and wall time."""
    out = tmp_path_factory.mktemp("quick") / "ber.json"
    t0 = time.time()
    proc = subprocess.run([sys.executable, SWEEP, "--quick", "--out", str(out)],
                          check=True, capture_output=True, text=True)
    return out, proc.stdout, time.time() - t0


def test_quick_run_contract_and_byte_identical_reruns(tmp_path, quick):
    a, _, elapsed = quick
    b, _ = _run(tmp_path, "b")
    assert elapsed < 300
    assert a.read_bytes() == b.read_bytes()
    c, _ = _run(tmp_path, "c", "--seed", "2")
    assert a.read_bytes() != c.read_bytes()

    rep = json.loads(a.read_text())
    assert rep["label"] == "simulated, CM-A" and rep["prng"]["family"] == "PCG64"
    assert rep["prng"]["numpy_version"] and rep["sim_git_sha"]
    text = a.read_text()
    assert "timestamp" not in text and "hostname" not in text
    need = {"seed", "errors", "bits", "cp_lower", "cp_upper", "clipped_samples", "label",
            "stopped_by", "bound_only", "ebn0_db", "impairments", "row_id"}
    assert rep["points"]
    for p in rep["points"]:
        assert need <= set(p) and p["label"] == "simulated, CM-A"
        assert p["cp_lower"] <= p["ber"] <= p["cp_upper"] + 1e-12
        assert p["bound_only"] == (p["errors"] < rep["stop_rule"]["min_errors"])
    assert len({p["seed"] for p in rep["points"]}) == len(rep["points"])


def test_quick_negative_control_is_flagged_and_visibly_worse(quick):
    rep = json.loads(quick[0].read_text())
    ctrl = [p for p in rep["points"] if p["negative_control"]]
    assert len(ctrl) == 1 and ctrl[0]["out_of_spec"]
    assert abs(ctrl[0]["impairments"]["cfo_hz"]) > 250e3
    in_spec = [p for p in rep["points"] if not p["out_of_spec"] and p["ebn0_db"] == 16.0]
    assert ctrl[0]["ber"] > 10 * max(p["ber"] for p in in_spec)
    assert "negative_control" not in rep["rows"] and all(not p["out_of_spec"] for p in in_spec)


def test_grids_cover_both_extremes_and_zero():
    offs = {p[1].cfo_hz for p in ber_sweep.full_grid() if p[0] == "le1m_cfo"}
    assert {-150e3, 0.0, 150e3} <= offs
    clocks = {p[1].clock_ppm for p in ber_sweep.full_grid() if p[0] == "le1m_clock"}
    assert {-100.0, 0.0, 100.0} <= clocks
    assert all(p[2] == ber_sweep.PAYLOAD_MAX for p in ber_sweep.full_grid() if p[0] == "le1m_clock")
    assert {p[1].ebn0_db for p in ber_sweep.full_grid()} >= {16.0}


def test_row_summary_reports_not_asserts():
    pts = [{"row_id": "r", "ebn0_db": 16.0, "cp_upper": 5e-4, "bound_only": True,
            "negative_control": False, "out_of_spec": False},
           {"row_id": "r", "ebn0_db": 16.0, "cp_upper": 2e-3, "bound_only": False,
            "negative_control": False, "out_of_spec": False},
           {"row_id": "r", "ebn0_db": 12.0, "cp_upper": 9e-1, "bound_only": False,
            "negative_control": False, "out_of_spec": False}]
    r = ber_sweep.row_summary(pts)["r"]
    assert r["points"] == 2 and r["worst_cp_upper"] == 2e-3
    assert r["upper_bound_meets_target"] is False and r["all_points_measured"] is False


def test_row_summary_worst_packet_loss_is_max_over_on_target_in_spec_points():
    """Decision 0009's per-row view: ``worst_packet_loss`` is the max over the
    row's on-target, in-spec, non-control points, and a point missing the key
    counts as 0.0. Pins the field against silent drops (#192) — without this
    test, deleting ``worst_fields=("packet_loss",)`` at the call site passes CI."""
    good = {"row_id": "r", "ebn0_db": ber_sweep.TARGET_EBN0_DB, "cp_upper": 5e-4,
            "bound_only": False, "negative_control": False, "out_of_spec": False}
    pts = [dict(good, packet_loss=2e-2),
           dict(good, cp_upper=6e-4),                          # no packet_loss key -> 0.0
           dict(good, ebn0_db=12.0, packet_loss=0.5),          # off-target Eb/N0
           dict(good, out_of_spec=True, packet_loss=0.5),
           dict(good, negative_control=True, packet_loss=0.5)]
    r = ber_sweep.row_summary(pts)["r"]
    assert r["worst_packet_loss"] == 2e-2


# --------------------------------- conjunctive LE row verdict (issue #156)

def _graded(row_id="r", cp_upper=5e-4, packet_loss=1e-3, **kw):
    p = {"row_id": row_id, "ebn0_db": ber_sweep.TARGET_EBN0_DB, "cp_upper": cp_upper,
         "packet_loss": packet_loss, "bound_only": False,
         "negative_control": False, "out_of_spec": False}
    p.update(kw)
    return p


def test_row_passes_only_when_both_bounds_hold():
    """Decision 0011: the row verdict is the conjunction of the BER upper bound
    and the graded packet-loss ceiling. A row whose BER bound meets 1e-3 while
    its loss exceeds the ceiling must fail — the failure mode the issue is
    about: a receiver that delivers short records on a few percent of packets
    passes every pre-0011 ratified LE row while losing those packets."""
    r = ber_sweep.row_summary([_graded()])["r"]
    assert r["target_ber"] == ber_sweep.TARGET_BER
    assert r["target_packet_loss"] == ber_sweep.TARGET_PACKET_LOSS
    assert r["row_passes"] is True

    r = ber_sweep.row_summary([_graded(packet_loss=2e-2)])["r"]
    assert r["upper_bound_meets_target"] is True
    assert r["packet_loss_meets_target"] is False
    assert r["row_passes"] is False

    r = ber_sweep.row_summary([_graded(cp_upper=2e-3, packet_loss=1e-3)])["r"]
    assert r["packet_loss_meets_target"] is True
    assert r["row_passes"] is False

    r = ber_sweep.row_summary([_graded(cp_upper=2e-3, packet_loss=2e-2)])["r"]
    assert r["row_passes"] is False


def test_row_loss_verdict_uses_graded_points_only():
    """Only ratified-Eb/N0 in-spec points feed the loss aggregate. The committed
    record carries le1m_drift packet_loss 6.17e-02 at 12 dB — below the ratified
    Eb/N0, correctly excluded by row_summary()'s filter; letting it reach the
    verdict would fail the row spuriously."""
    pts = [_graded(packet_loss=1e-3),
           _graded(cp_upper=9e-1, packet_loss=6.17e-2, ebn0_db=12.0),
           _graded(packet_loss=1.0, negative_control=True),
           _graded(packet_loss=1.0, out_of_spec=True)]
    r = ber_sweep.row_summary(pts)["r"]
    assert r["points"] == 1
    assert r["worst_packet_loss"] == 1e-3
    assert r["row_passes"] is True


def test_row_loss_verdict_uses_packet_loss_as_emitted():
    """Decision 0011 binds ``packet_loss`` as emitted — the fraction of packets
    not delivered intact (sync miss or wrong-length delivery) — not a
    recomputation from the per-class counters. The record says which quantity
    it binds; the verdict applies that quantity as written."""
    p = _graded(packet_loss=2e-2)
    p["sync_misses"] = 0
    p["undelivered_packets"] = 0
    r = ber_sweep.row_summary([p])["r"]
    assert r["packet_loss_meets_target"] is False and r["row_passes"] is False


def test_row_summary_with_no_graded_points_has_no_rows():
    """An empty or fully-ungraded sweep produces no row and no verdict — never
    a silently passing one."""
    only_nc = _graded(packet_loss=0.0, negative_control=True)
    assert ber_sweep.row_summary([only_nc]) == {}


def test_quick_run_prints_both_verdicts(quick):
    row_lines = [ln for ln in quick[1].splitlines() if ln.startswith("row ")]
    assert row_lines
    for ln in row_lines:
        assert "packet loss" in ln
        assert "row passes" in ln
        assert "reported, not asserted" in ln


# ------------------------------------ undelivered-packet accounting (issue #133)

def _noiseless():
    """A channel no noise, offset or clock error can touch: charges come only
    from the injected length-field flip."""
    return cm_a.CmAParams(ebn0_db=float("inf"), cfo_hz=0.0, clock_ppm=0.0)


def _flip_tx_length_bit(bit):
    """Flip one bit of the on-air length octet (tx[48:56], LSB first): the
    packet the receiver demodulates really does carry the corrupted field,
    exactly as a noise hit delivers it. 37 with bit ``bit`` flipped."""
    real = cm_a.generate_packet

    def wrapper(tx, params, rng):
        tx = list(tx)
        tx[48 + bit] ^= 1
        return real(tx, params, rng)

    return wrapper


def _force_sync_miss(rx):
    rx["synced"] = False


def _demodulate_wrapper(mutate):
    real = ber_sweep.le1m_rx.demodulate

    def wrapper(iq, flags=None, gain=None, **kw):
        rx = real(iq, flags, gain, **kw)
        mutate(rx)
        return rx

    return wrapper


def test_length_flip_charges_only_demodulated_bits(monkeypatch):
    """Issue #133: the receiver derives its output length from the received
    length field. Bit 5 flipped (37 reads as 5, and the flip is inside the
    delivered 80 bits) makes it return 80 of the 336 PDU+CRC bits; the 256
    un-demodulated tail bits are not wrong decisions and must not be charged.
    The no-flip control charges 0, so the assertion cannot pass vacuously."""
    control = ber_sweep.run_point("t", 0, _noiseless(), 37, 1, 100, 1)
    assert control["packets"] == 1
    assert control["errors"] == 0 and control["bits"] == 336
    assert control["undelivered_packets"] == 0 and control["crc_failures"] == 0

    monkeypatch.setattr(cm_a, "generate_packet", _flip_tx_length_bit(5))
    flipped = ber_sweep.run_point("t", 0, _noiseless(), 37, 1, 100, 1)
    assert flipped["packets"] == 1 and flipped["errors"] == 1
    assert flipped["bits"] == 16 + 8 * 5 + 24            # the delivered prefix only
    assert flipped["undelivered_packets"] == 1 and flipped["crc_failures"] == 1


def test_overlong_delivery_is_counted_undelivered_not_charged(monkeypatch):
    """Bit 6 flipped (37 reads as 101) makes the receiver demodulate past the
    packet end until the record exhausts; the surplus bits are handled
    explicitly — the packet is counted undelivered and only the comparable
    prefix is scored — never folded into a bit-error charge."""
    monkeypatch.setattr(cm_a, "generate_packet", _flip_tx_length_bit(6))
    pt = ber_sweep.run_point("t", 0, _noiseless(), 37, 1, 100, 1)
    assert pt["packets"] == 1 and pt["errors"] == 1 and pt["bits"] == 336
    assert pt["undelivered_packets"] == 1 and pt["crc_failures"] == 1


def test_sync_miss_convention_is_unchanged(monkeypatch):
    """A sync-missed packet still counts as every PDU+CRC bit in error — the
    convention the committed record documents as ``missed_packet_counts_as``.
    It has its own counter and is not an undelivered wrong-length delivery."""
    monkeypatch.setattr(ber_sweep.le1m_rx, "demodulate",
                        _demodulate_wrapper(_force_sync_miss))
    missed = ber_sweep.run_point("t", 0, _noiseless(), 37, 1, 100, 1)
    assert missed["sync_misses"] == 1
    assert missed["errors"] == 336 and missed["bits"] == 336
    assert missed["undelivered_packets"] == 0


# ------------------------------------------------------------ shards and merge

TINY = ["--packet-cap", "2", "--max-length-packet-cap", "2"]
CLEAN_SHA = "0123456789ab"


def _rows():
    return list(dict.fromkeys(g[0] for g in ber_sweep.full_grid()))


def _rewrite(path, **changes):
    rep = json.loads(path.read_text())
    rep.update(changes)
    path.write_text(json.dumps(rep, indent=1, sort_keys=True) + "\n")


def _drop(path, *keys):
    rep = json.loads(path.read_text())
    for k in keys:
        del rep[k]
    path.write_text(json.dumps(rep, indent=1, sort_keys=True) + "\n")


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    """One non-sharded tiny full run and one tiny shard per row, SHA made clean."""
    root = tmp_path_factory.mktemp("tiny")
    whole = root / "whole.json"
    shards = root / "shards"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sweep_common, "git_sha", lambda: CLEAN_SHA)
        with contextlib.redirect_stdout(io.StringIO()):
            assert ber_sweep.main(["--out", str(whole), *TINY]) == 0
            for row in _rows():
                out = shards / f"{row}.json"
                assert ber_sweep.main(["--only", row, "--out", str(out), *TINY]) == 0
    return whole, shards


def _copy(shards, tmp_path):
    dst = tmp_path / "shards"
    dst.mkdir()
    for f in shards.iterdir():
        (dst / f.name).write_bytes(f.read_bytes())
    return dst


def test_full_grid_appends_negative_control_last_without_moving_seeds():
    grid = ber_sweep.full_grid()
    assert grid[-1][0] == "negative_control" and sum(g[0] == "negative_control" for g in grid) == 1
    assert grid[-1][1:] == ber_sweep.quick_grid()[-1][1:]
    assert grid[-1][3] == {"out_of_spec": True, "negative_control": True}
    assert [g[0] for g in grid[:-1]].count("le1m_uniform") == 4
    assert len(grid) == 93      # 92 pre-existing points keep indices 0..91


def test_single_row_shard_defaults_to_named_file(tmp_path, monkeypatch):
    monkeypatch.setattr(sweep_common, "SIM", str(tmp_path))
    monkeypatch.setattr(sweep_common, "git_sha", lambda: CLEAN_SHA)
    assert ber_sweep.main(["--only", "le1m_uniform", *TINY]) == 0
    files = list(tmp_path.glob("results/*/shards/*.json"))
    assert [f.name for f in files] == ["le1m_uniform.json"]
    assert files[0].parent.parent.name.endswith(f"-{CLEAN_SHA}")
    rep = json.loads(files[0].read_text())
    assert rep["mode"] == "full" and rep["base_seed"] == 1 and rep["sim_git_sha"] == CLEAN_SHA
    assert rep["sim_git_sha_source"] == ber_sweep.SHA_DERIVED
    assert rep["stop_rule"]["packet_cap"] == 2
    assert {p["row_id"] for p in rep["points"]} == {"le1m_uniform"}
    assert all(p["run_index"] == 0 and p["packets"] <= 2 for p in rep["points"])


def test_negative_control_is_a_valid_shard(tiny):
    rep = json.loads((tiny[1] / "negative_control.json").read_text())
    assert len(rep["points"]) == 1 and rep["points"][0]["negative_control"]
    assert rep["points"][0]["point_index"] == len(ber_sweep.full_grid()) - 1


def test_merge_equals_single_run(tiny, tmp_path):
    whole, shards = tiny
    rep = json.loads(whole.read_text())
    assert rep["sim_git_sha_source"] == ber_sweep.SHA_DERIVED
    out = tmp_path / "ber.json"
    assert ber_sweep.main(["--merge", str(shards), "--out", str(out)]) == 0
    assert json.loads(out.read_text()) == rep
    assert out.read_bytes() == whole.read_bytes()


def _assert_merge_refused(shards, out, capsys, *expected_fragments):
    assert ber_sweep.main(["--merge", str(shards), "--out", str(out)]) == 1
    err = capsys.readouterr().err
    for fragment in expected_fragments:
        assert fragment in err
    assert not out.exists()


def test_merge_refuses_missing_row(tiny, tmp_path, capsys):
    d = _copy(tiny[1], tmp_path)
    (d / "negative_control.json").unlink()
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "negative_control")


def test_merge_refuses_duplicate_row(tiny, tmp_path, capsys):
    d = _copy(tiny[1], tmp_path)
    (d / "copy.json").write_bytes((d / "le1m_cfo.json").read_bytes())
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "duplicate row le1m_cfo")


def _rewrite_shard(path, points):
    rep = json.loads(path.read_text())
    rep["points"] = points
    path.write_text(json.dumps(rep, indent=1, sort_keys=True) + "\n")


@pytest.mark.parametrize("index", ["92", None, 92.0, True])
def test_merge_refuses_non_integer_point_index(tiny, tmp_path, capsys, index):
    d = _copy(tiny[1], tmp_path)
    path = d / "negative_control.json"
    points = json.loads(path.read_text())["points"]
    points[0]["point_index"] = index
    _rewrite_shard(path, points)
    _assert_merge_refused(d, tmp_path / "o.json", capsys,
                          f"row negative_control: expected integer point index, got {index!r}")


def test_merge_refuses_a_point_repeated_within_one_shard(tiny, tmp_path, capsys):
    """Issue #319: a second copy of one point inside a complete single-row
    shard. The per-row index *set* could not see it -- two copies pass the same
    check as one -- so the repeat reached both the point list and the row
    summary, where a graded point counted twice. Each grid point is checked
    exactly once, and the refusal names the repeated point's index and row."""
    d = _copy(tiny[1], tmp_path)
    rep = json.loads((d / "le1m_cfo.json").read_text())
    rep["points"].append(next(p for p in rep["points"] if p["point_index"] == 14))
    _rewrite_shard(d / "le1m_cfo.json", rep["points"])
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "point index 14 (row le1m_cfo)")


def test_merge_refuses_a_point_dropped_from_one_shard(tiny, tmp_path, capsys):
    """The partial-row refusal beside #319: a shard missing one of its points
    is refused, naming the missing grid point rather than passing on a length."""
    d = _copy(tiny[1], tmp_path)
    rep = json.loads((d / "le1m_cfo.json").read_text())
    _rewrite_shard(d / "le1m_cfo.json", [p for p in rep["points"] if p["point_index"] != 14])
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "expected index 14 (row le1m_cfo)")


def test_merge_orders_reversed_shards_like_the_single_run(tiny, tmp_path):
    """Issue #319: validation compares the points sorted by grid index, so a
    shard stored out of index order stays valid and merges to the same bytes."""
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        rep = json.loads(f.read_text())
        _rewrite_shard(f, list(reversed(rep["points"])))
    out = tmp_path / "ber.json"
    assert ber_sweep.main(["--merge", str(d), "--out", str(out)]) == 0
    assert out.read_bytes() == tiny[0].read_bytes()


def test_merge_refuses_seed_mismatch(tiny, tmp_path, capsys):
    d = _copy(tiny[1], tmp_path)
    _rewrite(d / "le1m_clock.json", base_seed=2)
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "base_seed")


def test_merge_refuses_dirty_and_quick_shards(tiny, tmp_path, capsys):
    d = _copy(tiny[1], tmp_path)
    _rewrite(d / "le1m_drift.json", sim_git_sha=CLEAN_SHA + "-dirty")
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "le1m_drift.json")
    (tmp_path / "x").mkdir()
    d2 = _copy(tiny[1], tmp_path / "x")
    _rewrite(d2 / "le1m_drift.json", mode="quick")
    _assert_merge_refused(d2, tmp_path / "o.json", capsys, "mode")


# ------------------------------------- an asserted sim_git_sha (batch sharding)

def test_asserted_sha_is_recorded_as_asserted(tmp_path, monkeypatch):
    """A runner with no repo git root names the commit; the report says so."""
    monkeypatch.setattr(sweep_common, "SIM", str(tmp_path))
    monkeypatch.setattr(sweep_common, "git_sha",
                        lambda: pytest.fail("git must not be consulted for an asserted sha"))
    assert ber_sweep.main(["--only", "le1m_uniform", "--sim-git-sha", CLEAN_SHA, *TINY]) == 0
    files = list(tmp_path.glob("results/*/shards/*.json"))
    assert [f.name for f in files] == ["le1m_uniform.json"]
    assert files[0].parent.parent.name.endswith(f"-{CLEAN_SHA}")
    rep = json.loads(files[0].read_text())
    assert rep["sim_git_sha"] == CLEAN_SHA
    assert rep["sim_git_sha_source"] == ber_sweep.SHA_ASSERTED


@pytest.mark.parametrize("bad", ["", "0123456789AB", "0123", "0123456789ab-dirty",
                                 "unknown", "0123456789ab ", "z123456789ab"])
def test_asserted_sha_must_be_a_bare_hex_commit_id(tmp_path, monkeypatch, bad):
    monkeypatch.setattr(sweep_common, "SIM", str(tmp_path))
    with pytest.raises(SystemExit) as e:
        ber_sweep.main(["--only", "le1m_uniform", "--sim-git-sha", bad, *TINY])
    assert e.value.code == 2
    assert not list(tmp_path.glob("results/**/*.json"))


def test_asserted_sha_is_refused_with_merge(tiny, tmp_path):
    with pytest.raises(SystemExit) as e:
        ber_sweep.main(["--merge", str(tiny[1]), "--out", str(tmp_path / "o.json"),
                        "--sim-git-sha", CLEAN_SHA])
    assert e.value.code == 2
    assert not (tmp_path / "o.json").exists()


def test_merge_refuses_mixed_sha_provenance(tiny, tmp_path, capsys):
    """A derived shard and an asserted one are not the same evidence."""
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        _rewrite(f, sim_git_sha_source=ber_sweep.SHA_ASSERTED)
    _rewrite(d / "le1m_clock.json", sim_git_sha_source=ber_sweep.SHA_DERIVED)
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "sim_git_sha_source")


def test_merge_carries_sha_provenance_through(tiny, tmp_path):
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        _rewrite(f, sim_git_sha_source=ber_sweep.SHA_ASSERTED)
    out = tmp_path / "ber.json"
    assert ber_sweep.main(["--merge", str(d), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["sim_git_sha_source"] == ber_sweep.SHA_ASSERTED


def test_merge_records_the_shards_numpy_not_the_merging_hosts(tiny, tmp_path):
    """A merge runs no simulation, so the PRNG record must come from the shards."""
    shard_numpy = f"0.0.1+not-{ber_sweep.np.__version__}"  # never the host's version
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        _rewrite(f, prng={"family": "PCG64", "numpy_version": shard_numpy})
    out = tmp_path / "ber.json"
    assert ber_sweep.main(["--merge", str(d), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["prng"] == {"family": "PCG64",
                                                  "numpy_version": shard_numpy}
    assert shard_numpy != ber_sweep.np.__version__, "fixture no longer distinguishes the two"


def test_merge_refuses_mixed_numpy_versions(tiny, tmp_path, capsys):
    d = _copy(tiny[1], tmp_path)
    _rewrite(d / "le1m_clock.json", prng={"family": "PCG64", "numpy_version": "0.0.1"})
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "prng")


# ---------------------------------- shard-shape validation in the merge (#143)

MISSING_KEY_CASES = ["prng", "stop_rule", "base_seed", "sim_git_sha", "points"]


@pytest.mark.parametrize("key", MISSING_KEY_CASES)
def test_merge_refuses_a_shard_missing_a_required_key(tiny, tmp_path, capsys, key):
    """The key is dropped from every shard, so the agreement loop cannot catch
    it as a mismatch: the merge must refuse it cleanly, naming the shard and
    key, instead of dying on an uncaught KeyError (issue #143)."""
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        _drop(f, key)
    _assert_merge_refused(d, tmp_path / "o.json", capsys, key, ".json")


def test_merge_carries_a_falsy_shard_prng_through_verbatim(tiny, tmp_path):
    """{} is falsy-but-present: the merge must not fall back to the merging
    host's NumPy, which is the misattribution the prng record exists to prevent
    (issue #143). The shard value is carried through as it stands."""
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        _rewrite(f, prng={})
    out = tmp_path / "ber.json"
    assert ber_sweep.main(["--merge", str(d), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["prng"] == {}


def test_merge_refuses_a_null_shard_prng(tiny, tmp_path, capsys):
    """JSON null is not a PRNG record: refused like a missing key, never
    silently replaced by the merging host's NumPy."""
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        _rewrite(f, prng=None)
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "prng")


def test_merge_refuses_prng_present_in_only_some_shards(tiny, tmp_path, capsys):
    d = _copy(tiny[1], tmp_path)
    _drop(d / "le1m_clock.json", "prng")
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "prng")


def test_merge_refuses_a_partial_stop_rule(tiny, tmp_path, capsys):
    """stop_rule present but missing min_errors: the merge reads the nested
    caps, so a uniform partial stop rule must be refused cleanly, not crash on
    the nested key (issue #143)."""
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        _rewrite(f, stop_rule={"packet_cap": 2, "max_length_packet_cap": 2})
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "min_errors", ".json")


@pytest.mark.parametrize("text", ["42", "[1, 2]", "null"])
def test_merge_refuses_a_non_object_shard(tiny, tmp_path, capsys, text):
    """A shard that is valid JSON but not an object is refused with a
    MergeError naming the file, not an uncaught AttributeError (issue #219)."""
    d = _copy(tiny[1], tmp_path)
    (d / "le1m_clock.json").write_text(text)
    _assert_merge_refused(d, tmp_path / "o.json", capsys, "le1m_clock.json", "not an object")


@pytest.mark.parametrize("value", [42, [1, 2], True])
def test_merge_refuses_a_non_object_stop_rule(tiny, tmp_path, capsys, value):
    d = _copy(tiny[1], tmp_path)
    for f in d.iterdir():
        _rewrite(f, stop_rule=value)
    _assert_merge_refused(d, tmp_path / "o.json", capsys, ".json", "stop_rule", "not an object")


# ------------------------------------------- the committed full-sweep evidence

RESULTS = pathlib.Path(SWEEP).parents[1] / "results"


def _committed_reports():
    return sorted(RESULTS.glob("*/ber.json"))


@pytest.mark.skipif(not _committed_reports(), reason="no committed full-sweep result yet")
@pytest.mark.parametrize("path", _committed_reports(), ids=lambda p: p.parent.name)
def test_committed_result_parses_and_its_negative_control_fails_the_row(path):
    """Append-only evidence: every committed result stays readable, and its
    deterministic negative control stays a visible failure. A capped point is
    never read as a measurement."""
    rep = json.loads(path.read_text())
    assert rep["format"] == sweep_common.FORMAT
    assert rep["mode"] == "full" and rep["label"] == sweep_common.LABEL
    assert not str(rep["sim_git_sha"]).endswith("-dirty")
    assert rep["prng"]["numpy_version"] and rep["prng"]["family"] == "PCG64"

    # the full grid, in grid order
    assert [p["point_index"] for p in rep["points"]] == list(range(len(ber_sweep.full_grid())))

    nc = [p for p in rep["points"] if p["negative_control"]]
    assert len(nc) == 1, "exactly one deterministic negative control"
    assert nc[0]["out_of_spec"], "the control is out of spec and excluded from rows"
    assert nc[0]["cp_upper"] > ber_sweep.TARGET_BER, "the control must visibly fail the row"
    assert nc[0]["row_id"] not in rep["rows"]

    for row_id, r in rep["rows"].items():
        assert r["ebn0_db"] == ber_sweep.TARGET_EBN0_DB
        # a row verdict is only reported as met when no point behind it was capped
        if r["upper_bound_meets_target"]:
            assert r["all_points_measured"], f"{row_id}: a capped point cannot meet the target"
        if r.get("packet_loss_meets_target"):
            assert r["all_points_measured"], f"{row_id}: a capped point cannot meet the loss ceiling"
        if r.get("row_passes") is not None:
            assert r["row_passes"] == (r["upper_bound_meets_target"]
                                       and r["packet_loss_meets_target"]), row_id
    for p in rep["points"]:
        assert p["bound_only"] == (p["stopped_by"] == "packet_cap")
        assert p["cp_lower"] <= p["cp_upper"]


def test_committed_corrected_accounting_record_passes_conjunctive_rule():
    """Decision 0011 must not retroactively fail recorded evidence: the report
    path re-run over the committed corrected-accounting record passes all four
    LE rows — worst graded loss 1.24e-03 against the 1e-2 ceiling."""
    path = RESULTS / "2026-11-15-8bdc8843f6f8" / "ber.json"
    if not path.exists():
        pytest.skip("committed corrected-accounting record not present")
    rep = json.loads(path.read_text())
    rows = ber_sweep.row_summary(rep["points"])
    assert set(rows) == {"le1m_cfo", "le1m_drift", "le1m_clock", "le1m_uniform"}
    for row_id, r in rows.items():
        assert r["packet_loss_meets_target"] is True, row_id
        assert r["row_passes"] is True, row_id
