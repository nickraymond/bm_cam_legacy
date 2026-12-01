#!/usr/bin/env python3
"""tx_video.py - live H.264 from the camera Pi onto the bus (stream evaluation).

Purpose
    Run rpicam-vid (the Pi's hardware H.264 encoder), cut its byte stream into
    chunks, base64 each chunk and send it as one spotter/printf line through
    the mote UART. rx_video.py / rx_extract.py on the topside Pi rebuild the
    stream from the Spotter USB console. No cellular use (spotter/printf is
    console-only, per bm_serial.spotter_print).

Inputs   --run ID --seconds N [--width 320 --height 240 --fps 10
         --bitrate 55000 --intra FRAMES --rotation 0|180 --chunk 1020]
Outputs  progress lines on stderr every 5 s, one JSON summary line on stdout
Assumes  runs on the bmcam Pi, camera free (no production cycle running),
         mote app = serial_bridge at 115200 baud (measured 2026-11-30:
         about 89 kbit/s of text payload at 1400-char lines).
Example  python3 tx_video.py --run 20 --seconds 60
Limits   no retransmit: a lost line corrupts the picture until the next key
         frame. The UART write blocks at wire speed. A reader thread drains
         the encoder so the encoder is never stalled by the link; whatever the
         link cannot carry piles up in memory and shows as "lag" (age of the
         oldest unsent byte). After the capture ends, at most --grace seconds
         are spent flushing; the rest is dropped and reported as unsent_bytes.

Line formats: SV,<run>,<seq>,<crc32 hex of base64 body>,<base64 body>   video chunk
              SM,<run>,<width>,<height>,<fps>,<bitrate>,<intra>          settings, every 10 s
"""
import argparse
import base64
import collections
import json
import os
import signal
import subprocess
import sys
import termios
import threading
import time
import zlib

sys.path.insert(0, "/home/pi/BM_Devel_Pi")
import bm_serial  # noqa: E402


class Reader(threading.Thread):
    """Drain the encoder's stdout as fast as it produces, with arrival times."""

    def __init__(self, fd):
        super().__init__(daemon=True)
        self.fd = fd
        self.lock = threading.Lock()
        self.parts = []                      # bytes not yet taken by the sender
        self.marks = collections.deque()     # (arrival time, cumulative bytes)
        self.produced = 0
        self.frames = 0                      # VCL NAL units seen (types 1 and 5)
        self.eof_at = None
        self.last_data_at = time.monotonic()
        self._tail = b""

    def run(self):
        while True:
            data = os.read(self.fd, 65536)
            if not data:
                self.eof_at = time.monotonic()
                return
            # Count frames: start code 00 00 01 followed by NAL type 1 or 5.
            scan = self._tail + data
            i = scan.find(b"\x00\x00\x01")
            n = 0
            while i >= 0 and i + 3 < len(scan):
                # One frame can be several slices; count only the slice that
                # starts the picture (first_mb_in_slice = 0 -> top bit set).
                if scan[i + 3] & 0x1F in (1, 5) and i + 4 < len(scan) and scan[i + 4] & 0x80:
                    n += 1
                i = scan.find(b"\x00\x00\x01", i + 3)
            self._tail = scan[-4:]
            with self.lock:
                self.last_data_at = time.monotonic()
                self.parts.append(data)
                self.produced += len(data)
                self.frames += n
                self.marks.append((time.monotonic(), self.produced))

    def take(self):
        with self.lock:
            out, self.parts = b"".join(self.parts), []
            return out

    def lag(self, sent):
        """Seconds since the oldest byte that has not been sent yet arrived."""
        with self.lock:
            while self.marks and self.marks[0][1] <= sent:
                self.marks.popleft()
            return time.monotonic() - self.marks[0][0] if self.marks else 0.0


PROCS = []   # camera pipeline processes (rpicam-vid, plus ffmpeg in x264 mode)


