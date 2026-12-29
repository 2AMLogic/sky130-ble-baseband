"""cocotb integration bench for rtl/top/baseband_top.v.

Every stimulus and every expected value comes from the reference models, as in
the per-block benches (decision 0007); nothing is hand-written:
  - TX: the PDU / PSDU is written through APB (TX_DATA, TX_LENGTH, CMD) and the
    tx_dev words are compared with sim/model/le1m_tx.py / oqpsk_tx.py, in order.
  - RX: a sample stream is replayed on rx_i / rx_q / rx_valid (LE: CM-A channel
    model, whitened as on air; 15.4: the model's loopback) and the octets read
    back through RX_DATA, the descriptor and INT_RAW are compared with the packet
    that was sent.
A front-end model drives fe_ready: it drops fe_ready for 20 clk after any change of
fe_rx_en / fe_tx_en / fe_chan_we and raises it again only while a mode is requested.
The shared harness (registers, `Env`, `expect`, `check_words`, `configure`,
`frame_154`, `le1m_air_packet`) lives in top_env.py, imported here and by
test_latency.py.

Covered: LE 1M and 15.4 TX and RX through the top, the STATE register, interrupt
bits, descriptor length / flags, fe_* handshake, the LE own-address filter on
SCAN_REQ / CONNECT_IND (AdvA and RxAdd; accept, and reject with FIFO rollback).
Not covered here: BER / PER (no claim is made), AGC (placeholder), back-to-back
packets, the 16 MHz fallback.
TOP_NEGATIVE=1 perturbs one expected value per test (message carries `expected=`).
"""

import os
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sim" / "model")]
import le1m_tx  # noqa: E402
import oqpsk_tx  # noqa: E402
from top_env import (ACK_SENT, CMD, CMD_TX, CMD_TX_FLUSH, DESC_COUNT, DESC_INFO, GOLDEN_LE_PDU,  # noqa: E402
                     GOLDEN_OQ_PAYLOAD, INT_ENABLE, INT_RAW, RESP_SENT, RESPONSE_PDU,
                     RX_BAD, RX_LEVEL, RX_OK, RX_SYNC, STATE, TIMING_CTRL, TX_DONE,
                     TX_DATA, TX_ERR, TX_LENGTH, TX_LEVEL, CLK_MHZ, Env, check_words, configure, expect,
                     frame_154, le1m_air_packet)

NEGATIVE = os.environ.get("TOP_NEGATIVE") == "1"


async def tx_case(env, pdu, expected_words, limit=20000):
    await env.load_tx(pdu)
    expect("TX_LEVEL", await env.rd(TX_LEVEL), len(pdu))
    env.clear_tx()
    await env.wr(CMD, CMD_TX)
    await env.wait_int(TX_DONE, limit)
    check_words("tx_dev", env.words, expected_words, negative=NEGATIVE)
    env.check_cadence("tx_dev")
    expect("STATE after TX", await env.rd(STATE), 0)
    expect("TX_LEVEL after TX", await env.rd(TX_LEVEL), 0)
    assert not int(env.dut.tx_active.value), "tx_active still high"
    assert not (int(env.dut.fe_rx_en.value) or int(env.dut.fe_tx_en.value)), "front end not released"


@cocotb.test()
async def top_le1m_tx(dut):
    env = Env(dut)
    await env.start()
    await configure(env, 0, 37, whiten=37)
    await tx_case(env, GOLDEN_LE_PDU, le1m_tx.tx_dev_words(GOLDEN_LE_PDU, 37))
    # fe handshake: TX mode requested, then released
    assert env.fe_log and env.fe_log[0][2] == 1 and env.fe_log[-1][1:] == (0, 0), env.fe_log
    expect("INT_RAW has no TX_ERROR", await env.rd(INT_RAW) & TX_ERR, 0)


def watch_busy(env, rec):
    """Count clocks on which bb_tx_path.busy is low between an accepted O-QPSK
    launch (begin_tx on the 15.4 PHY) and the modulator's done strobe."""
    async def run():
        armed = False
        rec["gaps"] = 0
        rec["launches"] = 0
        oq_done, busy = env.probe("u_txp.oq_done"), env.probe("u_txp.busy")
        begin_tx, phy = env.probe("u_txp.begin_tx"), env.probe("u_txp.phy")
        while True:
            await FallingEdge(env.dut.clk)
            if armed:
                if int(oq_done.value):
                    armed = False
                elif not int(busy.value):
                    rec["gaps"] += 1
            if int(begin_tx.value) and int(phy.value):
                armed = True
                rec["launches"] += 1
    return cocotb.start_soon(run())


