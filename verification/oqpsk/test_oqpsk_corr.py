"""Directed checks of rtl/oqpsk/oqpsk_rx_corr.v at its own ports (issue #296).

The packet replay (test_oqpsk_rx.py) sees the correlator only through accept
decisions and argmax results, so a stale magnitude or score that keeps them
passes it. This bench strobes in_g / in_mag straight into the correlator and
checks both register stages every clk against the model: stage 1 (the eight
base scores, the 31-tap magnitude, the 320-sample window) and stage 2 (the
symbol-0 score, the argmax with the lowest index on ties, the accept rule,
and the timing step of the previous result's winner).

reset_restarts_sums   128 accepted +1 samples, a reset pulse held over a
                      strobe, then zeros with an idle clock (carrying a
                      nonzero sample) before accepted index 124: the first
                      five valid magnitudes, at 120..124, are all 0. A
                      stride-4 recurrence whose four phase sums kept their
                      value through the reset shows 31 at all five.
reset_evicts_extreme  the same with sample 0 of the new capture at -131072:
                      magnitudes [131072, 0, 0, 0, 0] at 120..124: the
                      unsigned magnitude of full-scale negative and the
                      first real eviction, across the idle clock.
outputs_match_model   captures of full-range, full-scale-only, small and +1
                      samples, strobed back to back and with idle clocks
                      carrying junk: every result equals the model, and a
                      result leaves each stage exactly once per index.
"""

import sys
from collections import deque
from pathlib import Path

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "sim" / "model"), str(ROOT / "sim" / "channel"), str(ROOT / "verification")]
import oqpsk_rx as model  # noqa: E402

WINDOW = model.WINDOW_END           # 120: first correlator index
RSSI_WIN = 320
FULL = 1 << 17                      # full scale of the signed 18-bit sample
MASK = 2 * FULL - 1


def reference(gs, mags):
    """Per correlator index i (sample n = i + WINDOW) of one capture: the
    model's 16 scores and magnitude (correlate), the argmax and accept rule
    as demodulate applies them, the window sum, and the timing step
    demodulate takes for the winner of index i-1 once index i is in (its
    rule at t = i-1 needs t-1 and t+1; defined from i = 2)."""
    corr, mag = model.correlate(np.asarray(gs, dtype=np.int64))
    ncorr = corr.shape[1]
    best = np.argmax(corr, axis=0)
    ok = model._accept(corr[best, np.arange(ncorr)], mag)
    cs = np.concatenate(([0], np.cumsum(np.asarray(mags, dtype=np.int64))))
    end = np.arange(ncorr) + WINDOW + 1
    rsum = cs[end] - cs[np.maximum(end - RSSI_WIN, 0)]
    step = np.zeros(ncorr, dtype=np.int64)
    for i in range(2, ncorr):
        m = best[i - 1]
        if corr[m, i - 2] > corr[m, i - 1] and corr[m, i - 2] >= corr[m, i]:
            step[i] = -1
        elif corr[m, i] > corr[m, i - 1]:
            step[i] = 1
    return corr, mag, best, ok, rsum, step


def base_scores(vec):
    """The eight signed 23-bit scores of a stage-1 vector."""
    out = []
    for b in range(8):
        s = (vec >> (23 * b)) & 0x7FFFFF
        out.append(s - (1 << 23) if s & 0x400000 else s)
    return out


async def reset(dut):
    """rst_n low for two clk while a strobe carries a nonzero sample: the
    reset wins and the strobe is not consumed."""
    await FallingEdge(dut.clk)
    dut.in_valid.value = 1
    dut.in_g.value = FULL
    dut.in_mag.value = 511
    dut.rst_n.value = 0
    for _ in range(2):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.s1_valid.value) == 0 and int(dut.o_valid.value) == 0, "a result left during reset"
    await FallingEdge(dut.clk)
    dut.in_valid.value = 0
    dut.rst_n.value = 1


