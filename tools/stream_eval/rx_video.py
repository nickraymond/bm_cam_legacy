#!/usr/bin/env python3
r"""rx_video.py - rebuild the live H.264 stream topside and serve it to a browser.

Purpose
    Follow the Spotter console log, pick out the lines sent by tx_video.py,
    check each CRC, base64-decode, and append the bytes to an H.264 stream.
    Serve that stream live on a small web page (the browser decodes it with
    the JMuxer library) together with live bandwidth and error counters.

Inputs   --log FILE (console log written by spotter_serial_monitor.py; the
         newest console_*.log in the same folder is picked up when the day
         rolls over) --out DIR [--run ID, 0 = follow whatever run is being
         sent and start fresh when the run id changes] [--port 8091]
Outputs  DIR/run_<id>.h264 (received stream per run), DIR/rx_stats.json
         (rewritten every 2 s), web page http://<host>:<port>/ , /stats JSON
Assumes  one sender, lines arrive in order; the monitor appends whole lines.
Example  python3 rx_video.py --log ~/spotter_logs/SPOT-33507C/console_20261130.log \
             --out ~/streameval/live
Limits   no retransmit and no reordering. A missing or bad-CRC line is counted
         and skipped; the picture recovers at the next key frame. Messages
         lost before the first one seen of a run are not counted. "Link load"
         is an estimate (payload + 49 bytes of framing per message). The page
         needs internet once to load JMuxer from the jsDelivr CDN.

Lines (after the Spotter's own prefix "<tick>t|<epoch> <node id>, "):
    SV,<run>,<seq>,<crc32 hex of base64 body>,<base64 body>     video chunk
    SM,<run>,<width>,<height>,<fps>,<bitrate>,<intra>           stream settings
"""
import argparse
import base64
import glob
import json
import os
import re
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Console prefix is an uptime tick ("2655247t") before the Spotter has GPS time
# and epoch seconds ("1796069424.109") after; accept both (seen 2026-11-30).
PRE = r"(?:\d+t|\d+\.\d+) [0-9a-f]{16}, "
PAT_V = re.compile(PRE + r"SV,(\d+),(\d+),([0-9a-f]{8}),(\S*)$")
PAT_M = re.compile(PRE + r"SM,(\d+),(\d+),(\d+),([0-9.]+),(\d+),(\d+)$")
SPS = (b"\x00\x00\x00\x01\x67", b"\x00\x00\x00\x01\x27")  # start code + SPS NAL header
WIRE_OVERHEAD = 49        # bytes of bm_serial + COBS framing per message (measured 44-49)
LINK_WIRE_KBIT = 92.1     # measured UART ceiling at 115200 baud, 2026-11-30