@cocotb.test()
async def top_oqpsk_tx(dut):
    env = Env(dut)
    await env.start()
    await configure(env, 1, 11)
    seen = {"pos": False, "drained": False}

    async def watch_level():
        # Host octets stream from the FIFO: it still holds data after the first
        # word, and drains to zero while the frame (FCS) is still being sent.
        while True:
            await FallingEdge(dut.clk)
            if int(dut.tx_active.value) and env.words:
                if int(env.probe("tx_level").value) > 0:
                    seen["pos"] = True
                else:
                    seen["drained"] = True

    task = cocotb.start_soon(watch_level())
    await tx_case(env, GOLDEN_OQ_PAYLOAD, oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(GOLDEN_OQ_PAYLOAD)))
    task.cancel()
    assert seen["pos"], "TX_LEVEL never positive after the first word (payload was pre-copied)"
    assert seen["drained"], "FIFO did not drain to zero while tx_active was still high"
    expect("INT_RAW has no TX_ERROR", await env.rd(INT_RAW) & TX_ERR, 0)

    # busy stays high from the launch through startup, for an empty and a
    # one-octet host frame (the empty frame pops nothing from the FIFO)
    rec = {}
    mon = watch_busy(env, rec)
    for name, pdu in (("empty", b""), ("one-octet", bytes([0x81]))):
        await env.wr(INT_RAW, TX_DONE | TX_ERR)
        await tx_case(env, pdu, oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(pdu)))
        expect(f"{name} host frame: TX_LEVEL after", await env.rd(TX_LEVEL), 0)
    mon.cancel()
    expect("busy launches seen", rec["launches"], 2)
    expect("busy low clocks inside launched frames", rec["gaps"], 0)

    # Complete an ACK-requesting TX with an over-the-air ACK so the next
    # host launch sees the previous request bit without an intervening reset.
    await env.wr(INT_RAW, TX_DONE | TX_ERR)
    await env.load_tx(bytes.fromhex("21 00 5a"))
    await env.wr(CMD, CMD_TX)
    expect("ACK-requesting TX outcome", await wait_outcome(env), TX_DONE)
    expect("ACK wait after requesting frame", int(env.probe("ackwait_busy").value), 1)
    await env.wait_state(1)
    ack = oqpsk_tx.with_fcs(bytes.fromhex("02 00 5a"))
    await env.drive(oqpsk_tx.modulate(oqpsk_tx.tx_dev_words(ack)))
    await env.wait_state(0)
    expect("ACK wait after receiving ACK", int(env.probe("ackwait_busy").value), 0)

    # A queued octet with FC bit 5 set exposes an unconditional FIFO peek:
    # an empty frame must neither request an ACK nor consume this octet.
    await env.wr(INT_RAW, TX_DONE | TX_ERR)
    await env.wr(TX_DATA, 0x20)
    await env.wr(TX_LENGTH, 0)
    await env.wr(CMD, CMD_TX)
    expect("zero-length TX outcome", await wait_outcome(env), TX_DONE)
    expect("ACK wait after zero-length frame", int(env.probe("ackwait_busy").value), 0)
    expect("TX_LEVEL after zero-length frame", await env.rd(TX_LEVEL), 1)


async def wait_outcome(env, limit=300):
    """Poll until TX_DONE or TX_ERROR is raised; return the INT_RAW bits."""
    for _ in range(limit):
        raw = await env.rd(INT_RAW)
        if raw & (TX_DONE | TX_ERR):
            return raw & (TX_DONE | TX_ERR)
        await ClockCycles(env.dut.clk, 40)
    raise AssertionError("no TX_DONE / TX_ERROR")


async def check_idle_after_tx(env, name):
    await env.wait_state(0, 200, 5)
    expect(f"{name}: TX_LEVEL", await env.rd(TX_LEVEL), 0)
    assert not int(env.dut.tx_active.value), f"{name}: tx_active still high"
    assert not (int(env.dut.fe_rx_en.value) or int(env.dut.fe_tx_en.value)), f"{name}: front end not released"


