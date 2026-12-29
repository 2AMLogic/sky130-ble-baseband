"""Shared harness for the verification/top benches (test_top.py, test_latency.py).

Extracted from test_top.py so the latency bench (issue #122) drives
`baseband_top` through the same pins with the same conventions. Every
stimulus and every expected value comes from the reference models, as in
the per-block benches (decision 0007); nothing is hand-written.

Env records, on one grid — `cycle` is incremented on FallingEdge(clk)
before every sample in `monitor`, so all reference points below are
directly comparable:
  - `sample_cycle[i]`  cycle the i-th sample's `rx_valid` strobe is high
  - `end_cycle`        first cycle of the adapter's `ev_end`
  - `first_tx`         first cycle of `tx_valid`
  - `cmd_cycle`        first cycle of each TX-command strobe:
                       `resp` (mac_le_resp.resp_tx_req), `ack`
                       (mac_ack_ctrl.ack_tx_req), `host` (the APB CMD=TX
                       pulse `cmd_tx_start`)
`words` accumulates `tx_dev` values at every `tx_valid`.

`monitor` also drives the front-end model: `fe_ready` drops for 20 clk
after any change of fe_rx_en / fe_tx_en / fe_chan_we and rises again only
while a mode is requested. `reset()` clears the per-packet records between
packets (they otherwise accumulate across `drive()` calls, which
top_oqpsk_filter_reject_dropped relies on).

The benches also share the control flow around the pins: `load_tx` and
`drain_rx` move octets through the FIFOs, `start_rx`, `abort` and
`wait_state` drive CMD and poll STATE, and `check_words` compares the
captured `tx_dev` words with the model's. Each helper spends exactly the APB
accesses and waits the bench it came from always spent, and each bench keeps
its own poll `step`, so every command and every sample lands on the clock
edge it did before: bb_tx_path's 2-bit `tk` divider free-runs and
baseband_top ends a capture 64 clk after the last sample, so the cycle a
command or a sample lands on is part of the measurement. Every wait raises
on timeout.

Gate level (issue #44): the same benches run on the routed, flattened
netlist through `sig()` / `Env.probe()`, which map an RTL hierarchical probe
name to the net the netlist carries and resolve it one instance below klt's
SDF wrapper; `TOP_GATE_LEVEL=1` selects that map and `TOP_CLK_NS` the real
clock period. At RTL nothing changes: the names resolve as before and the
clock is 10 ns.
"""

import os
import sys
from pathlib import Path

import numpy as np

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sim" / "channel"), str(ROOT / "sim" / "model"),
                str(ROOT / "verification")]
import cm_a  # noqa: E402
import top_config  # noqa: E402
import le1m_tx  # noqa: E402
import packet  # noqa: E402
from rx_common import strobe_samples  # noqa: E402

CTRL, CMD, STATE = 0x000, 0x004, 0x008
INT_RAW, INT_ENABLE = 0x040, 0x044
TIMING_CTRL = 0x080
ACCESS_ADDR, CRC_INIT, WHITEN_CH = 0x0C0, 0x0C4, 0x0C8
OWN_ADDR_LO, OWN_ADDR_HI = 0x0CC, 0x0D0
PAN_ID, SHORT_ADDR = 0x0D4, 0x0D8
TX_DATA, TX_LENGTH, TX_LEVEL, RX_DATA, RX_LEVEL = 0x100, 0x104, 0x108, 0x10C, 0x110
DESC_COUNT, DESC_INFO, DESC_POP = 0x114, 0x118, 0x12C
RX_SYNC, RX_OK, RX_BAD, RX_OVF, TX_DONE, TX_ERR = 1, 2, 4, 8, 16, 32
ACK_SENT, RESP_SENT = 0x40, 0x100
CMD_TX, CMD_RX, CMD_ABORT, CMD_TX_FLUSH = 1, 2, 4, 8
AA, CRC = 0x8E89BED6, 0x555555

GOLDEN_LE_PDU = bytes.fromhex("4209010203040506020106")     # sim/model/README.md golden PDU
GOLDEN_OQ_PAYLOAD = bytes(range(1, 19))                     # the golden 18-octet payload
RESPONSE_PDU = bytes.fromhex("4206") + bytes(range(0xA0, 0xA6))

