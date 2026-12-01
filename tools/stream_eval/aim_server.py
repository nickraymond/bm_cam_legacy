#!/usr/bin/env python3
"""aim_server.py - live camera view over Wi-Fi for aiming the camera (not the bus).

Purpose
    Show what the camera sees in a browser so it can be pointed at a target.
    Runs rpicam-vid in MJPEG mode and re-serves the frames as a browser
    "multipart" stream. This goes over the Pi's Wi-Fi, NOT over the
    Bristlemouth bus; it is an aiming aid only.

Inputs   [--port 8092 --width 640 --height 360 --fps 10 --rotation 180
          --minutes 20]
Outputs  http://<pi>:<port>/        page with the live view
         http://<pi>:<port>/snap.jpg latest single frame
Assumes  camera is free (no sweep or production cycle running).
Example  python3 aim_server.py --minutes 20
Limits   exits by itself after --minutes so the camera is not left busy.
         Framing can differ a little between resolutions (sensor mode crop).
"""
import argparse
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

latest = {"jpg": b"", "n": 0}
cond = threading.Condition()


def pump(cmd):
    cam = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    buf = b""
    while True:
        data = os.read(cam.stdout.fileno(), 65536)
        if not data:
            os._exit(0)          # camera finished (time limit): stop the server too
        buf += data
        while True:
            s = buf.find(b"\xff\xd8")
            e = buf.find(b"\xff\xd9", s + 2) if s >= 0 else -1
            if s < 0 or e < 0:
                break
            with cond:
                latest["jpg"] = buf[s:e + 2]
                latest["n"] += 1
                cond.notify_all()
            buf = buf[e + 2:]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/":
            body = (b"<html><body style='background:#111;color:#ddd;font-family:sans-serif'>"
                    b"<h3>bmcam000 aiming view (Wi-Fi, not the bus)</h3>"
                    b"<img src='/stream' style='width:100%;max-width:960px'></body></html>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/snap.jpg"):
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(latest["jpg"])))
            self.end_headers()
            self.wfile.write(latest["jpg"])
        elif self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            seen = 0
            try:
                while True:
                    with cond:
                        cond.wait_for(lambda: latest["n"] != seen, timeout=5)
                        seen, jpg = latest["n"], latest["jpg"]
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                     + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_error(404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8092)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=360)
    ap.add_argument("--fps", type=int, default=10)
    ap.add_argument("--rotation", type=int, default=180)
    ap.add_argument("--minutes", type=float, default=20)
    a = ap.parse_args()
    cmd = ["rpicam-vid", "-n", "-t", str(int(a.minutes * 60000)), "--width", str(a.width),
           "--height", str(a.height), "--framerate", str(a.fps), "--codec", "mjpeg",
           "--quality", "60", "--rotation", str(a.rotation), "--flush", "-o", "-"]
    threading.Thread(target=pump, args=(cmd,), daemon=True).start()
    print("[aim] http://0.0.0.0:%d/ for %.0f min" % (a.port, a.minutes), flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.port), H).serve_forever()


if __name__ == "__main__":
    main()
