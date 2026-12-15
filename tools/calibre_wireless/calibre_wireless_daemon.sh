#!/bin/sh
##
# Calibre 무선 연결 클라이언트 데몬 (킨들 쪽) — ⚠ 미사용(2026-12-14): 문서 트리거(calibre-connect)로 대체됨.
#   부팅 상시 탐색으로 바꾸고 싶을 때만 emergency.sh 에 이 스크립트를 등록한다.
#
# - 이벤트가 오면 Calibre "무선 기기 연결" 서버를 한 번 찾고, 있으면 연결이 끝날 때까지 붙어 있는다
#   (Calibre가 연결을 끊거나, 기기가 잠들면 소켓이 끊겨 클라이언트가 종료된다)
# - 트리거 이벤트는 사용자 결정 사항이다 (CALIBRE_WIRELESS_PLAN.md §4). 아래 EVENTS 를 바꾸면 된다.
#   기본값은 ksdk_sync_daemon.sh 와 같은 WiFi 연결 / 화면 해제 / 30분 타임아웃
# - 비활성화: /mnt/us/kingul/calibre/disabled 파일 생성 (전체 중단은 emergency.sh 삭제 — 기존 규칙)
##

PIDFILE="/var/run/calibre_wireless_daemon.pid"
BASE_DIR="/mnt/us/kingul"
CW_DIR="$BASE_DIR/calibre"
PY_BIN="$BASE_DIR/py3_slim/bin/python3.12"
CLIENT="$CW_DIR/calibre_wireless.py"
CONF="$CW_DIR/calibre_wireless.conf"
LOG_FILE="$CW_DIR/calibre.log"
EVENTS="cmConnected,outOfScreenSaver"
TIMEOUT_S=1800

if [ -f "$PIDFILE" ]; then
  OLDPID=$(cat "$PIDFILE" 2>/dev/null || true)
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then
    exit 0
  fi
fi
echo $$ > "$PIDFILE"

printf '[%s] calibre_wireless_daemon started (pid=%s)\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$$" >> "$LOG_FILE"

run_once() {
  [ -f "$CW_DIR/disabled" ] && return 0
  [ -f "$CONF" ] || return 0
  "$PY_BIN" "$CLIENT" --conf "$CONF" --log "$LOG_FILE" >/dev/null 2>&1 || true
}

# 부팅 직후 WiFi 안정화 대기 후 1회 시도
sleep 20
run_once

while true; do
  printf 'com.lab126.wifid\ncom.lab126.powerd\n' | \
    lipc-wait-event -l -s "$TIMEOUT_S" "$EVENTS" >/dev/null 2>&1 || true
  sleep 3
  run_once
done
