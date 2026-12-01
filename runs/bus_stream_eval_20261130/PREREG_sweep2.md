# Sweep 2 pre-registration (written 2026-11-30 ~1:20 PM Pacific, before any sweep 2 result was read)

Supersedes sweep 1 (aborted after one cell: the camera was moved to face a TV mid-run).
Setup: bmcam000 (Pi Zero 2W, IMX708) -> mote serial_bridge v0.13.11 @ 115200 baud -> bus -> SPOT-33507C
-> USB console -> nereus000. Topic spotter/printf, base64 video in lines of up to 1400 chars.
Encoder: rpicam-vid hardware H.264, target 40 kbit/s for every cell (sweep 1 showed the encoder
overshooting a 55 kbit/s target to ~77 kbit/s on motion; the link carries ~65 kbit/s of video),
key frame every 5 s, no rotation. 300 s per cell.
Scene: camera facing a TV playing underwater footage (moving scene; content differs from cell to cell,
so cells are not seeing identical pictures).

Cells (26): 320x240, 416x240, 640x360, 848x480 at 5/10/15/30 fps; 1280x720 and 1920x1080 at 2/5/10/15/30 fps.

Delivery verdict per cell (unchanged from sweep 1, fixed before the run):
- PASS: message drop <= 0.5 %, unsent_bytes = 0, lag_max <= 3 s, encoded fps >= 90 % of requested,
        received frames >= 99 % of encoded frames.
- FAIL: unsent_bytes > 0, or lag at capture end > 10 s, or encoded fps < 50 % of requested,
        or message drop > 5 %, or sender error / camera stall, or interrupted twice by a power cut.
- WARN: anything between.

Picture quality: no numeric score (a still reference is invalid on a moving scene). A cut sheet with one
frame per cell is the review artifact. n = 1 run per cell: no recommendation from a single cell alone.
