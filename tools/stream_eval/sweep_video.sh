#!/bin/bash
# sweep_video.sh - resolution x frame-rate sweep of live video over the bus.
#
# Purpose:  run tx_video.py once per (resolution, fps) cell, 300 s each, at one
#           fixed encoder bitrate target, and append each cell's sender summary
#           to <dir>/tx_results.jsonl. Receiver-side scoring is done afterwards
#           from the Spotter console log (rx_extract.py), so nothing has to be
#           running topside except the console monitor.
# Runs on:  the camera Pi (bmcam000), as ~/streameval/sweep_video.sh
# Resumable: the Spotter can reset itself and cut bus power mid-run (seen
#           2026-11-30 12:18 PM Pacific). The script installs an @reboot cron
#           line for itself, skips cells that already have a result, retries an
#           interrupted cell once, and removes the cron line when done.
# Outputs:  <dir>/tx_results.jsonl, started.txt (one line per attempt, with
#           uptime, so power cuts are visible), driver.log, run_<id>.err, DONE
# Example:  nohup ~/streameval/sweep_video.sh >> ~/streameval/sweep1/driver.log 2>&1 &
# Known limits: a cell interrupted twice is recorded as INTERRUPTED and skipped.
set -u
D="${SWEEP_DIR:-$HOME/streameval/sweep1}"; mkdir -p "$D"
SECS="${SWEEP_SECS:-300}"; BITRATE="${SWEEP_BITRATE:-40000}"; ROT="${SWEEP_ROT:-0}"
ENC="${SWEEP_ENCODER:-x264}"   # x264 = software, strict rate cap; hw = Pi hardware encoder
REF="${SWEEP_REF:-0}"   # 1 = also record a 3 s high-bitrate reference per cell (still scenes only)
SELF="$HOME/streameval/sweep_video.sh"
exec 9> "$D/.lock"; flock -n 9 || { echo "[sweep] already running"; exit 0; }
log() { echo "$(date -u +%FT%TZ) [sweep] $*"; }

# run id : width : height : fps
CELLS="
100:320:240:5   101:320:240:10   102:320:240:15   103:320:240:30
104:416:240:5   105:416:240:10   106:416:240:15   107:416:240:30
108:640:360:5   109:640:360:10   110:640:360:15   111:640:360:30
112:848:480:5   113:848:480:10   114:848:480:15   115:848:480:30
116:1280:720:2  117:1280:720:5   118:1280:720:10  119:1280:720:15  120:1280:720:30
121:1920:1080:2 122:1920:1080:5  123:1920:1080:10 124:1920:1080:15 125:1920:1080:30
"

# Survive a bus power cut: come back at boot until DONE.
if ! crontab -l 2>/dev/null | grep -q "sweep_video.sh"; then
  # The settings ride along in the cron line so a resume uses the same ones.
  (crontab -l 2>/dev/null; echo "@reboot SWEEP_DIR=$D SWEEP_SECS=$SECS SWEEP_BITRATE=$BITRATE SWEEP_ROT=$ROT SWEEP_REF=$REF SWEEP_ENCODER=$ENC $SELF >> $D/driver.log 2>&1") | crontab -
  log "installed @reboot resume line"
fi

# After a power cut the Spotter needs about 5 min before it prints again
# (reset 20:18:48Z -> banner 20:23:55Z on 2026-11-30). Wait for 7 min of uptime.
UP=$(cut -d. -f1 /proc/uptime)
if [ "$UP" -lt 420 ] && [ -s "$D/started.txt" ]; then
  log "resumed after a reboot (uptime ${UP}s); waiting $((420 - UP))s for the Spotter"
  sleep $((420 - UP))
fi
/usr/sbin/iw dev wlan0 get power_save 2>/dev/null | sed "s/^/$(date -u +%FT%TZ) [sweep] wifi /"

for c in $CELLS; do
  IFS=: read -r RUN W H FPS <<< "$c"
  grep -q "\"run\": $RUN," "$D/tx_results.jsonl" 2>/dev/null && continue
  TRIES=$(grep -c "^$RUN " "$D/started.txt" 2>/dev/null); TRIES=${TRIES:-0}
  if [ "$TRIES" -ge 2 ]; then
    echo "{\"run\": $RUN, \"res\": \"${W}x${H}\", \"fps\": $FPS, \"status\": \"INTERRUPTED\", \"attempts\": $TRIES}" >> "$D/tx_results.jsonl"; sync
    log "run $RUN interrupted $TRIES times; skipped"; continue
  fi
  echo "$RUN $(date -u +%FT%TZ) uptime=$(cut -d. -f1 /proc/uptime)s ${W}x${H}@${FPS}" >> "$D/started.txt"; sync
  log "run $RUN ${W}x${H} @ ${FPS} fps, ${SECS}s, target ${BITRATE} bit/s"
  # Quality reference: 3 s of the same geometry at 6 Mbit/s, kept on the Pi.
  # The scorer compares the streamed picture against this (valid for a still scene).
  [ "$REF" = 1 ] && { rpicam-vid -n -t 3000 --width "$W" --height "$H" --framerate "$FPS" --bitrate 6000000 \
      --codec h264 --inline --rotation "$ROT" -o "$D/ref_$RUN.h264" > /dev/null 2>&1 \
      || log "run $RUN reference capture failed (continuing)"; }
  OUT=$(python3 "$HOME/streameval/tx_video.py" --run "$RUN" --seconds "$SECS" --width "$W" --height "$H" \
        --fps "$FPS" --bitrate "$BITRATE" --rotation "$ROT" --encoder "$ENC" 2> "$D/run_$RUN.err" | tail -1)
  case "$OUT" in
    "{"*) echo "$OUT" >> "$D/tx_results.jsonl" ;;
    *)    echo "{\"run\": $RUN, \"res\": \"${W}x${H}\", \"fps\": $FPS, \"status\": \"SENDER_ERROR\", \"detail\": \"see run_$RUN.err\"}" >> "$D/tx_results.jsonl" ;;
  esac
  sync
  log "run $RUN done: $(echo "$OUT" | cut -c1-200)"
  # CPU heat matters for the software encoder: keep temperature and throttle flags per cell.
  echo "$RUN $(date -u +%FT%TZ) $(vcgencmd measure_temp 2>/dev/null) $(vcgencmd get_throttled 2>/dev/null) load=$(cut -d" " -f1 /proc/loadavg)" >> "$D/thermal.txt"
  sleep 5
done

crontab -l 2>/dev/null | grep -v "sweep_video.sh" | crontab -
date -u +%FT%TZ > "$D/DONE"; sync
log "sweep complete; @reboot line removed"
