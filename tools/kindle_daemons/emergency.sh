#!/bin/sh
##
# /mnt/us/emergency.sh — Véra 탈옥(/etc/upstart/kmc.conf)이 부팅 시 framework_ready 에서 자동 실행
#
# 주의: 이 스크립트는 반드시 백그라운드로 데몬만 띄우고 즉시 종료(exit 0)해야
#       부팅이 지연되지 않습니다.
##

BASE_DIR="/mnt/us/kingul"

# 1) Kingul 한글 조합 데몬 (자동 부활 watchdog)
if [ -f "$BASE_DIR/kingul_daemon.sh" ]; then
  nohup /bin/sh "$BASE_DIR/kingul_daemon.sh" </dev/null >/dev/null 2>&1 &
fi

# 2) KSDK 클리핑 자동 GitHub 업로드 데몬
if [ -f "$BASE_DIR/ksdk_sync_daemon.sh" ]; then
  nohup /bin/sh "$BASE_DIR/ksdk_sync_daemon.sh" </dev/null >/dev/null 2>&1 &
fi

# 3) 대기 화면(표지) 프런트라이트 1분 유지 데몬 (끄기: $BASE_DIR/coverlight/disabled)
if [ -f "$BASE_DIR/cover_light_daemon.sh" ]; then
  nohup /bin/sh "$BASE_DIR/cover_light_daemon.sh" </dev/null >/dev/null 2>&1 &
fi

# 4) 문서(telnet-15min.txt) 열기로 텔넷 15분 켜기 (끄기: $BASE_DIR/telnettrigger/disabled)
if [ -f "$BASE_DIR/telnet_trigger_daemon.sh" ]; then
  nohup /bin/sh "$BASE_DIR/telnet_trigger_daemon.sh" </dev/null >/dev/null 2>&1 &
fi

exit 0
