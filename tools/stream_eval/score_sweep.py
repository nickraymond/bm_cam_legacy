#!/usr/bin/env python3
"""score_sweep.py - score a sweep_video.sh run: table, CSV and cut sheet.

Purpose
    Runs on the laptop. Pulls the sender results from the camera Pi, rebuilds
    each run's received stream on the topside Pi (rx_extract.py), measures
    picture quality against the per-cell reference clip, applies the
    pre-registered delivery bars, and writes results.csv, results.md and
    cutsheet.png. Safe to run while the sweep is still going (partial table).

Inputs   --out DIR  [--cam pi@bmcam000 --top pi@nereus000 --spot SPOT-33507C
                     --remote-dir streameval/sweep1]
Outputs  DIR/results.csv, results.md, cutsheet.png, tiles/, run_<id>.h264,
         ref_<id>.h264, rx_<id>.json, tx_results.jsonl, started.txt, driver.log
Assumes  ffmpeg with ssim/drawtext/tile on the laptop; ssh keys to both Pis.
Example  python3 score_sweep.py --out ~/NereusData/bm_cam_legacy/2026-11-30_bus_stream_eval/sweep1
Limits   SSIM is against a 6 Mbit/s reference of the same still scene; it says
         nothing about moving scenes. Cut-sheet tiles are scaled to one display
         size (small pictures are enlarged), never 1:1.
"""
import argparse
import csv
import json
import os
import re
import subprocess

FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
TILE_W, TILE_H, LABEL_H = 480, 270, 44


def sh(cmd, check=False):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SystemExit("FAILED: %s\n%s" % (" ".join(cmd), r.stderr[-400:]))
    return r