# Post-layout (issue #44): TOP_GATE_LEVEL=1 runs the same benches on the
# routed gate-level netlist of flow/pnr with TOP_CLK_NS the real clock period
# (31.25 ns = the ratified 32 MHz; the RTL default is the 10 ns simulation
# clock). Synthesis flattened the hierarchy, so every internal signal a bench
# reads is the net of the flat netlist that carries the RTL name; the ports
# are unchanged. Under klt functional-verification's options.sdf the netlist
# is one instance below the elaboration root (klt's pass-through wrapper).
GATE_LEVEL = os.environ.get("TOP_GATE_LEVEL") == "1"
CLK_MHZ, SAMPLE_CLKS = top_config.CLK_MHZ, top_config.SAMPLE_CLKS
# 32 MHz RTL runs keep the 10 ns simulation clock; the 16 MHz fallback runs at
# its real 62.5 ns period.
CLK_NS = float(os.environ.get("TOP_CLK_NS", "10" if CLK_MHZ == 32 else str(1000 / CLK_MHZ)))
GATE_ROOT = "klt_sdf_dut"
GATE_NETS = {
    "u_rxa.ev_end": "ev_end",
    "resp_tx_req": "resp_tx_req",
    "ack_tx_req": "ack_sent_ev",            # assign ack_sent_ev = ack_tx_req
    "cmd_tx_start": "cmd_tx_start",
    "u_txp.oq_done": "u_txp/oq_done",
    "u_txp.busy": "tx_busy",
    "u_txp.begin_tx": "tx_begin",
    "u_txp.phy": "fe_phy",
    "u_txp.pop_cnt": "u_txp/pop_cnt",
    "u_txp.psdu_idx": "u_txp/psdu_idx",
    "u_txp.oq_active": "u_txp/oq_active",
    "u_txp.tk": "u_txp/tk",
    "u_host.cmd_tx_flush": "u_host/cmd_tx_flush",
    "ackwait_busy": "ackwait_busy",
    "tx_level": "tx_level",
}


def sig(dut, name):
    """A handle to an internal signal, named by its RTL hierarchical path."""
    if GATE_LEVEL:
        return dut[GATE_NETS[name]]
    obj = dut
    for part in name.split("."):
        obj = getattr(obj, part)
    return obj


