#!/usr/bin/env python3
"""quality_ladder.py - picture quality vs bitrate for each resolution and frame rate.

Purpose
    Answer "how many kbit/s does a watchable picture need at each setting?"
    without the bus rig. Takes one 1080p30 reference clip recorded from the
    camera, re-encodes it at every (resolution, fps, bitrate) with the SAME
    x264 settings the live bus stream uses (tx_video.py --encoder x264), and
    scores each result against the reference with VMAF (0-100, a standard
    perceptual quality score) after scaling back to 1080p30 as a viewer would
    see it full screen.

Inputs   --ref FILE.h264 (1080p30 raw H.264) --out DIR [--seconds 30]
Outputs  DIR/ladder.csv (res,fps,target_kbit,actual_kbit,vmaf), DIR/ladder.md
         (one table per fps), DIR/cutsheet_<fps>fps.png (same frame, every
         resolution x bitrate), DIR/enc/*.mp4 (the encoded clips)
Assumes  laptop ffmpeg with libx264, libvmaf, drawtext.
Example  python3 quality_ladder.py --ref ref1080_60s.h264 --out ~/NereusData/.../quality_ladder
Limits   offline encode on the laptop, not sent over the bus (the bus carries
         bytes unchanged, so the picture is the encoder's). One clip of one
         scene type (camera filming a TV); VMAF is a guide, not a verdict -
         look at the cut sheet. Small pictures are enlarged on the sheet.
"""
import argparse
import concurrent.futures as cf
import csv
import os
import re
import subprocess

RES = [(416, 240), (640, 360), (848, 480), (1280, 720), (1920, 1080)]
FPS = [10, 15, 30]
KBIT = [55, 110, 200, 400, 800, 1500, 3000]
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def cell(args):
    ref, out, w, h, fps, kb, secs = args
    name = "%dx%d_%dfps_%dk" % (w, h, fps, kb)
    mp4 = os.path.join(out, "enc", name + ".mp4")
    if not os.path.exists(mp4):
        # Same encoder settings as the live stream (tx_video.py, x264 mode).
        run(["ffmpeg", "-loglevel", "error", "-y", "-i", ref, "-t", str(secs),
             "-vf", "fps=%d,scale=%d:%d" % (fps, w, h),
             "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency",
             "-x264-params", "sliced-threads=0:rc-lookahead=0", "-bf", "0",
             "-b:v", "%dk" % kb, "-maxrate", "%dk" % kb, "-bufsize", "%dk" % kb,
             "-g", str(fps * 5), "-keyint_min", str(fps * 5), "-sc_threshold", "0", mp4])
    actual = os.path.getsize(mp4) * 8 / secs / 1000 if os.path.exists(mp4) else 0
    r = run(["ffmpeg", "-hide_banner", "-i", mp4, "-i", ref, "-t", str(secs), "-lavfi",
             "[0:v]fps=30,scale=1920:1080:flags=bicubic,setpts=PTS-STARTPTS[d];"
             "[1:v]setpts=PTS-STARTPTS[r];[d][r]libvmaf=n_threads=3:n_subsample=3:shortest=1",
             "-f", "null", "-"])
    m = re.search(r"VMAF score: ([0-9.]+)", r.stderr)
    vmaf = float(m.group(1)) if m else None
    print("[ladder] %-22s actual %7.1f kbit/s  VMAF %s" % (name, actual, vmaf), flush=True)
    return {"res": "%dx%d" % (w, h), "fps": fps, "target_kbit": kb,
            "actual_kbit": round(actual, 1), "vmaf": vmaf, "file": mp4}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=int, default=30)
    a = ap.parse_args()
    out = os.path.expanduser(a.out)
    os.makedirs(os.path.join(out, "enc"), exist_ok=True)
    os.makedirs(os.path.join(out, "tiles"), exist_ok=True)
    ref = os.path.join(out, "ref_%ds.mp4" % a.seconds)
    if not os.path.exists(ref):
        run(["ffmpeg", "-loglevel", "error", "-y", "-r", "30", "-i", os.path.expanduser(a.ref),
             "-t", str(a.seconds), "-c", "copy", ref])
    jobs = [(ref, out, w, h, f, k, a.seconds) for (w, h) in RES for f in FPS for k in KBIT]
    with cf.ThreadPoolExecutor(3) as ex:
        rows = list(ex.map(cell, jobs))

    with open(os.path.join(out, "ladder.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["res", "fps", "target_kbit", "actual_kbit", "vmaf"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    md = []
    for fps in FPS:
        md += ["", "VMAF at %d fps (rows: resolution, columns: bitrate cap in kbit/s)" % fps, "",
               "| Resolution | " + " | ".join(str(k) for k in KBIT) + " |",
               "|---|" + "---|" * len(KBIT)]
        for (rw, rh) in RES:
            vals = []
            for k in KBIT:
                r = [x for x in rows if x["res"] == "%dx%d" % (rw, rh) and x["fps"] == fps and x["target_kbit"] == k][0]
                vals.append("%.0f" % r["vmaf"] if r["vmaf"] is not None else "n.a.")
            md.append("| %dx%d | " % (rw, rh) + " | ".join(vals) + " |")
    open(os.path.join(out, "ladder.md"), "w").write("\n".join(md) + "\n")
    print("\n".join(md))

    # Cut sheets: the same frame (t = 20 s) for every resolution x bitrate, one sheet per fps.
    for fps in FPS:
        n = 0
        for (rw, rh) in RES:
            for k in KBIT:
                r = [x for x in rows if x["res"] == "%dx%d" % (rw, rh) and x["fps"] == fps and x["target_kbit"] == k][0]
                label = "%dx%d  %dk  VMAF %s" % (rw, rh, k, ("%.0f" % r["vmaf"]) if r["vmaf"] is not None else "n.a.")
                run(["ffmpeg", "-loglevel", "error", "-y", "-ss", "20", "-i", r["file"], "-frames:v", "1", "-vf",
                     "scale=480:270:flags=bicubic,pad=480:300:0:30:black,"
                     "drawtext=fontfile=%s:text='%s':x=6:y=6:fontsize=17:fontcolor=white" % (FONT, label),
                     os.path.join(out, "tiles", "f%d_%03d.png" % (fps, n))])
                n += 1
        title = "Quality ladder  %d fps  x264 stream settings  same frame at 20 s  tiles scaled to 480x270 (not 1 to 1)" % fps
        run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", "1", "-i", os.path.join(out, "tiles", "f%d_%%03d.png" % fps),
             "-vf", "tile=%dx%d,pad=iw:ih+40:0:40:black,drawtext=fontfile=%s:text='%s':x=10:y=10:fontsize=20:fontcolor=white"
             % (len(KBIT), len(RES), FONT, title), "-frames:v", "1", os.path.join(out, "cutsheet_%dfps.png" % fps)])
    print("[ladder] wrote ladder.csv ladder.md cutsheet_*fps.png in", out)


if __name__ == "__main__":
    main()
