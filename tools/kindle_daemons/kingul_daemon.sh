#!/bin/sh
##
# kingul 자동 유지 데몬 (Kindle 5.19.6 / Véra)
#
# - 부팅/재실행 시 /var/local/system/keyboard.conf 에 Korean 항목 보장
# - kingul 이 X11 BadWindow 등으로 죽어도 1초 내 자동 재시작 (respawn)
# - 중복 실행 방지 (PID 파일 체크)
##

PIDFILE="/var/run/kingul_daemon.pid"
KINGUL_DIR="/mnt/us/kingul"
KINGUL_BIN="$KINGUL_DIR/bin/kingul"
LOGFILE="$KINGUL_DIR/daemon.log"

log_msg() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOGFILE"
  # 로그 비대화 방지 (최근 200줄 유지)
  if [ -f "$LOGFILE" ]; then
    lines=$(wc -l < "$LOGFILE" 2>/dev/null || echo 0)
    if [ "$lines" -gt 300 ]; then
      tail -n 200 "$LOGFILE" > "${LOGFILE}.tmp" && mv "${LOGFILE}.tmp" "$LOGFILE"
    fi
  fi
}

# 중복 실행 방지
if [ -f "$PIDFILE" ]; then
  OLDPID=$(cat "$PIDFILE" 2>/dev/null || true)
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then
    exit 0
  fi
fi
echo $$ > "$PIDFILE"

ensure_korean_keyboard() {
  KBD_CONF="/var/local/system/keyboard.conf"
  if [ -f "$KBD_CONF" ] && ! grep -q '"Korean"' "$KBD_CONF" 2>/dev/null; then
    # zh_CN 앞에 ko 항목 삽입 (JSON 문법 유지)
    sed 's/"id":[[:space:]]*"zh_CN"/"id": "ko", "name": "Korean" }, { "id": "zh_CN"/' "$KBD_CONF" > /tmp/keyboard.conf.new 2>/dev/null
    if grep -q '"Korean"' /tmp/keyboard.conf.new 2>/dev/null; then
      cp /tmp/keyboard.conf.new "$KBD_CONF" 2>/dev/null && log_msg "Patched Korean into keyboard.conf"
    fi
    rm -f /tmp/keyboard.conf.new
  fi

  CUR_LANGS=$(lipc-get-prop com.lab126.keyboard languages 2>/dev/null || true)
  case ":$CUR_LANGS:" in
    *:ko:*) ;;
    *)
      if [ -n "$CUR_LANGS" ]; then
        lipc-set-prop com.lab126.keyboard languages "${CUR_LANGS}:ko" 2>/dev/null \
          && log_msg "Added ko to lipc keyboard languages (${CUR_LANGS}:ko)"
      fi
      ;;
  esac
}

log_msg "kingul_daemon started (pid=$$)"

# X11 소켓 준비 대기 (부팅 직후)
wait_cnt=0
while [ ! -S /tmp/.X11-unix/X0 ] && [ "$wait_cnt" -lt 60 ]; do
  sleep 1
  wait_cnt=$((wait_cnt + 1))
done

ensure_korean_keyboard

# 기존에 떠 있던 단독 kingul 정리 후 감시 루프에서 직접 관리
killall kingul 2>/dev/null || true
sleep 1

while true; do
  if [ ! -x "$KINGUL_BIN" ]; then
    log_msg "ERROR: $KINGUL_BIN not executable; retrying in 10s"
    sleep 10
    continue
  fi

  if [ ! -S /tmp/.X11-unix/X0 ]; then
    sleep 2
    continue
  fi

  # 설정이 초기화됐으면 복구
  ensure_korean_keyboard

  # 디버그 파일 존재 시 디버그 로그 출력
  if [ -f "$KINGUL_DIR/DEBUG" ]; then
    DISPLAY=:0.0 "$KINGUL_BIN" -d -l "$KINGUL_DIR/kingul.log" >/dev/null 2>&1
  else
    DISPLAY=:0.0 "$KINGUL_BIN" >/dev/null 2>&1
  fi
  rc=$?
  log_msg "kingul exited (rc=$rc); restarting in 1s"
  sleep 1
done