async def aligned_tx(env):
    """CMD.TX on a fixed phase of the modulator's sample clock, so the one-byte
    boundary trials below are repeatable."""
    while int(env.probe("u_txp.tk").value) != 0:
        await FallingEdge(env.dut.clk)
    await env.wr(CMD, CMD_TX)
    return env.cycle


@cocotb.test()
async def top_oqpsk_tx_underflow(dut):
    """A host FIFO flush that removes an octet the frame still needs aborts the
    frame (spec/host-interface.md section 2): emission stops, TX_ERROR is set,
    TX_DONE is not, the controller returns to idle, and a fresh frame is bit-exact.
    A flush landing on the edge that samples the last octet still completes."""
    env = Env(dut)
    await env.start()
    await configure(env, 1, 11)

    # 1. flush mid-payload, after the first octet was popped
    payload = bytes(range(1, 7))
    full = oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(payload))
    await env.load_tx(payload)
    env.words.clear()
    await env.wr(CMD, CMD_TX)
    for _ in range(20000):
        await FallingEdge(dut.clk)
        if int(env.probe("u_txp.pop_cnt").value) >= 1 and int(env.probe("tx_level").value) > 0:
            break
    else:
        raise AssertionError("first payload octet never popped")
    await env.wr(CMD, CMD_TX_FLUSH)
    expect("mid-payload flush: outcome", await wait_outcome(env), TX_ERR)
    n = len(env.words)
    assert 0 < n < len(full), f"emission length {n} of {len(full)}"
    await ClockCycles(dut.clk, 2000)
    assert len(env.words) == n, "words still emitted after the abort"
    await check_idle_after_tx(env, "after flush abort")
    expect("after flush abort: INT_RAW TX bits", await env.rd(INT_RAW) & (TX_DONE | TX_ERR), TX_ERR)
    await env.wr(INT_RAW, TX_DONE | TX_ERR)

    # 2. one-octet frame: flush on and just before the edge that samples the octet
    one = bytes([0x81])         # FC bit 5 clear: no ACK-wait window follows
    one_words = oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(one))
    await env.load_tx(one)
    c0 = await aligned_tx(env)
    for _ in range(20000):
        await FallingEdge(dut.clk)
        if int(env.probe("u_txp.psdu_idx").value) == 1 and int(env.probe("u_txp.oq_active").value):
            break
    else:
        raise AssertionError("octet never sampled")
    ts = env.cycle - c0
    expect("one-octet probe: outcome", await wait_outcome(env), TX_DONE)
    await check_idle_after_tx(env, "probe")
    await env.wr(INT_RAW, TX_DONE | TX_ERR)

    seen = set()
    for delay in range(ts - 8, ts + 2):
        rec = {}

        async def watch_flush():
            while True:
                await FallingEdge(dut.clk)
                if int(env.probe("u_host.cmd_tx_flush").value):
                    rec["before"] = int(env.probe("u_txp.psdu_idx").value)
                    await FallingEdge(env.dut.clk)
                    rec["after"] = int(env.probe("u_txp.psdu_idx").value)
                    return

        env.words.clear()
        await env.load_tx(one)
        c0 = await aligned_tx(env)
        task = cocotb.start_soon(watch_flush())
        while env.cycle < c0 + delay:
            await FallingEdge(dut.clk)
        await env.wr(CMD, CMD_TX_FLUSH)
        outcome = await wait_outcome(env)
        task.cancel()
        await check_idle_after_tx(env, f"delay {delay}")
        if outcome == TX_ERR:
            expect(f"delay {delay}: INT_RAW TX bits after abort", await env.rd(INT_RAW) & (TX_DONE | TX_ERR), TX_ERR)
        await env.wr(INT_RAW, TX_DONE | TX_ERR)
        if "before" not in rec:
            continue
        if rec["before"] == 0 and rec["after"] == 0:
            kind = "early"                 # flush before the final octet is sampled
            expect(f"delay {delay}: early flush outcome", outcome, TX_ERR)
        else:
            kind = "boundary" if rec["before"] == 0 else "late"
            expect(f"delay {delay}: {kind} flush outcome", outcome, TX_DONE)
            expect(f"delay {delay}: {kind} flush words", env.words, one_words)
        seen.add(kind)
    assert {"early", "boundary"} <= seen, f"boundary sweep did not cover both cases: {seen}"

    # 3. fresh frame after the aborts
    await tx_case(env, GOLDEN_OQ_PAYLOAD, oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(GOLDEN_OQ_PAYLOAD)))