PAGE = rb"""<!doctype html><html><head><meta charset="utf-8"><title>Bus stream</title>
<style>body{font-family:sans-serif;background:#111;color:#ddd;margin:16px}
video{width:640px;max-width:100%;background:#000}
pre{font-size:14px;line-height:1.5} .bad{color:#ff7b72} .ok{color:#7ee787}</style></head><body>
<h3>bmcam000 live over the Bristlemouth bus (via Spotter USB console)</h3>
<video id="v" autoplay muted playsinline controls></video>
<pre id="s">waiting for stream...</pre>
<script src="https://cdn.jsdelivr.net/npm/jmuxer@2.0.5/dist/jmuxer.min.js"></script>
<script>
let gen = null, jm = null, pend = new Uint8Array(0);
const v = document.getElementById('v'), box = document.getElementById('s');
function lastStart(b){ for(let i=b.length-4;i>0;i--){ if(b[i]==0&&b[i+1]==0&&b[i+2]==0&&b[i+3]==1) return i; } return -1; }
async function play(fps){
  jm = new JMuxer({node:'v', mode:'video', fps:fps, flushingTime:200, debug:false});
  const r = await fetch('/live.h264'); const rd = r.body.getReader();
  for(;;){ const {done,value} = await rd.read(); if(done) break;
    const n = new Uint8Array(pend.length+value.length); n.set(pend); n.set(value,pend.length);
    const cut = lastStart(n);              // feed only whole NAL units
    if(cut>0){ jm.feed({video:n.slice(0,cut)}); pend = n.slice(cut); } else { pend = n; }
    if(v.paused) v.play().catch(()=>{});
    if(v.buffered.length && v.buffered.end(v.buffered.length-1)-v.currentTime>3)
      v.currentTime=v.buffered.end(v.buffered.length-1)-0.5;   // stay near live
  } }
async function poll(){
  let s; try{ s = await (await fetch('/stats')).json(); }catch(e){ box.textContent='receiver not answering'; return; }
  if(gen===null){ gen = s.generation; play((s.meta&&s.meta.fps)||10); }
  else if(s.generation!==gen){ location.reload(); return; }   // a new run started
  const m = s.meta||{}, q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality() : {};
  const err = (s.missing||0)+(s.bad_crc||0);
  box.innerHTML =
   'run '+s.run+'   settings: '+(m.width?m.width+'x'+m.height+' at '+m.fps+' fps, encoder target '+(m.bitrate/1000)+' kbit/s':'not received yet')+'\n'+
   'video rate:  '+s.video_kbit_s_10s+' kbit/s (last 10 s)   '+s.video_kbit_s+' kbit/s (run average)\n'+
   'link load:   '+s.wire_kbit_s_10s+' of about '+s.link_wire_kbit+' kbit/s UART ceiling (estimate)\n'+
   'frames:      '+s.fps_10s+' fps (last 10 s)   '+s.frames+' received in total\n'+
   '<span class="'+(err?'bad':'ok')+'">messages:    '+s.received_ok+' ok   '+s.missing+' missing ('+s.drop_pct+' %)   '+s.bad_crc+' bad CRC   '+s.duplicates+' duplicate</span>\n'+
   'last data:   '+s.last_line_age_s+' s ago\n'+
   'player:      '+v.videoWidth+'x'+v.videoHeight+'  t='+v.currentTime.toFixed(1)+' s  decoded '+(q.totalVideoFrames||0)+'  dropped by browser '+(q.droppedVideoFrames||0);
}
setInterval(poll, 1000); poll();
</script></body></html>"""


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.generation = 0
        self.reset(None)

    def reset(self, run):
        self.run = run
        self.generation += 1
        self.stream = bytearray()
        self.last_sps = 0
        self.ok = self.bad = self.missing = self.dup = self.frames = 0
        self.next_seq = None
        self.first_wall = self.last_wall = None
        self.recent = []          # (wall, video bytes, wire bytes est., frames)
        self.meta = {}
        self.tail = b""

    def stats(self):
        with self.lock:
            now = time.time()
            self.recent = [r for r in self.recent if now - r[0] <= 10]
            span = (self.last_wall - self.first_wall) if self.ok > 1 else 0
            total = self.ok + self.missing
            return {
                "run": self.run, "generation": self.generation, "meta": self.meta,
                "received_ok": self.ok, "missing": self.missing, "bad_crc": self.bad,
                "duplicates": self.dup,
                "drop_pct": round(100.0 * self.missing / total, 3) if total else 0.0,
                "video_bytes": len(self.stream), "frames": self.frames,
                "video_kbit_s": round(len(self.stream) * 8 / span / 1000, 1) if span else 0.0,
                "video_kbit_s_10s": round(sum(r[1] for r in self.recent) * 8 / 10 / 1000, 1),
                "wire_kbit_s_10s": round(sum(r[2] for r in self.recent) * 8 / 10 / 1000, 1),
                "fps_10s": round(sum(r[3] for r in self.recent) / 10.0, 1),
                "link_wire_kbit": LINK_WIRE_KBIT,
                "last_line_age_s": round(now - self.last_wall, 1) if self.last_wall else None,
            }


def count_frames(st, data):
    """Count picture NAL units (types 1 and 5) in newly arrived bytes."""
    scan = st.tail + data
    n, i = 0, scan.find(b"\x00\x00\x01")
    while i >= 0 and i + 3 < len(scan):
        if scan[i + 3] & 0x1F in (1, 5) and i + 4 < len(scan) and scan[i + 4] & 0x80:
            n += 1
        i = scan.find(b"\x00\x00\x01", i + 3)
    st.tail = scan[-4:]
    return n