class Env:
    def __init__(self, dut):
        self.dut = dut
        self.netlist = self._netlist(dut)
        self.probes = {}
        self.words = []                 # tx_dev values with tx_valid
        self.fe_log = []                # (cycle, rx_en, tx_en) changes
        self.cycle = 0
        self.ready_at = 0
        self.sample_cycle = []          # env.cycle at each rx_valid strobe
        self.first_tx = None            # cycle of the first tx_valid
        self.end_cycle = None           # cycle of the adapter's rx_end
        self.cmd_cycle = {"resp": None, "ack": None, "host": None}
        self.last_valid = None          # cycle of the previous tx_valid since clear_tx
        self.valid_gaps = set()         # clk between consecutive tx_valid strobes
        self.first_inactive = None      # first low tx_active at or after the first word
        self.tx_frames = 0              # tx_active rises since clear_tx
        self.was_active = False

    def probe(self, name):
        h = self.probes.get(name)
        if h is None:
            h = self.probes[name] = sig(self.netlist, name)
        return h

    @staticmethod
    def _netlist(dut):
        """The instance holding the probes: the netlist itself, or klt's
        pass-through wrapper's child on an options.sdf run."""
        if not GATE_LEVEL:
            return dut
        try:
            return dut[GATE_ROOT]
        except KeyError:
            return dut

    def reset(self):
        """Clear the per-packet records (they accumulate across packets)."""
        self.clear_tx()
        self.sample_cycle.clear()
        self.end_cycle = None
        self.cmd_cycle = {"resp": None, "ack": None, "host": None}

    def clear_tx(self):
        """Forget the transmit records, before launching the next frame."""
        self.words.clear()
        self.first_tx = None
        self.last_valid = None
        self.first_inactive = None
        self.valid_gaps.clear()
        self.tx_frames = 0

    def check_cadence(self, label):
        """The one transmission since clear_tx kept tx_active up throughout and
        its tx_valid strobes are one sample slot apart: 8 Msps at either clock."""
        expect(f"{label} tx_active frames", self.tx_frames, 1)
        expect(f"{label} tx_valid spacing (clk)", sorted(self.valid_gaps), [SAMPLE_CLKS])
        # The last word owns a full sample slot too. Use the end of the
        # observed interval if the pin is still high when the check runs.
        active_until = self.first_inactive
        if active_until is None:
            active_until = self.cycle + 1
        required_until = self.last_valid + SAMPLE_CLKS
        assert active_until >= required_until, (
            f"{label} tx_active ended early: got={active_until} expected=>={required_until}")

    def check_configuration(self):
        """A fallback run must have elaborated the fallback parameters."""
        want = top_config.expected_parameters()
        if not want or GATE_LEVEL:
            return
        for name, value in want.items():
            expect(f"configuration {name}", int(getattr(self.dut, name).value), value)

    async def start(self):
        d = self.dut
        self.check_configuration()
        if CLK_MHZ != 32 and not GATE_LEVEL:
            expect("clock period (ns)", CLK_NS, 1000 / CLK_MHZ)
        cocotb.start_soon(Clock(d.clk, CLK_NS, unit="ns").start())
        for n in ("rx_i", "rx_q", "rx_valid", "rx_sat", "PSEL", "PENABLE", "PWRITE", "PADDR",
                  "PWDATA", "PSTRB", "fe_ready"):
            getattr(d, n).value = 0
        d.agc_settled.value = 1
        d.PSTRB.value = 0xF
        d.rst_n.value = 0
        await ClockCycles(d.clk, 4)
        d.rst_n.value = 1
        await ClockCycles(d.clk, 4)
        cocotb.start_soon(self.monitor())

    async def monitor(self):
        d = self.dut
        ev_end = self.probe("u_rxa.ev_end")
        resp_tx_req = self.probe("resp_tx_req")
        ack_tx_req = self.probe("ack_tx_req")
        cmd_tx_start = self.probe("cmd_tx_start")
        prev = (0, 0, 0)
        while True:
            await FallingEdge(d.clk)
            self.cycle += 1
            if int(d.tx_valid.value):
                if self.first_tx is None:
                    self.first_tx = self.cycle
                v = int(d.tx_dev.value)
                self.words.append(v - 256 if v > 127 else v)
                if self.last_valid is not None:
                    self.valid_gaps.add(self.cycle - self.last_valid)
                self.last_valid = self.cycle
            active = bool(int(d.tx_active.value))
            if not active and self.first_tx is not None and self.first_inactive is None:
                self.first_inactive = self.cycle
            if active and not self.was_active:
                self.tx_frames += 1
            self.was_active = active
            if int(ev_end.value) and self.end_cycle is None:
                self.end_cycle = self.cycle
            if int(resp_tx_req.value) and self.cmd_cycle["resp"] is None:
                self.cmd_cycle["resp"] = self.cycle
            if int(ack_tx_req.value) and self.cmd_cycle["ack"] is None:
                self.cmd_cycle["ack"] = self.cycle
            if int(cmd_tx_start.value) and self.cmd_cycle["host"] is None:
                self.cmd_cycle["host"] = self.cycle
            cur = (int(d.fe_rx_en.value), int(d.fe_tx_en.value), int(d.fe_chan_we.value))
            if cur != prev:
                self.ready_at = self.cycle + 20
                if cur[:2] != prev[:2]:
                    self.fe_log.append((self.cycle, cur[0], cur[1]))
                assert not (cur[0] and cur[1]), "fe_rx_en and fe_tx_en both set"
            prev = cur
            on = cur[0] or cur[1]
            d.fe_ready.value = int(on and self.cycle >= self.ready_at)

    async def wr(self, addr, data, strb=0xF):
        d = self.dut
        await FallingEdge(d.clk)
        d.PADDR.value, d.PWDATA.value, d.PSTRB.value, d.PWRITE.value, d.PSEL.value = addr, data, strb, 1, 1
        d.PENABLE.value = 0
        await FallingEdge(d.clk)
        d.PENABLE.value = 1
        await FallingEdge(d.clk)
        d.PSEL.value = d.PENABLE.value = d.PWRITE.value = 0

    async def rd(self, addr):
        d = self.dut
        await FallingEdge(d.clk)
        d.PADDR.value, d.PWRITE.value, d.PSEL.value, d.PENABLE.value = addr, 0, 1, 0
        await FallingEdge(d.clk)
        d.PENABLE.value = 1
        await RisingEdge(d.clk)
        val = int(d.PRDATA.value)
        await FallingEdge(d.clk)
        d.PSEL.value = d.PENABLE.value = 0
        return val

    async def wait_int(self, mask, limit):
        for _ in range(limit):
            if await self.rd(INT_RAW) & mask:
                return
            await ClockCycles(self.dut.clk, 40)
        raise AssertionError(f"timeout waiting for INT_RAW & {mask:#x}")

    async def wait_state(self, want, limit=200, step=5):
        """Poll STATE every `step` clk until it reads `want`; fail after `limit` polls."""
        for _ in range(limit):
            if await self.rd(STATE) == want:
                return
            await ClockCycles(self.dut.clk, step)
        raise AssertionError(f"timeout waiting for STATE == {want}")

    async def start_rx(self, *, clear_int=0, limit=100, step=5):
        """Arm RX (CMD_RX only lands from idle) and wait for STATE == 1."""
        if clear_int:
            await self.wr(INT_RAW, clear_int)               # clear the latched events
        await self.wr(CMD, CMD_RX)
        await self.wait_state(1, limit, step)
        assert int(self.dut.fe_rx_en.value) and not int(self.dut.fe_tx_en.value)

    async def abort(self, limit=100, step=40):
        """CMD_ABORT (cancels the MAC windows too), 20 clk, then wait for idle."""
        await self.wr(CMD, CMD_ABORT)
        await ClockCycles(self.dut.clk, 20)
        await self.wait_state(0, limit, step)

    async def load_tx(self, pdu):
        """Write `pdu` to the TX FIFO: TX_LENGTH, then one TX_DATA write per octet."""
        await self.wr(TX_LENGTH, len(pdu))
        for b in pdu:
            await self.wr(TX_DATA, b)

    async def drain_rx(self, n_octets, name=None, *, check_empty=True, pop_desc=False):
        """Read `n_octets` from RX_DATA, then optionally check the FIFO is empty and
        pop the descriptor. Returns the octets; the caller compares them."""
        got = bytes([await self.rd(RX_DATA) for _ in range(n_octets)])
        p = f"{name}: " if name else ""
        if check_empty:
            expect(f"{p}RX_LEVEL after drain", await self.rd(RX_LEVEL), 0)
        if pop_desc:
            await self.wr(DESC_POP, 1)
            expect(f"{p}descriptors after pop", await self.rd(DESC_COUNT), 0)
        return got

    async def drive(self, iq, flags=None, seed=1):
        """One rx_valid per sample on a 4-clk grid (2-clk at 16 MHz), +/-1 clk jitter (frontend-interface 2.1),
        through the block benches' `rx_common.strobe_samples`; each strobe is timestamped
        into `sample_cycle` where it is raised. `flags` omitted: rx_sat is 0 throughout."""
        sat = [0] * len(iq) if flags is None else flags
        await strobe_samples(self.dut, iq, sat, seed, gap=SAMPLE_CLKS,
                             on_strobe=lambda: self.sample_cycle.append(self.cycle + 1))


