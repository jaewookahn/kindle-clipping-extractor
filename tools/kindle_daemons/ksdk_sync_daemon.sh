#!/bin/sh
##
# KSDK 클리핑 자동 업로드 백그라운드 데몬
#
# - lipc-wait-event 로 WiFi 연결 / 화면 잠금·해제를 감지해 변경분만 업로드
# - 깨어있는 동안에는 최대 30분(1800초) 주기로도 확인
# - 깊은 절전(suspend) 중에는 킨들 OS가 프로세스를 자연 정지 → 배터리 소모 최소
##

PIDFILE="/var/run/ksdk_sync_daemon.pid"
BASE_DIR="/mnt/us/kingul"
SYNC_SH="$BASE_DIR/ksdk_sync_github.sh"
LOG_FILE="$BASE_DIR/sync.log"

if [ -f "$PIDFILE" ]; then
  OLDPID=$(cat "$PIDFILE" 2>/dev/null || true)
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then
    exit 0
  fi
fi
echo $$ > "$PIDFILE"

printf '[%s] ksdk_sync_daemon started (pid=%s)\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$$" >> "$LOG_FILE"

# 부팅 직후 WiFi 안정화 대기 후 1회 점검
sleep 15
sh "$SYNC_SH" >/dev/null 2>&1 || true

while true; do
  # WiFi 연결 또는 화면 상태 전환 대기 (최대 1800초 타임아웃)
  printf 'com.lab126.wifid\ncom.lab126.powerd\n' | \
    lipc-wait-event -l -s 1800 cmConnected,goingToScreenSaver,outOfScreenSaver >/dev/null 2>&1 || true

  # WiFi DHCP/라우팅 안정화 대기
  sleep 3
  sh "$SYNC_SH" >/dev/null 2>&1 || true
done
