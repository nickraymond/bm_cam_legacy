#!/usr/bin/env python3
"""tx_bench.py - bus link speed sender for the stream evaluation (2026-11-30).

Purpose
    Send numbered, checksummed text lines from the camera Pi through the mote
    UART onto the Bristlemouth bus on topic spotter/printf. The Spotter prints
    each line on its USB console, where rx_score.py counts what arrived.
    spotter/printf never enters the Spotter transmit queue (no cellular use),
    per bm_serial.spotter_print's docstring.

Inputs   --run ID --size BYTES --count N [--gap SECONDS]
Outputs  one JSON summary line on stdout (sender-side timing and byte counts)
Assumes  runs on the bmcam Pi in /home/pi/BM_Devel_Pi (imports bm_serial),
         nothing else is writing to the mote UART, mote app = serial_bridge.
Example  python3 tx_bench.py --run 3 --size 1000 --count 150
Limits   text payload only (the print path is text); payload chars are base64
         alphabet so the numbers transfer directly to base64-coded video.

Line format (payload of one message):
    SE,<run>,<seq>,<crc32 hex of body>,<body>
"""
import argparse
import json
import sys
import termios
import time
import zlib

sys.path.insert(0, "/home/pi/BM_Devel_Pi")
import bm_serial  # noqa: E402

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def make_line(run, seq, size):
    """Build one payload line of exactly `size` characters."""
    head_len = len("SE,%d,%d,%08x," % (run, seq, 0))
    body_len = max(1, size - head_len)
    # Deterministic, non-repeating-looking body so corruption shows in the CRC.
    start = (seq * 7) % 64
    body = (ALPHABET[start:] + ALPHABET * (body_len // 64 + 1))[:body_len]
    crc = zlib.crc32(body.encode()) & 0xFFFFFFFF
    return "SE,%d,%d,%08x,%s" % (run, seq, crc, body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=int, required=True)
    ap.add_argument("--size", type=int, required=True, help="payload chars per message")
    ap.add_argument("--count", type=int, required=True)
    ap.add_argument("--gap", type=float, default=0.0, help="sleep between messages, seconds")
    a = ap.parse_args()

    bm = bm_serial.BristlemouthSerial()
    wire = 0
    payload = 0
    t0 = time.monotonic()
    for seq in range(a.count):
        line = make_line(a.run, seq, a.size)
        wire += bm.spotter_print(line)
        payload += len(line)
        if a.gap > 0:
            time.sleep(a.gap)
    # Wait until the kernel has really shifted every byte out of the UART,
    # otherwise the sender time is the time to fill a buffer, not the wire time.
    termios.tcdrain(bm.uart.fileno())
    dt = time.monotonic() - t0
    bm.deinit()
    print(json.dumps({
        "run": a.run, "size": a.size, "count": a.count, "gap_s": a.gap,
        "tx_seconds": round(dt, 3), "payload_bytes": payload, "wire_bytes": wire,
        "tx_payload_kbit_s": round(payload * 8 / dt / 1000, 2),
        "tx_wire_kbit_s": round(wire * 8 / dt / 1000, 2),
    }))


if __name__ == "__main__":
    main()
