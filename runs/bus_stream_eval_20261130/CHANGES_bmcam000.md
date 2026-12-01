# bmcam000 changes for the bus stream evaluation (2026-11-30, ~11:52 AM Pacific)

Host: pi@bmcam000 (dev camera, not potted). Changed by the stream-eval Claude session on Nick's "Yes, disarm it".

## What was changed
1. Crontab: the `@reboot ... rc_run_capture_cycle.sh` line is commented out with the prefix
   `#DISARMED_20261130_streameval`. Backups: `/home/pi/crontab.bak_20261130_streameval` and
   `/home/pi/BM_Devel_Pi/crontab.bak_20261130_streameval`.
2. `/home/pi/BM_Devel_Pi/camera_schedule.yaml` line 128: `power_halt.enabled: true` -> `false`.
   Backup: `camera_schedule.yaml.bak_20261130_streameval` (same folder).
3. The running cycle was stopped with SIGTERM: wrapper (pid 596), `rc_progressive_jpeg.py --transmit`
   (pid 634) and `rpicam-vid` (pid 1547). The 5-minute 720p recording
   `videos/2026-11-30T19-48-59Z_video_1280x720_15fps.h264.part` is therefore incomplete.

## Verified after the change
- 19:52:30 UTC: Pi up 31 min, `systemctl is-system-running` = running, no capture/halt process left.

## Restore to the armed production state
```bash
ssh pi@bmcam000 'crontab /home/pi/crontab.bak_20261130_streameval && crontab -l'
ssh pi@bmcam000 'cd /home/pi/BM_Devel_Pi && cp -p camera_schedule.yaml.bak_20261130_streameval camera_schedule.yaml && sed -n 127,129p camera_schedule.yaml'
```
After the restore the next boot runs the capture cycle and halts at its end again.

## Not changed
- Ebox / Spotter bus power settings, nereus002, the mote firmware.

## Later the same day
- Wi-Fi power save turned off (Nick, ~12:57 PM Pacific): runtime `iw dev wlan0 set power_save off` plus
  `/etc/NetworkManager/conf.d/99-wifi-powersave-off.conf` (`wifi.powersave = 2`). Not yet verified across a reboot.
- `~/streameval/` holds the test scripts and sweep folders. The sweep's temporary `@reboot` line was removed
  when the sweep finished (crontab checked: 0 lines mention sweep_video.sh).
- Nick, ~4:10 PM Pacific: "Leave it disarmed". The capture cron stays commented out and power_halt stays false.
