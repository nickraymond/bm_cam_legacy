#!/usr/bin/env python3
"""rx_extract.py - offline: rebuild one video run from the Spotter console log.

Purpose
    After tx_video.py runs, pull that run's SV lines out of the console
    log(s), check CRCs, base64-decode and write the received H.264 stream.
    Reports how many messages and frames arrived.

Inputs   --log FILE [FILE ...]  (console logs, oldest first)
         --run ID --out FILE.h264 [--expect MESSAGES_SENT]
Outputs  FILE.h264 and one JSON summary line on stdout
Assumes  one sender, lines in order; console prefix is either the Spotter
         uptime tick ("2655247t") or epoch seconds ("1796069424.109").
Example  python3 rx_extract.py --log console_20261130.log --run 100 \
             --out run100.h264 --expect 1650
Limits   without --expect, messages lost at the very end of a run cannot be
         seen (only gaps between received sequence numbers are counted).
         Frame count = H.264 picture NAL units found, not frames decoded.
"""
import argparse
import base64
import json
import re
import zlib

PAT = re.compile(r"^(\S+) .*?(?:\d+t|\d+\.\d+) [0-9a-f]{16}, SV,(\d+),(\d+),([0-9a-f]{8}),(\S*)$")


def count_frames(data):
    n, i = 0, data.find(b"\x00\x00\x01")
    while i >= 0 and i + 3 < len(data):
        if data[i + 3] & 0x1F in (1, 5) and i + 4 < len(data) and data[i + 4] & 0x80:
            n += 1
        i = data.find(b"\x00\x00\x01", i + 3)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True, nargs="+")
    ap.add_argument("--run", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect", type=int, default=0)
    ap.add_argument("--since", default="",
                    help="ignore lines logged before this UTC stamp (2026-11-30T21:25:40Z); "
                         "needed when a run id was reused earlier in the same log")
    a = ap.parse_args()

    tag = ", SV,%d," % a.run
    stream = bytearray()
    ok = bad = dup = gaps = 0
    next_seq = 0
    first = last = None
    for path in a.log:
        with open(path, errors="replace") as f:
            for raw in f:
                if tag not in raw:
                    continue
                m = PAT.search(raw.rstrip("\n"))
                if not m or int(m.group(2)) != a.run:
                    bad += 1            # tagged line that no longer parses (mangled)
                    continue
                if a.since and m.group(1) < a.since:
                    continue
                seq, crc, body = int(m.group(3)), m.group(4), m.group(5)
                if "%08x" % (zlib.crc32(body.encode()) & 0xFFFFFFFF) != crc:
                    bad += 1
                    continue
                if seq < next_seq:
                    dup += 1
                    continue
                gaps += seq - next_seq
                next_seq = seq + 1
                stream += base64.b64decode(body)
                ok += 1
                first = first or m.group(1)
                last = m.group(1)
    with open(a.out, "wb") as f:
        f.write(stream)
    expect = a.expect or next_seq
    missing = expect - ok
    print(json.dumps({
        "run": a.run, "expected": expect, "received_ok": ok, "missing": missing,
        "drop_pct": round(100.0 * missing / expect, 3) if expect else None,
        "bad_or_mangled": bad, "duplicates": dup, "gaps_seen": gaps,
        "rx_bytes": len(stream), "rx_frames": count_frames(bytes(stream)),
        "first_line_utc": first, "last_line_utc": last,
    }))


if __name__ == "__main__":
    main()