async def rx_case(env, iq, expected, phy, name, *, negative=NEGATIVE):
    await env.wr(INT_ENABLE, RX_SYNC | RX_OK | RX_BAD)
    await env.start_rx(clear_int=RX_SYNC | RX_OK | RX_BAD, limit=200)
    expect(f"{name}: STATE while receiving", await env.rd(STATE), 1)   # 2nd read: same edge into drive()
    await env.drive(iq)
    await env.wait_int(RX_OK | RX_BAD, 400)
    raw = await env.rd(INT_RAW)
    expect(f"{name}: INT_RAW", raw & (RX_SYNC | RX_OK | RX_BAD), RX_SYNC | RX_OK)
    assert int(env.dut.irq.value), "irq not asserted"
    expect(f"{name}: descriptors", await env.rd(DESC_COUNT), 1)
    info = await env.rd(DESC_INFO)
    expect(f"{name}: descriptor length", info & 0x1FF, len(expected))
    expect(f"{name}: descriptor crc_ok", (info >> 16) & 1, 1)
    expect(f"{name}: descriptor truncated", (info >> 17) & 1, 0)
    expect(f"{name}: descriptor phy", (info >> 20) & 1, phy)
    expect(f"{name}: RX_LEVEL", await env.rd(RX_LEVEL), len(expected))
    got = await env.drain_rx(len(expected), name, pop_desc=True)
    exp = bytearray(expected)
    if negative:
        exp[0] ^= 0x01
    expect(f"{name}: RX_DATA octets", got.hex(), bytes(exp).hex())
    expect(f"{name}: STATE after RX", await env.rd(STATE), 0)


@cocotb.test()
async def top_le1m_rx(dut):
    env = Env(dut)
    await env.start()
    out, pdu = le1m_air_packet(7, 20)
    await configure(env, 0, 37, whiten=37)
    await rx_case(env, out.iq, pdu, 0, "le1m")


@cocotb.test()
async def top_oqpsk_rx(dut):
    env = Env(dut)
    await env.start()
    iq = oqpsk_tx.modulate(oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(GOLDEN_OQ_PAYLOAD)))
    await configure(env, 1, 11)
    await rx_case(env, iq, GOLDEN_OQ_PAYLOAD, 1, "oqpsk")


@cocotb.test()
async def top_rx_phy_switch(dut):
    """Switch PHY in idle between captures with the sample history populated."""
    env = Env(dut)
    await env.start()

    first, pdu = le1m_air_packet(7, 20)
    await configure(env, 0, 37, whiten=37)
    await rx_case(env, first.iq, pdu, 0, "first LE", negative=False)

    words = oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(GOLDEN_OQ_PAYLOAD))
    await configure(env, 1, 11)
    await rx_case(env, oqpsk_tx.modulate(words), GOLDEN_OQ_PAYLOAD, 1, "O-QPSK", negative=False)

    last, pdu = le1m_air_packet(11, 12)
    await configure(env, 0, 37, whiten=37)
    await rx_case(env, last.iq, pdu, 0, "return to LE")


@cocotb.test()
async def top_oqpsk_auto_ack(dut):
    """A frame addressed to this device with the ACK request set is acknowledged at
    192 us (6144 clk) after its last sample; the ACK words are the model's."""
    env = Env(dut)
    await env.start()
    pan, me = 0x1234, 0x0042
    mpdu = frame_154(0x5A, pan, me, 0x0001, b"hello")
    words = oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(mpdu))
    lead = 37
    iq = oqpsk_tx.modulate(words, lead=lead, tail=7000 // 4)
    await configure(env, 1, 11, pan=pan, short_addr=me)
    await env.wr(TIMING_CTRL, 1 | 4)                    # ACK_EN
    await env.wr(INT_ENABLE, 0x3FF)
    rec = {}
    mon = watch_busy(env, rec)
    await env.start_rx()
    await env.drive(iq)
    await env.wait_int(ACK_SENT, 200)
    await env.wait_int(TX_DONE, 400)
    mon.cancel()
    expect("ACK launches seen", rec["launches"], 1)
    expect("ACK busy low clocks inside the launched frame", rec["gaps"], 0)
    ack = oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(bytes([0x02, 0x00, 0x5A])))
    check_words("ACK tx_dev", env.words, ack, negative=NEGATIVE, flip_at=200)
    env.check_cadence("ACK tx_dev")
    end_air = env.sample_cycle[lead + len(words)]       # first sample after the last frame word
    print(f"MEASURED 15.4 end of frame (air) to rx_end {env.end_cycle - end_air} clk; "
          f"to first ACK word {env.first_tx - end_air} clk (deadline {192 * CLK_MHZ} clk at {CLK_MHZ} MHz)")
    late = env.first_tx - end_air - 192 * CLK_MHZ
    early = 0 if CLK_MHZ == 16 else -8          # decision 0006: start no earlier
    assert early <= late <= 8, f"ACK start vs the 192 us deadline: got={late} expected={early}..8 clk"
    info = await env.rd(DESC_INFO)
    expect("descriptor ack_sent flag", (info >> 19) & 1, 1)
    expect("descriptor addr_match flag", (info >> 18) & 1, 1)
    expect("STATE after ACK", await env.rd(STATE), 0)