def follow(path, want_run, st, out_dir):
    """Tail the console log from its current end and feed the state."""
    folder = os.path.dirname(path)
    f = open(path, errors="replace")
    f.seek(0, os.SEEK_END)
    out = None
    partial = ""
    idle = 0
    while True:
        chunk = f.readline()
        if not chunk:
            time.sleep(0.02)
            idle += 1
            if idle % 250 == 0:      # every ~5 s idle: has the monitor started a new day's log?
                newest = max(glob.glob(os.path.join(folder, "console_*.log")), default=path)
                if newest != path:
                    path, f, partial = newest, open(newest, errors="replace"), ""
            continue
        idle = 0
        partial += chunk
        if not partial.endswith("\n"):
            continue                  # the monitor is mid-line; wait for the rest
        line, partial = partial.rstrip("\n"), ""
        mm = PAT_M.search(line)
        mv = None if mm else PAT_V.search(line)
        if not mm and not mv:
            continue
        run = int((mm or mv).group(1))
        if want_run and run != want_run:
            continue
        data = b""
        with st.lock:
            if st.run != run:
                st.reset(run)
                if out:
                    out.close()
                out = open(os.path.join(out_dir, "run_%d.h264" % run), "ab")
            if mm:
                st.meta = {"width": int(mm.group(2)), "height": int(mm.group(3)),
                           "fps": float(mm.group(4)), "bitrate": int(mm.group(5)),
                           "intra": int(mm.group(6))}
                continue
            seq, crc, body = int(mv.group(2)), mv.group(3), mv.group(4)
            if "%08x" % (zlib.crc32(body.encode()) & 0xFFFFFFFF) != crc:
                st.bad += 1
                continue
            if st.next_seq is not None and seq < st.next_seq:
                st.dup += 1
                continue
            if st.next_seq is not None and seq > st.next_seq:
                st.missing += seq - st.next_seq
            st.next_seq = seq + 1
            data = base64.b64decode(body)
            base = len(st.stream)
            st.stream += data
            # Remember the newest key-frame header so a late viewer starts on one.
            for pat in SPS:
                i = st.stream.rfind(pat, max(0, base - 4))
                if i >= 0:
                    st.last_sps = max(st.last_sps, i)
            frames = count_frames(st, data)
            st.frames += frames
            st.ok += 1
            now = time.time()
            st.first_wall = st.first_wall or now
            st.last_wall = now
            st.recent.append((now, len(data), len(mv.group(0)) - 35 + WIRE_OVERHEAD, frames))
        if data and out:
            out.write(data)
            out.flush()


def make_handler(st):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, ctype, body):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                self._send("text/html", PAGE)
            elif self.path == "/stats":
                self._send("application/json", json.dumps(st.stats()).encode())
            elif self.path == "/live.h264":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()          # HTTP/1.0: body runs until close
                with st.lock:
                    pos, gen = st.last_sps, st.generation
                try:
                    while True:
                        with st.lock:
                            if st.generation != gen:
                                return      # new run: the page reloads itself
                            data = bytes(st.stream[pos:])
                        if data:
                            self.wfile.write(data)
                            self.wfile.flush()
                            pos += len(data)
                        else:
                            time.sleep(0.05)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self.send_error(404)
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--run", type=int, default=0, help="0 = follow any run")
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=8091)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    st = State()
    threading.Thread(target=follow, args=(a.log, a.run, st, a.out), daemon=True).start()

    def dump():
        while True:
            time.sleep(2)
            with open(os.path.join(a.out, "rx_stats.json"), "w") as f:
                json.dump(st.stats(), f)
    threading.Thread(target=dump, daemon=True).start()
    print("[rx_video] run=%s log=%s out=%s http://0.0.0.0:%d/" % (a.run or "any", a.log, a.out, a.port), flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.port), make_handler(st)).serve_forever()


if __name__ == "__main__":
    main()
