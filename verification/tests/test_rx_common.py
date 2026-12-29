"""Characterization of the shared RX sample driver (issue #292), no simulator.

`verification/rx_common.py` is the one place the four RX pins are scheduled:
`RxHarness.drive` (the LE 1M and O-QPSK block benches) and `Env.drive` of
`verification/top/top_env.py` (the baseband_top benches) both raise their
rx_valid strobes through `rx_common.strobe_samples`. These tests pin what that
consolidation must preserve, with a stand-in for `cocotb.triggers.FallingEdge`
(`Edge`) and a `FakeDut` whose pins are plain values: no Icarus, no PDK, so
they run under `make parser-test`.

`run` is the clock. One round is one falling edge: every coroutine waiting on
it is resumed in registration order, and the pins are recorded once after the
round -- what a DUT sees between that edge and the next. `Env.monitor` is
resumed first at every edge, as in the harness, where it is started before any
`drive()` and so registers first; `Env.drive` timestamps each strobe one edge
ahead on the monitor's counter (`cycle + 1`), the cycle at which the monitor
still sees that strobe high.
"""

import random
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

VERIFICATION = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(VERIFICATION), str(VERIFICATION / "top")]
import rx_common  # noqa: E402
import top_env  # noqa: E402

SEEDS = range(8)
SAMPLES = 512


class Edge:
    """Stand-in for cocotb.triggers.FallingEdge: one falling clock edge."""

    def __init__(self, signal):
        pass

    def __await__(self):
        yield self


class FakeDut:
    """The pins the RX drivers write and `Env.monitor` reads, as plain values.
    The RX pins start at None so a write before the first edge is visible."""

    def __init__(self):
        self.clk = object()
        for n in ("rx_valid", "rx_i", "rx_q", "rx_sat"):
            setattr(self, n, SimpleNamespace(value=None))
        for n in ("tx_valid", "tx_active", "tx_dev", "resp_tx_req", "ack_tx_req", "cmd_tx_start",
                  "fe_rx_en", "fe_tx_en", "fe_chan_we", "fe_ready"):
            setattr(self, n, SimpleNamespace(value=0))
        self.u_rxa = SimpleNamespace(ev_end=SimpleNamespace(value=0))


def pins(dut):
    return (dut.rx_valid.value, dut.rx_i.value, dut.rx_q.value, dut.rx_sat.value)


def run(dut, *coros, env=None):
    """Run `coros` to completion on one clock; returns the pin trace, one
    (rx_valid, rx_i, rx_q, rx_sat) per entry: entry 0 is before the first edge,
    entry k + 1 is after edge k. With `env`, its `monitor` coroutine is started
    first and resumed first at every edge, and is dropped once every coroutine
    in `coros` has finished."""
    order = ([env.monitor()] if env is not None else []) + list(coros)
    for c in order:
        c.send(None)
    trace = [pins(dut)]
    waiting, foreground = order, set(coros)
    while foreground & set(waiting):
        nxt = []
        for c in waiting:
            try:
                trigger = c.send(None)
            except StopIteration:
                continue
            assert isinstance(trigger, Edge), trigger
            nxt.append(c)
        trace.append(pins(dut))
        waiting = nxt
    return trace


def stimulus(n):
    """n samples of int8 I/Q and flags cycling 0..3: bit 0 is rx_sat, bit 1 is
    the gain_reply strobe cm_a sets on the first sample, which rx_sat must not see."""
    rng = np.random.default_rng(202)
    return rng.integers(-128, 128, (n, 2), dtype=np.int8), (np.arange(n) % 4).astype(np.uint8)


def strobes(trace):
    """Indices of the trace entries after which rx_valid is high."""
    return [k for k, p in enumerate(trace) if p[0] == 1]


def strobe_pins(iq, flags):
    return [(1, int(iq[n][0]), int(iq[n][1]), int(flags[n]) % 2) for n in range(len(iq))]


@pytest.fixture
def no_simulator(monkeypatch):
    monkeypatch.setattr(rx_common, "FallingEdge", Edge)
    monkeypatch.setattr(top_env, "FallingEdge", Edge)


@pytest.fixture
def draws(monkeypatch):
    """Every call the driver's jitter RNG makes to choice(), delegated to the real one."""
    calls = []
    choice = random.Random.choice

    def counting(self, seq):
        calls.append(seq)
        return choice(self, seq)

    monkeypatch.setattr(random.Random, "choice", counting)
    return calls


@pytest.mark.parametrize("seed", SEEDS)
def test_block_and_top_drivers_agree(no_simulator, seed):
    """The same seed and flags: Env.drive raises the strobes RxHarness.drive does, pin for pin."""
    iq, flags = stimulus(SAMPLES)
    block_dut, top_dut = FakeDut(), FakeDut()
    top = top_env.Env(top_dut)
    block = run(block_dut, rx_common.RxHarness(block_dut, {}).drive(iq, flags, jitter_seed=seed))
    assert run(top_dut, top.drive(iq, flags, seed=seed), env=top) == block
    assert [block[k] for k in strobes(block)] == strobe_pins(iq, flags)


