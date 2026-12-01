# Bus video stream evaluation, 2026-11-30

**Question (Nick):** a customer wants an underwater camera that streams 720p or 1080p. How fast can
bmcam000 push data onto the Bristlemouth bus today, what video does that support, and what would a
sellable stream need?

**Answer in one line:** today's path carries about 65 kbit/s of video with near-zero loss, which is a
low-rate monitoring view, not video streaming. A watchable picture needs roughly 1 Mbit/s and a good
720p/1080p picture about 3 Mbit/s, which the UART path cannot reach even at 2x.

**Nick's take-away (2026-11-30):** "I need the SPI boards, and even then a likely target is 720p at
30 fps with 1.5-3 Mbit/s speeds."

## Setup

- Camera: bmcam000, Pi Zero 2W, IMX708 wide (dev unit, not potted).
- Path: Pi UART at 115200 baud -> mote `serial_bridge@ENG-v0.13.11` (unchanged, Nick's constraint) -> bus ->
  Spotter SPOT-33507C (bridge v0.13.11, firmware v2.16.8) -> USB console -> nereus000 (Pi Zero 2W) running
  `spotter_serial_monitor.py`.
- Topic `spotter/printf`: the Spotter prints each message on its USB console. Per the `spotter_print`
  docstring in `bm_serial.py` this never enters the transmit queue (no cellular use). The path is text-only,
  so video bytes are base64-coded (3 bytes of video per 4 characters).
- Bus power: `bridgePowerControllerEnabled` already read 0 (always on); not changed.
- Tools: `tools/stream_eval/` (this PR). Raw outputs: `~/NereusData/bm_cam_legacy/2026-11-30_bus_stream_eval/`
  (videos, cut sheets, received streams; not in git).

## 1. Link speed (numbered, CRC-checked text lines, no gap)

| Message size | Duration | Delivered | Text payload rate | Drops |
|---|---|---|---|---|
| 300 chars | 14 s | 480 / 480 | 80.1 kbit/s | 0 |
| 700 chars | 13 s | 205 / 205 | 86.5 kbit/s | 0 |
| 1000 chars | 13 s | 144 / 144 | 88.0 kbit/s | 0 |
| 1400 chars | 13 s | 103 / 103 | 89.0 kbit/s | 0 |
| 1400 chars | 299 s | 2379 / 2380 | 89.0 kbit/s | 1 (0.04 %) |

- Wire rate was 92.1 kbit/s in every run: the 115200-baud UART is saturated (10 bits per byte).
- 89 kbit/s of base64 text = about 65 kbit/s of video at full 1400-char messages.
- The one lost message coincides with `[BRIDGE] [ERROR] Bridge RX Processing Packet Failure: -6` on the
  Spotter console in the same second.
- Source: `link_sweep_results.jsonl`. The fifth row was first scored as 33.7 % loss: the Spotter got GPS
  time mid-run and its console prefix changed from an uptime tick (`2655247t`) to epoch seconds
  (`1796069424.109`), which the scorer did not match. Re-scored after the fix; both rows are in the file.

## 2. Live video over the bus

- First stream (hardware H.264, 320x240, 10 fps, 60 s, still scene): 364 / 364 messages, received byte
  count equal to sent (251,204), 592 frames decoded.
- Topside web app (`rx_video.py`, port 8091): live picture in the browser (JMuxer) plus video rate, link
  load, frame rate, messages ok / missing / bad CRC / duplicate, and player state. Checked with a
  deliberate-loss run (every 50th message not sent: 196 ok, 3 missing reported, 3 skipped) and by loading
  the page in headless Chrome during a run (player decoding at 320x240, stats populated).

### Encoder findings

- **Still scene hides everything.** On the still bench scene even 1920x1080 at 30 fps produced only
  42 kbit/s from the hardware encoder. All sweep results below are on a moving scene (camera filming a TV
  playing underwater footage).
- **Hardware encoder (rpicam-vid h264) at low bitrate on motion:** with a 55 kbit/s target it produced more
  than the link carries (backlog grew by about 11 kbit/s while sending about 66 kbit/s; lag reached 10.5 s).
  With a 40 kbit/s target it stopped producing frames and never exited in 2 of 3 runs (at about 30 s and
  56 s; the third was still running at 86 s when stopped). Cause not established. `tx_video.py` now has a
  watchdog for this.
- **Software x264 with a strict cap** (ffmpeg libx264, veryfast, zerolatency, no B-frames, maxrate =
  bitrate, 1 s buffer, fed raw frames from rpicam-vid) holds the cap and did not stall. This Pi's
  rpicam-vid has no libav codec, hence the raw pipe; raw rows are padded to a multiple of 64 pixels.

### Sweep 3: resolution x frame rate, 300 s per cell, x264 capped at 55 kbit/s

Bars were fixed before the run (`PREREG_sweep3.md`). They measure delivery only.

| Resolution | fps asked | fps encoded | Video kbit/s | Msg drop % | Frames received | Lag max s | Unsent bytes | - | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| 320x240 | 5 | 4.96 | 45.92 | 0.0 | 1493 / 1493 | 0.61 | 0 | - | PASS |
| 320x240 | 10 | 9.94 | 48.39 | 0.0 | 2992 / 2992 | 0.51 | 0 | - | PASS |
| 320x240 | 15 | 14.94 | 51.87 | 0.0 | 4492 / 4492 | 0.49 | 0 | - | PASS |
| 320x240 | 30 | 29.91 | 53.43 | 0.0 | 8993 / 8993 | 0.51 | 0 | - | PASS |
| 416x240 | 5 | 4.96 | 44.92 | 0.0 | 1493 / 1493 | 0.61 | 0 | - | PASS |
| 416x240 | 10 | 9.95 | 48.18 | 0.0 | 2992 / 2992 | 0.49 | 0 | - | PASS |
| 416x240 | 15 | 14.94 | 51.76 | 0.0 | 4492 / 4492 | 0.49 | 0 | - | PASS |
| 416x240 | 30 | 29.92 | 53.12 | 0.0 | 8993 / 8993 | 0.56 | 0 | - | PASS |
| 640x360 | 5 | 4.96 | 45.59 | 0.0 | 1493 / 1493 | 0.61 | 0 | - | PASS |
| 640x360 | 10 | 9.96 | 46.67 | 0.0 | 2992 / 2992 | 0.49 | 0 | - | PASS |
| 640x360 | 15 | 14.94 | 49.74 | 0.0 | 4492 / 4492 | 0.51 | 0 | - | PASS |
| 640x360 | 30 | 29.92 | 50.78 | 0.0 | 8993 / 8993 | 0.51 | 0 | - | PASS |
| 848x480 | 5 | 4.97 | 46.21 | 0.0 | 1493 / 1493 | 0.61 | 0 | - | PASS |
| 848x480 | 10 | 9.95 | 47.62 | 0.0 | 2993 / 2993 | 0.54 | 0 | - | PASS |
| 848x480 | 15 | 14.92 | 47.14 | 0.0 | 4491 / 4491 | 0.53 | 0 | - | PASS |
| 848x480 | 30 | 29.91 | 48.93 | 0.0 | 8993 / 8993 | 0.57 | 0 | - | PASS |
| 1280x720 | 2 | 1.97 | 41.49 | 0.0 | 593 / 593 | 1.85 | 0 | - | PASS |
| 1280x720 | 5 | 4.96 | 45.86 | 0.0 | 1493 / 1493 | 0.61 | 0 | - | PASS |
| 1280x720 | 10 | 9.93 | 38.8 | 0.0 | 2992 / 2992 | 0.61 | 0 | - | PASS |
| 1280x720 | 15 | 14.92 | 28.54 | 0.0 | 4492 / 4492 | 0.49 | 0 | - | PASS |
| 1280x720 | 30 | 29.88 | 31.25 | 0.0 | 8992 / 8992 | 0.53 | 0 | - | PASS |
| 1920x1080 | 2 | 1.96 | 39.43 | 0.0 | 593 / 593 | 1.39 | 0 | - | PASS |
| 1920x1080 | 5 | 4.87 | 39.54 | 0.0 | 1479 / 1479 | 0.73 | 0 | - | PASS |
| 1920x1080 | 10 | 9.79 | 42.26 | 0.0 | 2972 / 2972 | 0.49 | 0 | - | PASS |
| 1920x1080 | 15 | 13.42 | 40.31 | 0.0 | 4096 / 4096 | 0.47 | 0 | - | WARN |
| 1920x1080 | 30 | 11.5 | 19.64 | 0.0 | 3516 / 3516 | 0.39 | 0 | - | FAIL |

- 24 PASS, 1 WARN (1920x1080 at 15 fps reached 13.4 fps), 1 FAIL (1920x1080 at 30 fps reached 11.5 fps):
  the Pi Zero 2W CPU is the delivery edge for software encoding. Hottest reading 74.1 C after 1280x720 at
  30 fps, `throttled=0x0` throughout (`sweep3_thermal.txt`).
- **Delivery was the wrong bar.** Every frame arrives because the cap protects the link, but the picture at
  1280x720 and above is unusable blocks at this bitrate (Nick, on the 720p30 frame: "this rez is shit";
  "the video has fragmentation and is not usable for watching"). 640x360 at 10 fps is recognizable but
  coarse. Per-cell frames are in the run folder's `sweep3/cutsheet.png`; each cell saw different footage.
- Sweeps 1 and 2 were aborted (scene changed mid-run; hardware encoder stalls). Their pre-registrations are
  kept for the record.

## 3. Quality vs bitrate (offline, no rig)

30 s of 1080p30 reference recorded from bmcam000 (12 Mbit/s, same TV scene), re-encoded on the laptop with
the live stream's exact x264 settings at 105 combinations, each scored with VMAF against the reference after
scaling back to 1080p30. Rule of thumb used here: about 70 fair, 80 good, 90+ near the original.


VMAF at 10 fps (rows: resolution, columns: bitrate cap in kbit/s)

| Resolution | 55 | 110 | 200 | 400 | 800 | 1500 | 3000 |
|---|---|---|---|---|---|---|---|
| 416x240 | 0 | 8 | 16 | 22 | 26 | 27 | 28 |
| 640x360 | 0 | 9 | 21 | 31 | 37 | 40 | 42 |
| 848x480 | 0 | 6 | 20 | 34 | 42 | 45 | 47 |
| 1280x720 | 0 | 0 | 12 | 31 | 43 | 48 | 50 |
| 1920x1080 | 0 | 0 | 1 | 20 | 37 | 46 | 50 |

VMAF at 15 fps (rows: resolution, columns: bitrate cap in kbit/s)

| Resolution | 55 | 110 | 200 | 400 | 800 | 1500 | 3000 |
|---|---|---|---|---|---|---|---|
| 416x240 | 0 | 9 | 18 | 27 | 33 | 36 | 38 |
| 640x360 | 0 | 8 | 22 | 36 | 47 | 52 | 56 |
| 848x480 | 0 | 5 | 21 | 39 | 52 | 59 | 63 |
| 1280x720 | 0 | 0 | 11 | 35 | 52 | 62 | 68 |
| 1920x1080 | 0 | 0 | 0 | 19 | 44 | 59 | 68 |

VMAF at 30 fps (rows: resolution, columns: bitrate cap in kbit/s)

| Resolution | 55 | 110 | 200 | 400 | 800 | 1500 | 3000 |
|---|---|---|---|---|---|---|---|
| 416x240 | 0 | 7 | 18 | 29 | 38 | 43 | 46 |
| 640x360 | 0 | 8 | 23 | 41 | 55 | 63 | 69 |
| 848x480 | 0 | 3 | 22 | 43 | 61 | 72 | 79 |
| 1280x720 | 0 | 0 | 6 | 36 | 62 | 77 | 85 |
| 1920x1080 | 0 | 0 | 0 | 10 | 47 | 71 | 85 |

- Today's link (55) and a 2x UART (110) score 0-9 at every resolution.
- Fair: 848x480 or 1280x720 at 30 fps at about 1.5 Mbit/s (72, 77). Good: 1280x720 or 1920x1080 at 30 fps
  at about 3 Mbit/s (85).
- Below about 400 kbit/s the smaller resolutions win; 1280x720 leads from about 800 kbit/s.
- Limits: one clip, one scene type (camera filming a TV in a dark room; sensor noise is costly to encode, so
  real scenes may do somewhat better). Not sent over the bus. VMAF against a 30 fps reference also penalizes
  10 and 15 fps for motion. n = 1 per cell. Cut sheets (same frame, every cell): run folder
  `quality_ladder/cutsheet_{10,15,30}fps.png`.

## 4. Incidents on the rig (all times Pacific)

- **12:18 PM: Spotter reset itself.** Console: `[ORC] Running health check!` then
  `[SYS] [ERROR] rebootctl reset 2. Source: 7`. Bus power dropped, bmcam000 hard-rebooted mid-stream, and
  the Spotter banner returned 5 min 7 s later. At 1:18 PM the same check logged
  `Reboot limit reached, ignoring. (source 7)` with no stream running, so the stream is not the trigger.
  nereus000's rig health monitor reported `SPOT-33507C charger THERMAL_FAULT since 17:42:56Z`; whether that
  is the cause is not established.
- **nereus000 rebooted twice** (about 1:18 PM and 3:47 PM), cause unknown. The console monitor restarts by
  itself; `rx_video.py` does not.
- **bmcam000 Wi-Fi power save was on** at boot; turned off and made persistent (see `CHANGES_bmcam000.md`).

## 5. Sofar bm_sbc review (read 2026-11-30)

`bristlemouth/bm_sbc` runs the Bristlemouth stack on the Pi (UART gateway to a mote). Its UART transport
tops out at 230400 baud (`src/transports/uart_l2/uart_l2_transport.cpp`) and `docs/uart-gateway.md` says it
is "Not yet validated on physical hardware". No releases or images are published. It needs different mote
firmware, so it was out of scope under "keep the mote app the same". It is the natural software stack for a
Pi directly on the bus.

## 6. What this does and does not show

- Shown: the UART path delivers about 65 kbit/s of video for minutes at a time with about 0.04 % message
  loss; live view and counters work end to end; x264 with a strict cap is the safe encoder at this rate.
- Not shown: anything above 65 kbit/s over the bus; the hardware encoder as a streaming source at Mbit
  rates; behaviour in water; runs longer than 5 minutes per setting; recovery from loss (no retransmit, a
  lost message corrupts the picture until the next key frame); the stream with the Spotter removed.
- Next (after the SPI boards): repeat sections 1-2 with the Pi on the bus, target 1280x720 at 30 fps at
  1.5-3 Mbit/s, hardware encoder.

## 7. Files

| File | What |
|---|---|
| `link_sweep_results.jsonl` | sender + receiver summary per link test |
| `sweep3_results.csv`, `sweep3_thermal.txt` | sweep 3 per cell, Pi temperature per cell |
| `quality_ladder.csv` | VMAF and actual bitrate for all 105 cells |
| `PREREG_sweep{1,2,3}.md` | pass/fail bars, written before each sweep |
| `CHANGES_bmcam000.md` | what was changed on bmcam000 and how to restore it |

Re-run: see the header of each script in `tools/stream_eval/` (purpose, inputs, example command).
