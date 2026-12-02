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

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sim" / "model")]
import le1m_tx  # noqa: E402
import oqpsk_tx  # noqa: E402
from top_env import (ACK_SENT, CMD, CMD_TX, DESC_COUNT, DESC_INFO, GOLDEN_LE_PDU,  # noqa: E402
                     GOLDEN_OQ_PAYLOAD, INT_ENABLE, INT_RAW, RESP_SENT, RESPONSE_PDU,
                     RX_BAD, RX_LEVEL, RX_OK, RX_SYNC, STATE, TIMING_CTRL, TX_DONE,
                     TX_ERR, TX_LEVEL, Env, check_words, configure, expect,
                     frame_154, le1m_air_packet)

NEGATIVE = os.environ.get("TOP_NEGATIVE") == "1"


async def tx_case(env, pdu, expected_words, limit=20000):
    await env.load_tx(pdu)
    expect("TX_LEVEL", await env.rd(TX_LEVEL), len(pdu))
    env.words.clear()
    await env.wr(CMD, CMD_TX)
    await env.wait_int(TX_DONE, limit)
    check_words("tx_dev", env.words, expected_words, negative=NEGATIVE)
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


@cocotb.test()
async def top_oqpsk_tx(dut):
    env = Env(dut)
    await env.start()
    await configure(env, 1, 11)
    await tx_case(env, GOLDEN_OQ_PAYLOAD, oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(GOLDEN_OQ_PAYLOAD)))


async def rx_case(env, iq, expected, phy, name):
    await env.wr(INT_ENABLE, RX_SYNC | RX_OK | RX_BAD)
    await env.start_rx(limit=200)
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
    got = await env.drain_rx(len(expected), check_empty=False)
    exp = bytearray(expected)
    if NEGATIVE:
        exp[0] ^= 0x01
    expect(f"{name}: RX_DATA octets", got.hex(), bytes(exp).hex())
    expect(f"{name}: RX_LEVEL after drain", await env.rd(RX_LEVEL), 0)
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
    await env.start_rx()
    await env.drive(iq)
    await env.wait_int(ACK_SENT, 200)
    await env.wait_int(TX_DONE, 400)
    ack = oqpsk_tx.tx_dev_words(oqpsk_tx.with_fcs(bytes([0x02, 0x00, 0x5A])))
    check_words("ACK tx_dev", env.words, ack, negative=NEGATIVE, flip_at=200)
    end_air = env.sample_cycle[lead + len(words)]       # first sample after the last frame word
    print(f"MEASURED 15.4 end of frame (air) to rx_end {env.end_cycle - end_air} clk; "
          f"to first ACK word {env.first_tx - end_air} clk (deadline 6144 clk at 32 MHz)")
    late = env.first_tx - end_air - 6144
    assert abs(late) <= 8, f"ACK start vs the 192 us deadline: got={late} expected=0 (+/-8 clk)"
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
    # Air end is the group-delay-corrected end of the final bit (packet_stop -
    # 16 samples; the CM-A channel model's 33-tap Gaussian has a 16-sample
    # group delay, sim/channel/cm_a.py), the same reference test_latency.py
    # uses, not the pre-correction packet_start + 8*nbits index (~64 clk early).
    end_air = env.sample_cycle[out.packet_stop - 16]
    print(f"MEASURED LE 1M end of packet (air, +/-4 clk) to rx_end {env.end_cycle - end_air} clk; "
          f"to first response word {env.first_tx - end_air} clk (T_IFS 4800 clk at 32 MHz)")
    late = env.first_tx - end_air - 4800
    assert abs(late) <= 16, f"response start vs T_IFS: got={late} expected=0 (+/-16 clk)"
    info = await env.rd(DESC_INFO)
    expect("descriptor crc_ok", (info >> 16) & 1, 1)
    await env.abort()
