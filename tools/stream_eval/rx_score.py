#!/usr/bin/env python3
"""rx_score.py - score one tx_bench.py run from the Spotter console log.

Purpose
    Count which numbered lines of a run arrived on the Spotter USB console,
    check each body CRC, and report delivered rate and drop rate.

Inputs   --log FILE (spotter_serial_monitor console log) --from-line N
         --run ID --expect COUNT
Outputs  one JSON summary line on stdout
Assumes  log lines look like
           2026-11-30T20:03:00Z 2655247t <node id>, SE,<run>,<seq>,<crc>,<body>
         where "<n>t" is the Spotter's own tick in milliseconds; arrival timing
         uses that tick (the monitor's own timestamp is only 1 s resolution).
Example  python3 rx_score.py --log console_20261130.log --from-line 700 --run 3 --expect 150
Limits   a line the Spotter interleaved with another console line fails the
         CRC and is counted as bad, not as delivered.
"""
import argparse
import json
import re
import zlib

# The Spotter prefixes a line with its uptime tick ("2655247t") until it has
# GPS time, then switches to epoch seconds ("1796069424.109"). Seen live on
# 2026-11-30 mid-run; both must match or the run looks like a total loss.
PAT = re.compile(r"(?:(\d+)t|(\d+\.\d+)) [0-9a-f]{16}, (SE,(\d+),(\d+),([0-9a-f]{8}),(\S*))$")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--from-line", type=int, default=0)
    ap.add_argument("--run", type=int, required=True)
    ap.add_argument("--expect", type=int, required=True)
    a = ap.parse_args()

    good = {}
    bad_crc = 0
    dup = 0
    payload = 0
    ticks = []
    with open(a.log, errors="replace") as f:
        for i, raw in enumerate(f):
            if i < a.from_line:
                continue
            m = PAT.search(raw.rstrip("\n"))
            if not m or int(m.group(4)) != a.run:
                continue
            base = "tick" if m.group(1) else "epoch"
            tick = int(m.group(1)) if m.group(1) else int(round(float(m.group(2)) * 1000))
            seq, crc, body = int(m.group(5)), m.group(6), m.group(7)
            if "%08x" % (zlib.crc32(body.encode()) & 0xFFFFFFFF) != crc:
                bad_crc += 1
                continue
            if seq in good:
                dup += 1
                continue
            good[seq] = tick
            ticks.append((base, tick))
            payload += len(m.group(3))

    got = len(good)
    missing = a.expect - got
    # Inter-arrival gaps only between lines on the same time base; the one gap
    # across the tick->epoch switch is unknown and is filled with the median.
    gaps = sorted(b[1] - c[1] for b, c in zip(ticks[1:], ticks[:-1]) if b[0] == c[0]) or [0]
    switches = sum(1 for b, c in zip(ticks[1:], ticks[:-1]) if b[0] != c[0])
    span = (sum(gaps) + switches * gaps[len(gaps) // 2]) / 1000.0
    # Rate over the arrival span: the first line's own duration is not in the
    # span, so scale payload by (got-1)/got to avoid overstating.
    eff = payload * (got - 1) / got if got > 1 else 0
    print(json.dumps({
        "run": a.run, "expected": a.expect, "received_ok": got, "missing": missing,
        "drop_pct": round(100.0 * missing / a.expect, 2) if a.expect else None,
        "bad_crc": bad_crc, "duplicates": dup,
        "rx_span_s": round(span, 3),
        "rx_payload_kbit_s": round(eff * 8 / span / 1000, 2) if span > 0 else None,
        "gap_ms_median": gaps[len(gaps) // 2], "gap_ms_max": gaps[-1],
        "time_base_switches": switches,
        "first_missing": sorted(set(range(a.expect)) - set(good))[:10],
    }))


if __name__ == "__main__":
    main()