def expect(name, got, exp):
    assert got == exp, f"{name}: got={got!r} expected={exp!r}"


def check_words(label, got, expected_words, *, negative=False, flip_at=100):
    """The captured tx_dev words equal the model's, in order; `negative` perturbs
    word `flip_at` of the expectation (the negative control)."""
    expect(f"{label} word count", len(got), len(expected_words))
    for i, (g, e) in enumerate(zip(got, expected_words)):
        assert g == e, f"{label} word {i}: got={g} expected={e}"
    if negative:
        expect(f"injected expectation: {label} word {flip_at}",
               got[flip_at], expected_words[flip_at] + 1)


async def configure(env, phy, chan, whiten=0, pan=None, short_addr=None, own_addr=None, own_addr_type=0):
    await env.wr(ACCESS_ADDR, AA)
    await env.wr(CRC_INIT, CRC)
    await env.wr(WHITEN_CH, whiten)
    await env.wr(CTRL, 1 | (phy << 1) | (chan << 8))
    if pan is not None:
        await env.wr(PAN_ID, pan)
    if short_addr is not None:
        await env.wr(SHORT_ADDR, short_addr)
    if own_addr is not None:
        await env.wr(OWN_ADDR_LO, own_addr & 0xFFFFFFFF)
        await env.wr(OWN_ADDR_HI, ((own_addr >> 32) & 0xFFFF) | ((own_addr_type & 1) << 16))


def frame_154(seq, dst_pan, dst, src, payload):
    """Data frame, ACK requested, PAN compression, short addresses (MPDU without FCS)."""
    return (bytes([0x61, 0x88, seq]) + dst_pan.to_bytes(2, "little") + dst.to_bytes(2, "little")
            + src.to_bytes(2, "little") + payload)


def le1m_air_packet(seed, payload_len, header0=0x42, ch=37, payload=None):
    """A whitened LE 1M packet through the CM-A channel model: returns the model
    output and the PDU it carries (the 2 header octets plus the payload). The
    payload is `payload_len` random octets, or `payload` when it is given."""
    rng = np.random.Generator(np.random.PCG64(seed))
    if payload is None:
        payload = bytes(rng.integers(0, 256, payload_len, dtype=np.uint8).tolist())
    bits, _ = packet.build_frame_bits(payload, header0=header0)
    bits = bits[:40] + le1m_tx.whiten(bits[40:], ch)     # whitened on air from the PDU on
    return cm_a.generate_packet(bits, cm_a.CmAParams(), rng), bytes([header0, len(payload)]) + payload