@pytest.mark.parametrize("seed", SEEDS)
def test_top_omitted_flags_drive_zero_sat(no_simulator, seed):
    """flags=None on the top driver is rx_sat = 0 on every strobe: the block driver with zero flags."""
    iq, _ = stimulus(SAMPLES)
    zeros = np.zeros(len(iq), dtype=np.uint8)
    block_dut, top_dut = FakeDut(), FakeDut()
    top = top_env.Env(top_dut)
    block = run(block_dut, rx_common.RxHarness(block_dut, {}).drive(iq, zeros, jitter_seed=seed))
    assert run(top_dut, top.drive(iq, seed=seed), env=top) == block
    assert strobe_pins(iq, zeros) == [(1, int(iq[n][0]), int(iq[n][1]), 0) for n in range(len(iq))]


def test_grid_initial_wait_and_deassert(no_simulator, draws):
    """One edge is waited before the first strobe; strobe n follows the 4-clk grid
    (+/-1 clk, one draw per sample); rx_valid drops on the edge after the last."""
    iq, flags = stimulus(256)
    dut = FakeDut()
    trace = run(dut, rx_common.RxHarness(dut, {}).drive(iq, flags, jitter_seed=3))
    high = strobes(trace)
    assert trace[0] == (None, None, None, None)
    assert high[0] == 1
    assert all(2 <= b - a <= 6 for a, b in zip(high, high[1:]))
    assert len(draws) == len(iq) == len(high)
    assert high[-1] == len(trace) - 2 and trace[-1][0] == 0
    assert all(trace[k][0] == 0 for k in range(1, len(trace)) if k not in high)


def test_gap_one_is_back_to_back_and_draws_nothing(no_simulator, draws):
    """gap=1 (the O-QPSK every-clk case) strobes on every clk from the first edge
    and never asks the jitter RNG for a draw."""
    iq, flags = stimulus(64)
    dut = FakeDut()
    trace = run(dut, rx_common.RxHarness(dut, {}).drive(iq, flags, jitter_seed=0, gap=1))
    assert draws == []
    assert strobes(trace) == list(range(1, len(iq) + 1))
    assert len(trace) == len(iq) + 2 and trace[-1][0] == 0
    assert [trace[k] for k in strobes(trace)] == strobe_pins(iq, flags)


def test_top_timestamps_each_strobe_on_the_monitor_grid(no_simulator):
    """sample_cycle[i] is the monitor cycle one edge after strobe i is raised
    (entry k + 1 of the trace): the cycle at which the monitor sees it high."""
    iq, flags = stimulus(256)
    dut = FakeDut()
    top = top_env.Env(dut)
    trace = run(dut, top.drive(iq, flags, seed=5), env=top)
    high = strobes(trace)
    assert len(high) == len(iq) == len(top.sample_cycle)
    assert top.sample_cycle == [k + 1 for k in high]


async def two_packets(env, iq, flags):
    await env.drive(iq, flags, seed=1)
    await env.drive(iq, flags, seed=2)


def test_top_timestamps_accumulate_across_drives(no_simulator):
    """drive() appends to sample_cycle and never clears it: two packets give 2n
    timestamps, each on the one monitor grid."""
    iq, flags = stimulus(64)
    dut = FakeDut()
    top = top_env.Env(dut)
    trace = run(dut, two_packets(top, iq, flags), env=top)
    high = strobes(trace)
    assert len(high) == 2 * len(iq) == len(top.sample_cycle)
    assert top.sample_cycle == [k + 1 for k in high]


@pytest.mark.parametrize("sample_clks", [2, 4])
@pytest.mark.parametrize("active_clocks", [1, "short_tail", "complete"])
def test_tx_active_covers_the_frame_and_final_sample(
        no_simulator, monkeypatch, sample_clks, active_clocks):
    """Correct words and cadence still require an uninterrupted active pin."""
    monkeypatch.setattr(top_env, "SAMPLE_CLKS", sample_clks)
    dut = FakeDut()
    env = top_env.Env(dut)
    words = [11, 22, 33, 44]
    frame_clocks = len(words) * sample_clks
    active_until = {"short_tail": frame_clocks - 1, "complete": frame_clocks}
    fall = active_until.get(active_clocks, active_clocks)

    async def drive_tx_pins():
        for cycle in range(frame_clocks + 1):
            dut.tx_active.value = int(cycle < fall)
            dut.tx_valid.value = int(cycle < frame_clocks and cycle % sample_clks == 0)
            if dut.tx_valid.value:
                dut.tx_dev.value = words[cycle // sample_clks]
            await Edge(dut.clk)

    run(dut, drive_tx_pins(), env=env)
    top_env.check_words("test frame", env.words, words)
    if active_clocks == "complete":
        env.check_cadence("test frame")
    else:
        with pytest.raises(AssertionError, match="tx_active ended early"):
            env.check_cadence("test frame")
