#!/bin/sh
##
# 대기 화면(표지) 프런트라이트 유지 데몬 — Kindle Colorsoft
#
# 컬러 표지가 대기 화면에 뜨면 조명이 꺼져 잘 안 보인다. 대기 화면 진입 후 HOLD 초 동안
# 평소 읽을 때의 조명(흰색 bl0 + 노란색 bl1 값 그대로)을 켜 두고, 그 사이 잠들기를 미룬다.
# HOLD 가 지나면 조명을 끄고 평소처럼 잠든다. 그 전에 깨우면 아무것도 하지 않는다(powerd 가 복원).
#
# - 평소 값은 화면을 켤 때마다(outOfScreenSaver 3초 후) 기억한다 → 밝기·색온도 변경을 자동으로 따라감
# - 끄기: /mnt/us/kingul/coverlight/disabled 생성 (전체 중단은 emergency.sh 삭제 — 기존 규칙)
# - HOLD 변경: /mnt/us/kingul/coverlight/hold_seconds 에 숫자
##

PIDFILE="/var/run/cover_light_daemon.pid"
DIR="/mnt/us/kingul/coverlight"
LOG="$DIR/coverlight.log"
B="/sys/class/backlight"
HOLD_DEFAULT=60

mkdir -p "$DIR"
if [ -f "$PIDFILE" ]; then
  OLDPID=$(cat "$PIDFILE" 2>/dev/null || true)
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then
    exit 0
  fi
fi
echo $$ > "$PIDFILE"

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }
hold() { h=$(cat "$DIR/hold_seconds" 2>/dev/null); case "$h" in ''|*[!0-9]*) echo $HOLD_DEFAULT ;; *) echo "$h" ;; esac; }

save_levels() {
  b0=$(cat $B/fp9967-bl0/brightness 2>/dev/null); b1=$(cat $B/fp9967-bl1/brightness 2>/dev/null)
  if [ -n "$b0" ] && [ -n "$b1" ] && [ $((b0 + b1)) -gt 0 ]; then
    echo "$b0 $b1" > "$DIR/levels"
  fi
}

set_levels() { echo "$1" > $B/fp9967-bl0/brightness; echo "$2" > $B/fp9967-bl1/brightness; }

log "started (pid=$$)"
save_levels

while true; do
  ev=$(lipc-wait-event com.lab126.powerd goingToScreenSaver,outOfScreenSaver 2>/dev/null)
  case "$ev" in
    *outOfScreenSaver*)
      sleep 3; save_levels ;;
    *goingToScreenSaver*)
      [ -f "$DIR/disabled" ] && continue
      read L0 L1 < "$DIR/levels" 2>/dev/null || continue
      H=$(hold)
      lipc-set-prop com.lab126.powerd deferSuspend $((H + 5)) 2>/dev/null
      sleep 2                       # let the cover screensaver finish drawing
      set_levels "$L0" "$L1"
      log "cover light on ($L0/$L1) for ${H}s"
      # returns early if the user wakes the device; otherwise times out after H seconds
      w=$(lipc-wait-event -s "$H" com.lab126.powerd outOfScreenSaver 2>/dev/null)
      case "$w" in
        *outOfScreenSaver*) sleep 3; save_levels; log "woken during hold" ;;
        *) set_levels 0 0; log "cover light off" ;;
      esac
      ;;
    *) sleep 5 ;;  # lipc-wait-event failed; avoid a busy loop
  esac
done