async def capture(dut, samples, *, bubbles=None, junk=None):
    """Strobe `samples` ((g, mag) pairs) one per clk, `bubbles[n]` idle clk
    (carrying `junk()`, a nonzero sample that must not be consumed) before
    sample n, and check both stages after every clk. Returns (n, magnitude)
    per valid stage-1 result."""
    ref = reference([g for g, _ in samples], [m for _, m in samples])
    corr, mag, best, ok, rsum, step = ref
    mags, queued, seen2 = [], deque(), set()
    prev_s1 = False

    async def clk_cycle(accepted):
        nonlocal prev_s1
        await RisingEdge(dut.clk)
        await ReadOnly()
        s1v = int(dut.s1_valid.value)
        if accepted is None or accepted < WINDOW:
            assert s1v == 0, f"s1_valid without a due sample (accepted {accepted})"
        else:
            i = accepted - WINDOW
            assert s1v == 1 and int(dut.s1_n.value) == accepted, f"no stage-1 result for sample {accepted}"
            got_mag = int(dut.s1_mag.value)
            assert got_mag == int(mag[i]), f"sample {accepted}: s1_mag {got_mag} != direct sum {int(mag[i])}"
            got = base_scores(int(dut.s1_vec.value))
            assert got == [int(corr[b, i]) for b in range(8)], f"sample {accepted}: scores {got} != model"
            mags.append((accepted, got_mag))
            queued.append(accepted)
        ov = int(dut.o_valid.value)
        if prev_s1:
            assert ov == 1 and queued, "a stage-1 result did not reach stage 2"
            n_o = int(dut.o_n.value)
            assert n_o == queued.popleft(), f"stage-2 result {n_o} out of order"
            i = n_o - WINDOW
            c0 = int(dut.o_corr0.value)
            c0 -= (1 << 23) if c0 & 0x400000 else 0
            assert c0 == int(corr[0, i]), f"sample {n_o}: o_corr0 {c0} != model symbol 0 {int(corr[0, i])}"
            assert int(dut.o_best.value) == int(best[i]), f"sample {n_o}: o_best != model argmax"
            assert int(dut.o_ok.value) == int(ok[i]), f"sample {n_o}: o_ok != model accept"
            assert int(dut.o_rsum.value) == int(rsum[i]), f"sample {n_o}: o_rsum != window sum"
            if i >= 2:
                got_step = int(dut.o_prev_step.value)
                assert got_step == (int(step[i]) & 3), f"sample {n_o}: o_prev_step {got_step} != model {int(step[i])}"
            seen2.add(n_o)
        else:
            assert ov == 0, "o_valid without a stage-1 result the clk before"
        prev_s1 = bool(s1v)
        await FallingEdge(dut.clk)

    await FallingEdge(dut.clk)
    for n, (g, m) in enumerate(samples):
        for _ in range((bubbles or {}).get(n, 0)):
            dut.in_valid.value = 0
            dut.in_g.value = junk() & MASK
            dut.in_mag.value = n & 511
            await clk_cycle(None)
        dut.in_valid.value = 1
        dut.in_g.value = g & MASK
        dut.in_mag.value = m
        await clk_cycle(n)
    dut.in_valid.value = 0
    dut.in_g.value = FULL
    for _ in range(3):
        await clk_cycle(None)
    assert not queued and seen2 == set(range(WINDOW, len(samples))), "not every result left stage 2"
    return mags


async def start_clock(dut):
    dut.in_valid.value = 0
    dut.in_g.value = 0
    dut.in_mag.value = 0
    dut.rst_n.value = 1
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())


@cocotb.test()
async def reset_restarts_sums(dut):
    """A reset clears the four phase sums: all-zero capture after 128 +1 samples."""
    await start_clock(dut)
    await reset(dut)
    first = await capture(dut, [(1, 7)] * 128)
    assert [m for _, m in first] == [31] * 8, f"+1 capture magnitudes {first}"
    await reset(dut)
    mags = await capture(dut, [(0, 0)] * 130, bubbles={124: 1}, junk=lambda: -FULL)
    assert mags[:5] == [(n, 0) for n in range(120, 125)], \
        f"magnitudes at 120..124 after reset {mags[:5]}: a phase sum survived the reset"
    dut._log.info("first valid index after reset: %d; magnitudes at 120..124: %s", mags[0][0], [m for _, m in mags[:5]])


@cocotb.test()
async def reset_evicts_extreme(dut):
    """Sample 0 of the new capture at -131072 leaves the sum again at index 124."""
    await start_clock(dut)
    await reset(dut)
    await capture(dut, [(1, 7)] * 128)
    await reset(dut)
    second = [(-FULL, 3)] + [(0, 0)] * 129
    mags = await capture(dut, second, bubbles={124: 1}, junk=lambda: FULL - 1)
    assert [m for _, m in mags[:5]] == [FULL, 0, 0, 0, 0], \
        f"magnitudes at 120..124 {mags[:5]}: want [131072, 0, 0, 0, 0]"
    dut._log.info("magnitudes at 120..124: %s", [m for _, m in mags[:5]])


@cocotb.test()
async def outputs_match_model(dut):
    """Random and extremal captures, back to back and with bubbles: both stages equal the model."""
    rng = np.random.default_rng(296)
    await start_clock(dut)
    results = steps = ties = 0
    plan = [("full", 200, True), ("extreme", 260, False), ("small", 300, False),
            ("ones", 200, True), ("extreme", 500, True), ("full", 400, False)]
    for kind, count, bubbles in plan:
        if kind == "full":
            gs = rng.integers(-FULL, FULL, count)
        elif kind == "extreme":
            gs = rng.choice([-FULL, FULL - 1], count)
        elif kind == "small":
            gs = rng.integers(-300, 301, count)
        else:
            gs = np.ones(count, dtype=np.int64)
        mags = rng.integers(0, 512, count)
        samples = list(zip(gs.tolist(), mags.tolist()))
        idle = ({n: int(rng.integers(1, 4)) for n in range(count) if rng.random() < 0.3} if bubbles else None)
        await reset(dut)
        mags_out = await capture(dut, samples, bubbles=idle, junk=lambda: int(rng.choice([-FULL, FULL - 1, 777, -5])))
        results += len(mags_out)
        ref = reference(gs, mags)
        steps += int(np.count_nonzero(ref[5]))
        ties += int(np.sum([np.sum(ref[0][:, i] == ref[0][ref[2][i], i]) > 1 for i in range(ref[0].shape[1])]))
    dut._log.info("%d results checked, %d nonzero timing steps, %d tied argmax", results, steps, ties)
    assert results > 1000 and steps > 50 and ties > 50, "the plan did not exercise steps and ties"
