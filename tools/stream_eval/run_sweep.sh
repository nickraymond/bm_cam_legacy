#!/bin/bash
# run_sweep.sh - drive tx_bench.py on the camera Pi and rx_score.py on the
# topside Pi for a list of "run:size:count:gap" cases; append one JSON line
# per case (sender + receiver summaries merged) to <outdir>/results.jsonl.
#
# Usage:   run_sweep.sh <outdir> <run:size:count:gap> [more cases...]
# Example: run_sweep.sh ~/NereusData/bm_cam_legacy/2026-11-30_bus_stream_eval/link_sweep 1:300:480:0
# Assumes: CAM=pi@bmcam000 (sender), TOP=pi@nereus000 (Spotter console monitor
#          logging to ~/spotter_logs/$SPOT/console_YYYYMMDD.log), scripts
#          already copied to ~/streameval/ on both hosts.
# Fails loudly: a case whose sender or scorer errors is written as an error row.
set -u
OUT="${1:?outdir}"; shift
CAM="${CAM:-pi@bmcam000}"; TOP="${TOP:-pi@nereus000}"; SPOT="${SPOT:-SPOT-33507C}"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10"
mkdir -p "$OUT"
LOGCMD="ls -t ~/spotter_logs/$SPOT/console_*.log | head -1"
for c in "$@"; do
  IFS=: read -r RUN SIZE COUNT GAP <<< "$c"
  LOG=$($SSH "$TOP" "$LOGCMD" < /dev/null)
  N=$($SSH "$TOP" "wc -l < $LOG" < /dev/null)
  echo "[sweep] run=$RUN size=$SIZE count=$COUNT gap=$GAP log=$LOG from-line=$N"
  TX=$($SSH "$CAM" "python3 ~/streameval/tx_bench.py --run $RUN --size $SIZE --count $COUNT --gap $GAP" < /dev/null 2>&1 | tail -1)
  sleep 4   # let the last lines reach the console log
  RX=$($SSH "$TOP" "python3 ~/streameval/rx_score.py --log $LOG --from-line $N --run $RUN --expect $COUNT" < /dev/null 2>&1 | tail -1)
  echo "  tx: $TX"; echo "  rx: $RX"
  echo "{\"case\":\"$c\",\"utc\":\"$(date -u +%FT%TZ)\",\"tx\":${TX:-null},\"rx\":${RX:-null}}" >> "$OUT/results.jsonl"
done
echo "[sweep] wrote $OUT/results.jsonl ($(wc -l < "$OUT/results.jsonl") rows)"