@cocotb.test()
async def top_oqpsk_filter_reject_dropped(dut):
    """A CRC-good frame the address filter rejects raises RX_DONE_BAD but leaves no octets
    and no descriptor; the accepted frame after it is the only thing the host sees."""
    env = Env(dut)
    await env.start()
    pan, me = 0x1234, 0x0042
    await configure(env, 1, 11, pan=pan, short_addr=me)
    await env.wr(INT_ENABLE, RX_SYNC | RX_OK | RX_BAD)

    async def receive(mpdu, seed):
        words = oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(mpdu))
        iq = oqpsk_tx.modulate(words, lead=37, tail=200)
        await env.start_rx(clear_int=RX_SYNC | RX_OK | RX_BAD)
        await env.drive(iq, seed=seed)
        await env.wait_int(RX_OK | RX_BAD, 400)
        return await env.rd(INT_RAW)

    rejected = frame_154(0x11, pan, me + 1, 0x0001, b"not for me")
    raw = await receive(rejected, 1)
    expect("reject: INT_RAW", raw & (RX_OK | RX_BAD), RX_BAD)
    expect("reject: descriptors", await env.rd(DESC_COUNT), 0)
    expect("reject: RX_LEVEL", await env.rd(RX_LEVEL), 0)

    accepted = frame_154(0x22, pan, me, 0x0001, b"for me")
    raw = await receive(accepted, 2)
    expect("accept: INT_RAW", raw & (RX_OK | RX_BAD), RX_OK)
    expect("accept: descriptors", await env.rd(DESC_COUNT), 1)
    info = await env.rd(DESC_INFO)
    expect("accept: length", info & 0x1FF, len(accepted))
    expect("accept: addr_match", (info >> 18) & 1, 1)
    expect("accept: RX_LEVEL", await env.rd(RX_LEVEL), len(accepted))
    got = await env.drain_rx(len(accepted), check_empty=False)
    exp = bytearray(accepted)
    if NEGATIVE:
        exp[0] ^= 0x01
    expect("accept: RX_DATA octets", got.hex(), bytes(exp).hex())