def verdict(tx, rx):
    """Pre-registered delivery bars (PREREG_sweep1.md)."""
    if "messages" not in tx:
        return "FAIL"
    fps_ratio = tx["encoded_fps"] / tx["fps"] if tx.get("encoded_fps") else 0
    drop = rx.get("drop_pct", 100.0) if rx else 100.0
    frame_ratio = rx["rx_frames"] / tx["frames_encoded"] if rx and tx["frames_encoded"] else 0
    if tx["unsent_bytes"] > 0 or tx["lag_at_capture_end_s"] > 10 or fps_ratio < 0.5 or drop > 5:
        return "FAIL"
    if drop <= 0.5 and tx["lag_max_s"] <= 3 and fps_ratio >= 0.9 and frame_ratio >= 0.99:
        return "PASS"
    return "WARN"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--cam", default="pi@bmcam000")
    ap.add_argument("--top", default="pi@nereus000")
    ap.add_argument("--spot", default="SPOT-33507C")
    ap.add_argument("--remote-dir", default="streameval/sweep1")
    ap.add_argument("--title", default="Sweep  bmcam000 to bus to SPOT-33507C USB  115200 baud",
                    help="cut sheet title (no colons, commas or quotes)")
    a = ap.parse_args()
    out = os.path.expanduser(a.out)
    os.makedirs(os.path.join(out, "tiles"), exist_ok=True)

    print("[score] pulling sender files from", a.cam)
    for name in ("tx_results.jsonl", "started.txt", "driver.log"):
        sh(["scp", "-q", "%s:%s/%s" % (a.cam, a.remote_dir, name), out + "/"])
    sh(["scp", "-q", "%s:%s/ref_*.h264" % (a.cam, a.remote_dir), out + "/"])
    rows = [json.loads(l) for l in open(os.path.join(out, "tx_results.jsonl")) if l.strip()]
    logs = sh(SSH + [a.top, "ls -tr ~/spotter_logs/%s/console_*.log | tail -2" % a.spot]).stdout.split()
    sh(SSH + [a.top, "mkdir -p ~/" + a.remote_dir])

    # Start time of each run's last attempt (run ids were reused by aborted sweeps
    # earlier in the same console log, so the extract must not look further back).
    since = {}
    for l in open(os.path.join(out, "started.txt")):
        f = l.split()
        if len(f) >= 2:
            since[int(f[0])] = f[1]

    table = []
    for tx in rows:
        run = tx["run"]
        rec = {"run": run, "res": tx.get("res"), "fps": tx.get("fps"), "status": tx.get("status", "")}
        rx = None
        if "messages" in tx:
            rxj = os.path.join(out, "rx_%d.json" % run)
            h264 = os.path.join(out, "run_%d.h264" % run)
            if not (os.path.exists(rxj) and os.path.exists(h264)):
                r = sh(SSH + [a.top, "python3 ~/streameval/rx_extract.py --log %s --run %d --out ~/%s/run_%d.h264 --expect %d --since %s"
                              % (" ".join(logs), run, a.remote_dir, run, tx["messages"], since.get(run, "0"))])
                line = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
                if line.startswith("{"):
                    open(rxj, "w").write(line)
                    sh(["scp", "-q", "%s:%s/run_%d.h264" % (a.top, a.remote_dir, run), h264])
                else:
                    print("[score] run %d: receiver extract failed: %s" % (run, r.stderr[-200:]))
            if os.path.exists(rxj):
                rx = json.load(open(rxj))
            fps = tx["fps"]
            ssim = None
            ref = os.path.join(out, "ref_%d.h264" % run)
            refpng = os.path.join(out, "tiles", "ref_%d.png" % run)
            if rx and os.path.exists(ref) and os.path.getsize(ref) > 0:
                # Last frame of the reference clip (each frame overwrites the PNG; a
                # 3 s clip at low fps has too few frames to pick a fixed index).
                sh(["ffmpeg", "-loglevel", "error", "-y", "-r", str(fps), "-i", ref,
                    "-update", "1", refpng])
                if os.path.exists(refpng):
                    fa, fb = int(120 * fps), int(150 * fps)
                    r = sh(["ffmpeg", "-hide_banner", "-r", str(fps), "-i", h264, "-loop", "1", "-i", refpng,
                            "-filter_complex",
                            "[0:v]trim=start_frame=%d:end_frame=%d,setpts=PTS-STARTPTS[a];[a][1:v]ssim=shortest=1" % (fa, fb),
                            "-f", "null", "-"])
                    m = re.search(r"All:([0-9.]+)", r.stderr)
                    ssim = float(m.group(1)) if m else None
            v = verdict(tx, rx)
            rec.update({
                "produced_kbit_s": tx["produced_kbit_s"], "sent_kbit_s": tx["sent_kbit_s"],
                "wire_kbit_s": tx["wire_kbit_s"], "encoded_fps": tx["encoded_fps"],
                "frames_encoded": tx["frames_encoded"], "rx_frames": rx["rx_frames"] if rx else None,
                "messages": tx["messages"], "msg_missing": rx["missing"] if rx else None,
                "msg_drop_pct": rx["drop_pct"] if rx else None,
                "lag_max_s": tx["lag_max_s"], "lag_mean_s": tx["lag_mean_s"],
                "lag_end_s": tx["lag_at_capture_end_s"], "unsent_bytes": tx["unsent_bytes"],
                "ssim": ssim, "verdict": v,
            })
            # Cut-sheet tile: frame at ~150 s, scaled to the common tile size, labelled.
            if rx:
                l1 = "%s at %g fps   %s" % (tx["res"], fps, v)
                l2 = "%.0f kbit per s   SSIM %s   lag max %.1f s" % (
                    tx["produced_kbit_s"], ("%.3f" % ssim) if ssim is not None else "n.a.", tx["lag_max_s"])
                vf = ("select=eq(n\\,%d),scale=%d:%d:force_original_aspect_ratio=decrease,"
                      "pad=%d:%d:(ow-iw)/2:%d:black,"
                      "drawtext=fontfile=%s:text='%s':x=6:y=4:fontsize=17:fontcolor=white,"
                      "drawtext=fontfile=%s:text='%s':x=6:y=24:fontsize=14:fontcolor=0xcccccc"
                      % (int(150 * fps), TILE_W, TILE_H, TILE_W, TILE_H + LABEL_H, LABEL_H, FONT, l1, FONT, l2))
                sh(["ffmpeg", "-loglevel", "error", "-y", "-r", str(fps), "-i", h264, "-vf", vf,
                    "-frames:v", "1", os.path.join(out, "tiles", "cell_%d.png" % run)])
        else:
            rec["verdict"] = "FAIL"
        table.append(rec)

    cols = ["run", "res", "fps", "verdict", "produced_kbit_s", "sent_kbit_s", "encoded_fps", "frames_encoded",
            "rx_frames", "messages", "msg_missing", "msg_drop_pct", "lag_max_s", "lag_mean_s", "lag_end_s",
            "unsent_bytes", "ssim", "wire_kbit_s", "status"]
    with open(os.path.join(out, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(table)
    md = ["| Resolution | fps asked | fps encoded | Video kbit/s | Msg drop % | Frames received | Lag max s | Unsent bytes | SSIM | Verdict |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in table:
        if "produced_kbit_s" in r:
            md.append("| %s | %g | %s | %s | %s | %s / %s | %s | %s | %s | %s |" % (
                r["res"], r["fps"], r["encoded_fps"], r["produced_kbit_s"], r["msg_drop_pct"],
                r["rx_frames"], r["frames_encoded"], r["lag_max_s"], r["unsent_bytes"],
                ("%.3f" % r["ssim"]) if r["ssim"] is not None else "n.a.", r["verdict"]))
        else:
            md.append("| %s | %s | - | - | - | - | - | - | - | FAIL (%s) |" % (r["res"], r["fps"], r["status"]))
    open(os.path.join(out, "results.md"), "w").write("\n".join(md) + "\n")
    print("\n".join(md))

    # Cut sheet: one row per resolution, columns = fps 2/5/10/15/30 (blank where not run).
    blank = os.path.join(out, "tiles", "blank.png")
    sh(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
        "color=c=0x202020:s=%dx%d" % (TILE_W, TILE_H + LABEL_H), "-frames:v", "1", blank])
    order, n = [], 0
    for res in ["320x240", "416x240", "640x360", "848x480", "1280x720", "1920x1080"]:
        for fps in (2, 5, 10, 15, 30):
            hit = [r for r in table if r["res"] == res and float(r["fps"]) == fps]
            p = os.path.join(out, "tiles", "cell_%d.png" % hit[0]["run"]) if hit else blank
            order.append(p if os.path.exists(p) else blank)
    for p in order:
        dst = os.path.join(out, "tiles", "seq_%03d.png" % n)
        if os.path.lexists(dst):
            os.remove(dst)
        os.symlink(p, dst)
        n += 1
    title = "%s   tiles scaled to %dx%d for display (not 1 to 1)" % (a.title, TILE_W, TILE_H)
    sh(["ffmpeg", "-loglevel", "error", "-y", "-framerate", "1", "-i", os.path.join(out, "tiles", "seq_%03d.png"),
        "-vf", "tile=5x6,pad=iw:ih+40:0:40:black,drawtext=fontfile=%s:text='%s':x=10:y=10:fontsize=20:fontcolor=white" % (FONT, title),
        "-frames:v", "1", os.path.join(out, "cutsheet.png")], check=True)
    print("[score] wrote", os.path.join(out, "results.csv"), "results.md", "cutsheet.png")


if __name__ == "__main__":
    main()
