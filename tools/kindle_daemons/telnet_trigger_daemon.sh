#!/bin/sh
##
# 문서 열기 트리거 데몬 (2026-12-14)
#
# 킨들에서 특정 문서를 열면 동작한다. 신호: com.lab126.appmgrd 의 historyChange 이벤트에
# 열린 파일 경로(file:///…)가 실려 온다 (실측).
#
#  telnet-15min.*     → 텔넷(2323, wlan0 IP 바인드)을 15분 연다. 다시 열면 15분 연장. 지나면 닫는다.
#                        이미 2323 이 열려 있으면(;log mrpi 등) 새로 띄우지 않는다.
#                        ⚠ 열려 있는 동안은 인증 없는 루트 셸이 같은 WiFi에 노출된다 — 그래서 시간 제한.
#  calibre-connect.*  → Calibre 무선 클라이언트(/mnt/us/kingul/calibre)를 실행한다.
#                        연결은 Calibre가 끊거나(Eject) 기기가 잠들면 끝난다. 중복 실행은 클라이언트가 막는다.
#
# - 끄기: /mnt/us/kingul/telnettrigger/disabled (두 트리거 모두) — 전체 중단은 emergency.sh 삭제
# - 텔넷 즉시 닫기: date +%s > /var/run/telnet_trigger.deadline
# - 상태(pid·마감)는 /var/run(tmpfs)에 둔다 → 재부팅 때 비워져 PID 재사용으로 엉뚱한 프로세스를 죽일 일이 없다
##

PIDFILE="/var/run/telnet_trigger_daemon.pid"
DIR="/mnt/us/kingul/telnettrigger"
LOG="$DIR/trigger.log"
TRIGGER_TELNET="telnet-15min."      # any extension (.mobi with cover, .txt)
TRIGGER_CALIBRE="calibre-connect."
MINUTES=15
TPID="/var/run/telnet_trigger.telnetd.pid"
DEADLINE="/var/run/telnet_trigger.deadline"
CW_DIR="/mnt/us/kingul/calibre"
PY="/mnt/us/kingul/py3_slim/bin/python3.12"

mkdir -p "$DIR"
if [ -f "$PIDFILE" ]; then
  OLDPID=$(cat "$PIDFILE" 2>/dev/null || true)
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then
    exit 0
  fi
fi
echo $$ > "$PIDFILE"

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }

wlan_ip() {
  ip=$(busybox ifconfig wlan0 2>/dev/null | grep -oE 'inet addr:[0-9.]+' | cut -d: -f2)
  [ -z "$ip" ] && ip=$(busybox ip -4 addr show wlan0 2>/dev/null | grep -oE 'inet [0-9.]+' | awk '{print $2}')
  echo "$ip"
}

# our telnetd = pid in TPID that is alive AND really is telnetd
ours_running() {
  [ -f "$TPID" ] || return 1
  p=$(cat "$TPID" 2>/dev/null)
  [ -n "$p" ] && kill -0 "$p" 2>/dev/null && tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q telnetd
}

start_telnet() {
  ours_running && return 0
  if netstat -ltn 2>/dev/null | grep -q ':2323 '; then
    log "2323 already listening (opened elsewhere) — not starting another"
    return 0
  fi
  ip=$(wlan_ip)
  if [ -z "$ip" ]; then
    log "no wlan0 IP — not starting"
    return 1
  fi
  nohup busybox telnetd -F -b "$ip:2323" -l /bin/sh </dev/null >/dev/null 2>&1 &
  echo $! > "$TPID"
  log "telnetd started on $ip:2323 (pid $!)"
}

stop_telnet() {
  if ours_running; then
    kill "$(cat "$TPID")" 2>/dev/null
    log "telnetd stopped (time limit)"
  fi
  rm -f "$TPID" "$DEADLINE"
}

start_calibre() {
  if [ ! -f "$CW_DIR/calibre_wireless.conf" ] || [ ! -x "$PY" ]; then
    log "calibre client not installed — skipped"
    return 1
  fi
  nohup "$PY" "$CW_DIR/calibre_wireless.py" --conf "$CW_DIR/calibre_wireless.conf" </dev/null >/dev/null 2>&1 &
  log "calibre client launched (pid $!)"
}

log "started (pid=$$)"
# a daemon restart (not a reboot) keeps tracking a telnetd it opened earlier
if ours_running && [ ! -f "$DEADLINE" ]; then
  echo $(( $(date +%s) + MINUTES * 60 )) > "$DEADLINE"
elif ! ours_running; then
  rm -f "$TPID" "$DEADLINE"
fi

while true; do
  # wake on a document open, or every 60s to enforce the telnet time limit
  ev=$(lipc-wait-event -s 60 com.lab126.appmgrd historyChange 2>/dev/null)
  if [ ! -f "$DIR/disabled" ]; then
    case "$ev" in
      *"$TRIGGER_TELNET"*)
        echo $(( $(date +%s) + MINUTES * 60 )) > "$DEADLINE"
        start_telnet
        log "telnet trigger opened — open until $(date -d @"$(cat "$DEADLINE")" '+%H:%M:%S' 2>/dev/null || cat "$DEADLINE")"
        ;;
      *"$TRIGGER_CALIBRE"*)
        start_calibre
        ;;
    esac
  fi
  if [ -f "$DEADLINE" ] && [ "$(date +%s)" -ge "$(cat "$DEADLINE")" ]; then
    stop_telnet
  fi
done