def kill_group(_proc=None):
    """Stop the whole camera pipeline."""
    for p in PROCS:
        try:
            p.send_signal(signal.SIGKILL)
        except (ProcessLookupError, OSError):
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=int, required=True)
    ap.add_argument("--seconds", type=int, required=True)
    ap.add_argument("--width", type=int, default=320)
    ap.add_argument("--height", type=int, default=240)
    ap.add_argument("--fps", type=float, default=10)
    ap.add_argument("--bitrate", type=int, default=55000, help="encoder target, bit/s")
    ap.add_argument("--intra", type=int, default=0, help="frames between key frames (0 = 5 s worth)")
    ap.add_argument("--rotation", type=int, default=0, choices=(0, 180))
    ap.add_argument("--chunk", type=int, default=1020, help="binary bytes per message")
    ap.add_argument("--hold-ms", type=int, default=100,
                    help="send a short chunk if this long passes with data waiting")
    ap.add_argument("--encoder", choices=("hw", "x264"), default="hw",
                    help="hw = Pi hardware H.264 (rpicam-vid default); x264 = software "
                         "libx264 inside rpicam-vid with a strict rate cap (maxrate = bitrate, "
                         "1 s buffer). The hardware encoder overshot and froze at low "
                         "bitrates on a moving scene (2026-11-30).")
    ap.add_argument("--preset", default="veryfast", help="x264 preset")
    ap.add_argument("--skip-every", type=int, default=0,
                    help="TEST AID: do not send every Nth message (its sequence number is "
                         "still used up) so the receiver's loss counters can be checked")
    ap.add_argument("--stall-s", type=float, default=15.0,
                    help="give up if the encoder produces nothing for this long")
    ap.add_argument("--grace", type=float, default=5.0,
                    help="seconds allowed to flush after the capture ends")
    a = ap.parse_args()
    intra = a.intra or max(1, int(round(a.fps * 5)))

    base = ["rpicam-vid", "-n", "-t", str(a.seconds * 1000),
            "--width", str(a.width), "--height", str(a.height),
            "--framerate", str(a.fps), "--bitrate", str(a.bitrate),
            "--intra", str(intra), "--rotation", str(a.rotation)]
    if a.encoder == "hw":
        cmd = base + ["--codec", "h264", "--inline", "--flush", "-o", "-"]
    else:
        # This Pi's rpicam-vid has no libav codec built in ("Unrecognised codec
        # libav", 2026-11-30), so raw YUV frames are piped into ffmpeg/libx264.
        # rpicam-vid pads each raw row to a multiple of 64 pixels (measured:
        # 416 wide -> 448, 848 -> 896), so ffmpeg reads the padded size and crops.
        stride = (a.width + 63) // 64 * 64
        cmd = base + ["--codec", "yuv420", "--flush", "-o", "-"]
        ff = ["ffmpeg", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p",
              "-video_size", "%dx%d" % (stride, a.height), "-framerate", "%g" % a.fps, "-i", "-"]
        if stride != a.width:
            ff += ["-vf", "crop=%d:%d:0:0" % (a.width, a.height)]
        ff += ["-c:v", "libx264", "-preset", a.preset, "-tune", "zerolatency",
               "-x264-params", "sliced-threads=0:rc-lookahead=0", "-bf", "0",
               "-b:v", str(a.bitrate), "-maxrate", str(a.bitrate), "-bufsize", str(a.bitrate),
               "-g", str(intra), "-keyint_min", str(intra), "-sc_threshold", "0",
               "-flush_packets", "1", "-f", "h264", "pipe:1"]
    print("[tx_video] " + " ".join(cmd), file=sys.stderr, flush=True)
    bm = bm_serial.BristlemouthSerial()
    errlog = open("/dev/shm/tx_video_rpicam_%d.err" % a.run, "wb")
    if a.encoder == "hw":
        cam = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errlog, bufsize=0)
        PROCS.append(cam)
    else:
        print("[tx_video] | " + " ".join(ff), file=sys.stderr, flush=True)
        src = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errlog, bufsize=0)
        cam = subprocess.Popen(ff, stdin=src.stdout, stdout=subprocess.PIPE, stderr=errlog, bufsize=0)
        src.stdout.close()
        PROCS.extend([src, cam])
    rd = Reader(cam.stdout.fileno())
    rd.start()

    # Settings line for the receiver's web page, repeated every 10 s.
    meta = "SM,%d,%d,%d,%g,%d,%d" % (a.run, a.width, a.height, a.fps, a.bitrate, intra)
    next_meta = 0.0
    skipped = 0

    buf = bytearray()
    seq = sent = wire_bytes = 0
    lag_max = lag_sum = 0.0
    lag_n = 0
    lag_at_capture_end = None
    unsent = 0
    stalled = False
    last_send = t0 = time.monotonic()
    next_report = t0 + 5.0

    while True:
        buf += rd.take()
        now = time.monotonic()
        if now >= next_meta:
            wire_bytes += bm.spotter_print(meta)
            next_meta = now + 10.0
        eof = rd.eof_at is not None
        if eof and lag_at_capture_end is None:
            lag_at_capture_end = rd.lag(sent)
        if not buf:
            if eof:
                break
            # Watchdog: on 2026-11-30 rpicam-vid stopped producing frames 30 s into
            # a run and never exited (cause unknown). Do not hang the sweep on it.
            if now - rd.last_data_at > a.stall_s or now - t0 > a.seconds + 30:
                stalled = True
                kill_group(cam)
                break
            time.sleep(0.005)
            continue
        if eof and now - rd.eof_at > a.grace:
            unsent = len(buf)            # the link could not carry this in time
            break
        if len(buf) >= a.chunk or eof or (now - last_send) * 1000 >= a.hold_ms:
            chunk = bytes(buf[:a.chunk])
            del buf[:a.chunk]
            body = base64.b64encode(chunk).decode()
            line = "SV,%d,%d,%08x,%s" % (a.run, seq, zlib.crc32(body.encode()) & 0xFFFFFFFF, body)
            if a.skip_every and seq % a.skip_every == a.skip_every - 1:
                skipped += 1                       # deliberate loss (test aid)
            else:
                wire_bytes += bm.spotter_print(line)   # blocks at UART speed
            sent += len(chunk)
            seq += 1
            last_send = time.monotonic()
            lag = rd.lag(sent)
            lag_max = max(lag_max, lag)
            lag_sum += lag
            lag_n += 1
        else:
            time.sleep(0.005)
        if now >= next_report:
            print("[tx_video] t=%5.1fs msgs=%d produced=%.1f kbit/s sent=%.1f kbit/s lag=%.1fs backlog=%d B" % (
                now - t0, seq, rd.produced * 8 / (now - t0) / 1000, sent * 8 / (now - t0) / 1000,
                rd.lag(sent), len(buf)), file=sys.stderr, flush=True)
            next_report = now + 5.0

    termios.tcdrain(bm.uart.fileno())
    dt = time.monotonic() - t0
    try:
        cam.wait(timeout=5)
    except subprocess.TimeoutExpired:
        kill_group(cam)
    bm.deinit()
    cap_s = (rd.eof_at - t0) if rd.eof_at else dt
    print(json.dumps({
        "run": a.run, "seconds": a.seconds, "res": "%dx%d" % (a.width, a.height),
        "fps": a.fps, "encoder": a.encoder, "bitrate_target": a.bitrate, "intra": intra, "rotation": a.rotation,
        "messages": seq, "skipped_on_purpose": skipped, "produced_bytes": rd.produced, "sent_bytes": sent,
        "unsent_bytes": unsent, "wire_bytes": wire_bytes,
        "frames_encoded": rd.frames, "encoded_fps": round(rd.frames / cap_s, 2) if cap_s else None,
        "elapsed_s": round(dt, 2), "capture_s": round(cap_s, 2),
        "produced_kbit_s": round(rd.produced * 8 / cap_s / 1000, 2) if cap_s else None,
        "sent_kbit_s": round(sent * 8 / dt / 1000, 2),
        "wire_kbit_s": round(wire_bytes * 8 / dt / 1000, 2),
        "lag_max_s": round(lag_max, 2), "lag_mean_s": round(lag_sum / lag_n, 2) if lag_n else None,
        "lag_at_capture_end_s": round(lag_at_capture_end or 0.0, 2),
        "camera_stalled": stalled, "rpicam_exit": cam.returncode,
    }), flush=True)


if __name__ == "__main__":
    main()
