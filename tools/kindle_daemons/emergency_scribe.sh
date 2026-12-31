#!/bin/sh
##
# /mnt/us/emergency.sh for the Kindle Scribe (2026-12-30) — run as root at every boot by Véra (kmc.conf).
#
# Scribe gets only: kingul (Korean keyboard) + document triggers (telnet 15 min / Calibre wireless).
# No KSDK auto upload, no cover light (user decision 2026-12-30).
#
# First boot after an MTP deploy: /mnt/us/kingul_bundle.tar is unpacked into /mnt/us (kingul/…),
# trigger-book thumbnails are copied to system/thumbnails, then the tar is renamed *.installed.
# Everything runs in the background so boot is never delayed. Log: /mnt/us/kingul_boot.log
# Kill switch: delete this file and reboot.
##

BASE_DIR="/mnt/us/kingul"
BUNDLE="/mnt/us/kingul_bundle.tar"
LOG="/mnt/us/kingul_boot.log"

(
  log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }
  log "emergency.sh start (uid=$(id -u))"
  if [ -f "$BUNDLE" ]; then
    if tar -xf "$BUNDLE" -C /mnt/us 2>>"$LOG"; then
      mv "$BUNDLE" "$BUNDLE.installed"
      log "bundle extracted"
      if [ -d "$BASE_DIR/thumbnails" ]; then
        cp -f "$BASE_DIR"/thumbnails/*.jpg /mnt/us/system/thumbnails/ 2>>"$LOG" && log "trigger thumbnails copied"
      fi
    else
      log "bundle extract FAILED"
    fi
  fi

  if [ -f "$BASE_DIR/kingul_daemon.sh" ]; then
    nohup /bin/sh "$BASE_DIR/kingul_daemon.sh" </dev/null >/dev/null 2>&1 &
  fi
  if [ -f "$BASE_DIR/telnet_trigger_daemon.sh" ]; then
    nohup /bin/sh "$BASE_DIR/telnet_trigger_daemon.sh" </dev/null >/dev/null 2>&1 &
  fi
  log "daemons launched"
) </dev/null >/dev/null 2>&1 &

exit 0
