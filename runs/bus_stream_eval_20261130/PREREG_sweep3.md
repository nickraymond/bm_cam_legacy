# Sweep 3 pre-registration (written 2026-11-30 ~1:30 PM Pacific, before any sweep 3 result was read)

Supersedes sweep 2 (aborted in its second cell: the Pi hardware H.264 encoder stopped producing frames
30-56 s into two of three runs at a 40 kbit/s target on the moving scene; cause not established).
Change: encoder is now software libx264 (ffmpeg, preset veryfast, tune zerolatency, no B-frames),
fed raw frames from rpicam-vid, with a strict cap: bitrate = maxrate = 55 kbit/s, 1 s buffer.
Everything else as sweep 2: bmcam000 -> mote serial_bridge v0.13.11 @ 115200 -> bus -> SPOT-33507C USB
console -> nereus000; key frame every 5 s; no rotation; 300 s per cell; camera facing a TV playing
underwater footage (content differs cell to cell).

Cells (26): 320x240, 416x240, 640x360, 848x480 at 5/10/15/30 fps; 1280x720 and 1920x1080 at 2/5/10/15/30 fps.

Delivery verdict per cell (unchanged, fixed before the run):
- PASS: message drop <= 0.5 %, unsent_bytes = 0, lag_max <= 3 s, encoded fps >= 90 % of requested,
        received frames >= 99 % of encoded frames.
- FAIL: unsent_bytes > 0, or lag at capture end > 10 s, or encoded fps < 50 % of requested,
        or message drop > 5 %, or sender error / camera stall, or interrupted twice by a power cut.
- WARN: anything between.

Expected failure mode with a strict rate cap: the link is never overrun, so large settings should fail on
CPU (the Pi Zero 2W cannot encode them in real time -> encoded fps below requested), and survive only
with a very coarse picture. Picture quality: cut sheet, one frame per cell, no numeric score.
n = 1 run per cell: no recommendation from a single cell alone.