@cocotb.test()
async def top_le1m_addr_filter(dut):
    """SCAN_REQ and CONNECT_IND are accepted only when AdvA -- PDU octets 8..13, after
    ScanA / InitA -- equals OWN_ADDR and RxAdd equals the own address type. Anything
    else is CRC-good but rejected: rolled back out of the RX FIFO, no descriptor.
    TxAdd is 0 on every packet, never the own type, so a filter fed TxAdd instead of
    RxAdd rejects the packets this bench expects accepted."""
    env = Env(dut)
    await env.start()
    me, peer, me_type = 0xC0FFEE123456, 0x1A2B3C4D5E6F, 1
    await configure(env, 0, 37, whiten=37, own_addr=me, own_addr_type=me_type)
    await env.wr(INT_ENABLE, RX_SYNC | RX_OK | RX_BAD)
    a_me, a_peer = me.to_bytes(6, "little"), peer.to_bytes(6, "little")

    def scan_req(scan_a, adv_a, rxadd=me_type):
        return 0x03 | (rxadd << 7), scan_a + adv_a

    def connect_ind(init_a, adv_a, rxadd=me_type):
        return 0x05 | (rxadd << 7), init_a + adv_a + bytes(range(0x10, 0x26))

    async def receive(pdu_spec, seed):
        header0, payload = pdu_spec
        out, pdu = le1m_air_packet(seed, len(payload), header0=header0, payload=payload)
        await env.start_rx(clear_int=RX_SYNC | RX_OK | RX_BAD)
        await env.drive(out.iq, out.flags, seed=seed)
        await env.wait_int(RX_OK | RX_BAD, 400)
        return await env.rd(INT_RAW), pdu

    async def accepted(name, pdu_spec, seed):
        raw, pdu = await receive(pdu_spec, seed)
        expect(f"{name}: INT_RAW", raw & (RX_SYNC | RX_OK | RX_BAD), RX_SYNC | RX_OK)
        expect(f"{name}: descriptors", await env.rd(DESC_COUNT), 1)
        info = await env.rd(DESC_INFO)
        expect(f"{name}: length", info & 0x1FF, len(pdu))
        expect(f"{name}: crc_ok", (info >> 16) & 1, 1)
        expect(f"{name}: addr_match", (info >> 18) & 1, 1)
        expect(f"{name}: RX_LEVEL", await env.rd(RX_LEVEL), len(pdu))
        got = await env.drain_rx(len(pdu), pop_desc=True)
        exp = bytearray(pdu)
        if NEGATIVE:
            exp[0] ^= 0x01
        expect(f"{name}: RX_DATA octets", got.hex(), bytes(exp).hex())

    async def rejected(name, pdu_spec, seed):
        raw, _pdu = await receive(pdu_spec, seed)
        expect(f"{name}: INT_RAW", raw & (RX_SYNC | RX_OK | RX_BAD), RX_SYNC | RX_BAD)
        expect(f"{name}: descriptors", await env.rd(DESC_COUNT), 0)
        expect(f"{name}: RX_LEVEL", await env.rd(RX_LEVEL), 0)

    await accepted("scan_req", scan_req(a_peer, a_me), 20)
    await rejected("scan_req swapped ScanA/AdvA", scan_req(a_me, a_peer), 21)
    await rejected("scan_req RxAdd", scan_req(a_peer, a_me, rxadd=me_type ^ 1), 22)
    await accepted("connect_ind", connect_ind(a_peer, a_me), 23)
    await rejected("connect_ind swapped InitA/AdvA", connect_ind(a_me, a_peer), 24)


@cocotb.test()
async def top_le1m_response(dut):
    """An accepted LE packet is answered from the TX FIFO at T_IFS (4800 clk at
    32 MHz) after its last bit; the response words are the model's."""
    env = Env(dut)
    await env.start()
    out, _pdu = le1m_air_packet(11, 12)
    await configure(env, 0, 37, whiten=37)
    await env.wr(TIMING_CTRL, 2 | 4)                    # RESP_EN, CRC_GATE
    await env.wr(INT_ENABLE, 0x3FF)
    await env.load_tx(RESPONSE_PDU)
    await env.start_rx()
    await env.drive(out.iq, out.flags)
    await env.wait_int(RESP_SENT, 200)
    await env.wait_int(TX_DONE, 200)
    check_words("response tx_dev", env.words, le1m_tx.tx_dev_words(RESPONSE_PDU, 37),
                negative=NEGATIVE)
    env.check_cadence("response tx_dev")
    # Air end is the group-delay-corrected end of the final bit (packet_stop -
    # 16 samples; the CM-A channel model's 33-tap Gaussian has a 16-sample
    # group delay, sim/channel/cm_a.py), the same reference test_latency.py
    # uses, not the pre-correction packet_start + 8*nbits index (~64 clk early).
    end_air = env.sample_cycle[out.packet_stop - 16]
    print(f"MEASURED LE 1M end of packet (air, +/-4 clk) to rx_end {env.end_cycle - end_air} clk; "
          f"to first response word {env.first_tx - end_air} clk (T_IFS {150 * CLK_MHZ} clk at {CLK_MHZ} MHz)")
    late = env.first_tx - end_air - 150 * CLK_MHZ
    tol = 16 if CLK_MHZ == 32 else 32            # decision 0013, check 4
    assert abs(late) <= tol, f"response start vs T_IFS: got={late} expected=0 (+/-{tol} clk)"
    info = await env.rd(DESC_INFO)
    expect("descriptor crc_ok", (info >> 16) & 1, 1)
    await env.abort()
