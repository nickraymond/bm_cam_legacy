# Sweep 1 pre-registration (written 2026-11-30 ~1:05 PM Pacific, before any sweep result was read)

Setup: bmcam000 (Pi Zero 2W, IMX708) -> mote serial_bridge v0.13.11 @ 115200 baud -> bus -> SPOT-33507C
-> USB console -> nereus000. Topic spotter/printf, base64 video in 1400-char lines. Encoder: rpicam-vid
hardware H.264, target 55 kbit/s for every cell, key frame every 5 s, rotation 180. 300 s per cell.
Scene: still indoor bench scene (camera not moved). This is the BEST case for video compression.

Cells (26): 320x240, 416x240, 640x360, 848x480 at 5/10/15/30 fps; 1280x720 and 1920x1080 at 2/5/10/15/30 fps.

Delivery verdict per cell (fixed before the run):
- PASS: message drop <= 0.5 %, unsent_bytes = 0, lag_max <= 3 s, encoded fps >= 90 % of requested,
        received frames >= 99 % of encoded frames.
- FAIL: unsent_bytes > 0, or lag at capture end > 10 s, or encoded fps < 50 % of requested,
        or message drop > 5 %, or sender error, or interrupted twice by a power cut.
- WARN: anything between.

Picture quality: SSIM of the streamed picture (frames from 120 s to 150 s) against a 6 Mbit/s reference
clip of the same geometry taken just before the cell. Reported as a number plus a cut sheet; no pass bar,
because a still scene overstates quality for a moving underwater scene. n = 1 run per cell: no
recommendation is to be drawn from a single cell on its own.
