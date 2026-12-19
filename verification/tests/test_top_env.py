"""Packet-builder regressions for the top-level benches."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "top"))
from top_env import le1m_air_packet  # noqa: E402


def test_explicit_payload_sets_pdu_length():
    _, pdu = le1m_air_packet(7, 0, header0=0x83, payload=b"ab")

    assert pdu == b"\x83\x02ab"
