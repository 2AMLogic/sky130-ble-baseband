"""Build rtl/le1m_tx with Icarus, generate model traces, run the cocotb replay.

Usage: python verification/le1m_tx/run_le1m_tx.py <build_dir>
LE1M_TX_SAMPLE_CLKS=2 builds and replays the 2-clock grid of the 16 MHz clock
fallback (decision 0013). LE1M_TX_NEGATIVE=1 corrupts one expected record (see test_le1m_tx.py).
Exits non-zero if any cocotb test fails.

The expected traces are written by the reference model's command line
(sim/model/le1m_tx.py --out) before simulation starts; the model is not run
inside the simulator (decision 0007 section 2). The first case replays the
committed golden trace.
"""

import contextlib
import io
import json
import os
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sim" / "model"), str(ROOT / "verification")]
from cocotb_run import run_cocotb, verdict  # noqa: E402
from rtl_sources import block_sources  # noqa: E402
import le1m_tx  # noqa: E402

GOLDEN = ROOT / "sim" / "model" / "golden" / "tx_adv_ch37.trace"
GOLDEN_PDU = "4209010203040506020106"  # sim/model/README.md
ADV_AA = 0x8E89BED6
ADV_CRC = 0x555555

SOURCES = block_sources("le1m_tx")


def cases():
    rnd = random.Random(48)
    rand_pdu = lambda n: bytes(rnd.randrange(256) for _ in range(n)).hex()
    # (name, pdu hex, channel, access address, crc init); the first is the golden trace
    return [
        ("golden_ch37", GOLDEN_PDU, 37, ADV_AA, ADV_CRC),
        ("adv_ch38", "4210" + rand_pdu(16), 38, ADV_AA, ADV_CRC),
        ("adv_ch39", "4219" + rand_pdu(25), 39, ADV_AA, ADV_CRC),
        ("header_only", "4000", 37, ADV_AA, ADV_CRC),
        ("empty_pdu", "", 38, ADV_AA, ADV_CRC),
        ("max_len_257", rand_pdu(257), 39, ADV_AA, ADV_CRC),
        ("data_ch12_aa_lsb0", "0206" + rand_pdu(6), 12, 0x12345678, 0xABCDEF),
        ("data_ch0_aa_lsb1", "0205" + rand_pdu(5), 0, 0x12345679, 0x000001),
    ]


def write_cases(out_dir):
    """The pre-step of the replay, shared with verification/fv/bench_le1m_tx.py:
    materialise the expected traces under ``out_dir/model_traces`` (the committed
    golden file copied in, the rest written in-process by the model's own
    ``--out`` command line) and the ``cases.json`` the bench replays, then point
    the bench at both through LE1M_TX_CASES / LE1M_TX_OUT. Paths are POSIX and
    relative to ``out_dir`` whenever ``out_dir`` is relative, so no host path
    lands in cases.json or the log."""
    out_dir = Path(out_dir)
    gen = out_dir / "model_traces"
    gen.mkdir(parents=True, exist_ok=True)
    out = []
    for name, pdu, ch, aa, crc in cases():
        if name == "golden_ch37":
            trace = gen / GOLDEN.name
            shutil.copyfile(GOLDEN, trace)
        else:
            trace = gen / f"model_{name}.trace"
            with contextlib.redirect_stdout(io.StringIO()):
                le1m_tx.main(["--pdu", pdu, "--channel", str(ch), "--access-address", f"{aa:x}",
                              "--crc-init", f"{crc:x}", "--out", str(trace)])
        out.append({"name": name, "pdu": pdu, "channel": ch, "aa": aa, "crc_init": crc,
                    "trace": trace.as_posix()})
    cases_json = out_dir / "cases.json"
    cases_json.write_text(json.dumps(out))
    os.environ["LE1M_TX_CASES"] = cases_json.as_posix()
    os.environ["LE1M_TX_OUT"] = (out_dir / "rtl_traces").as_posix()


def main(build_dir: str) -> int:
    build = Path(build_dir).resolve()
    write_cases(build)
    slot = os.environ.get("LE1M_TX_SAMPLE_CLKS")
    total, failed = run_cocotb("le1m_tx", "test_le1m_tx", Path(__file__).resolve().parent,
                               build / "sim_build", SOURCES,
                               parameters={"SAMPLE_CLKS": int(slot)} if slot else {})
    return verdict(total, failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
