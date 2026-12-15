#!/bin/sh
##
# 파일 서버(telnetd/httpd) 시작/중지 — system/ 이 MTP 에 안 보이는 걸
# 우회해서 WiFi 로 언제든 바로 읽는다.
#
# `ksdk_push.sh` 와 마찬가지로 ;log mrpi 자리(/mnt/us/extensions/MRInstaller/
# bin/mrinstaller.sh)를 쓰는 **대안 스크립트**다 — 이 자리엔 둘 중 하나만
# 배치할 수 있다. 이 파일은 2026-09-21 기준 **실기기에 실제로 배치돼
# 검증까지 끝난 버전**이다(KINDLE_ANNOTATION_OUTAGE.md §18). `ksdk_push.sh`
# 는 WiFi 수신기(kindle/wifi.py)로 직접 push 하는 다른 접근이고 기기
# 반영은 보류 상태다 — 둘 다 유지하되 배치 시점엔 하나만 고를 것.
#
# 배치 위치: /mnt/us/extensions/MRInstaller/bin/mrinstaller.sh
# 실행: 기기 홈 화면 검색창에 ;log mrpi (USB 연결 여부와 무관 — 화면에서
#   직접 입력하는 동작이다) → USB 가 꽂혀 있다면 뽑아야 접속됨(USB 연결
#   중엔 wlan0 이 있어도 실제로 안 나감, 실측 확인 — KINDLE_ANNOTATION_
#   OUTAGE.md §18.4)
#
# ⚠️ 예전 버전은 여기서 KSDK 전체를 매번 TSV 로 추출해 MTP 로 받아갔다.
# telnetd 루트 쉘이 생긴 뒤로는 그게 낭비다 — 필요한 since 값을 그때그때
# 맥에서 정해서 ksdk_extract.sh 를 직접 그 자리에서 돌리고 nc 로 결과만
# 받으면 된다(wifi_pull_incremental.py). 그래서 이 스크립트는 서버
# 시작/중지만 한다 — 추출은 안 한다.
#
# ## 서버를 왜 띄우나
#
# tizen-mtp(MTP 담당 프로그램)가 documents/ 만 보여주도록 만들어져 있고
# (/etc/mtp-responder.conf 실측 확인 — 노출 범위를 정하는 설정 자체가 없다,
# 코드에 박혀 있는 것으로 보인다), system/ 은 파일시스템 권한 문제가 아니라
# 이 프로그램의 선택일 뿐이다. 우리가 직접 서버를 띄우면 이 선택을 완전히
# 우회한다 — 그 서버 입장에서는 그냥 파일이다.
#
# busybox 에 httpd 애플릿이 있으면 새 바이너리 없이 명령 한 줄로 뜬다.
#
# ## 보안 — 최소 노출
#
# - **`/mnt/us/system` 만** 내준다. `documents/`(개인 서재)는 이미 MTP 로
#   보이니 굳이 여기서 또 열 필요가 없다 — 그만큼 덜 열어 둔다
# - **wlan0 IP 로만 바인드** (0.0.0.0 아님) — 같은 WiFi 안에서만 닿는다
# - 인증은 없다. 뜬 동안은 같은 LAN 의 다른 기기도 이론적으로 읽을 수
#   있다 — **켜 두는 시간을 최소화하는 게 유일한 방어**다
#
# ## 끄는 법
#
# documents/ksdk_export/stop_httpd 라는 파일을 아무 내용으로나 만들고
# (MTP 로 올리면 됨) 다시 ;log mrpi 를 실행한다. 이 스크립트가 그 파일을
# 보면 서버를 죽이고 파일을 지운다.
##

OUT=/mnt/us/documents/ksdk_export
LOG="$OUT/probe_extract.log"
PIDFILE="$OUT/httpd.pid"
STOPFLAG="$OUT/stop_httpd"

mkdir -p "$OUT" 2>/dev/null
{
  echo "=== $(date) ==="
  echo "id: $(id)"
} > "$LOG" 2>&1

# ── 파일 서버 시작/중지 ─────────────────────────────────────────────────
{
  echo "--- 파일 서버 ---"
  if [ -f "$STOPFLAG" ]; then
    rm -f "$STOPFLAG"
    if [ -f "$PIDFILE" ]; then
      OLDPID=$(cat "$PIDFILE")
      if kill "$OLDPID" 2>/dev/null; then
        echo "중지: pid $OLDPID"
      else
        echo "중지 요청이지만 pid $OLDPID 이미 없음"
      fi
      rm -f "$PIDFILE"
    else
      echo "중지 요청이지만 실행 중인 서버 기록 없음"
    fi
  else
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "이미 실행 중: pid $(cat "$PIDFILE")"
    else
      rm -f "$PIDFILE"

      # 애플릿 하나하나를 직접 찔러본다 — "busybox" 를 인자 없이 부르는
      # 전체 목록 방식이 이 기기에선 안 먹힌다("applet not found" 로 잘못
      # 답한다, 09-19 조사 때도 동일). 개별 호출은 "applet not found" 가
      # 없으면 지원되는 것으로 판정한다(그 애플릿 자신의 사용법·인자 오류
      # 메시지가 나오는 건 지원된다는 뜻).
      # ⚠️ 인자 없이 부르면 데몬류 애플릿(telnetd/ftpd 등)은 곧장 리스닝
      # 모드로 들어가 영영 안 끝날 수 있다(로컬 테스트로 실제 발생 확인 —
      # --help 를 안 쓰면 재현된다). --help 를 쓰면 대부분 즉시 끝나지만,
      # "대부분"이지 보장은 아니다 — 이 기기에서 `;log` 도중 화면이 멎은
      # 전례가 있어(재부팅으로만 복구) **하드 타임아웃을 반드시 둔다.**
      # `timeout` 커맨드 유무에 기대지 않고 직접 감시 프로세스로 kill -9 한다.
      has_applet() {
        command -v busybox >/dev/null 2>&1 || return 1
        tmpout="$OUT/.applet_check_$$"
        ( busybox "$1" --help </dev/null >"$tmpout" 2>&1 ) &
        cpid=$!
        ( sleep 2; kill -9 "$cpid" 2>/dev/null ) &
        wpid=$!
        wait "$cpid" 2>/dev/null
        kill "$wpid" 2>/dev/null
        res=1
        if [ -f "$tmpout" ]; then
          case "$(cat "$tmpout" 2>/dev/null)" in
            *"applet not found"*) res=1 ;;
            *) res=0 ;;
          esac
          rm -f "$tmpout"
        fi
        return $res
      }

      echo "--- busybox 애플릿 개별 확인 ---"
      for a in httpd telnetd ftpd tftpd nc tcpsvd; do
        if has_applet "$a"; then echo "  $a: 있음"; else echo "  $a: 없음"; fi
      done

      WLAN_IP=$(busybox ifconfig wlan0 2>/dev/null | grep -oE 'inet addr:[0-9.]+' | cut -d: -f2)
      if [ -z "$WLAN_IP" ]; then
        WLAN_IP=$(busybox ip -4 addr show wlan0 2>/dev/null | grep -oE 'inet [0-9.]+' | awk '{print $2}')
      fi

      if [ -z "$WLAN_IP" ]; then
        echo "wlan0 IP 를 못 찾음 — 아무것도 시작 안 함"
      elif has_applet httpd; then
        nohup busybox httpd -f -p "$WLAN_IP:8899" -h /mnt/us/system \
          > "$OUT/httpd.out" 2>&1 &
        HPID=$!; echo "$HPID" > "$PIDFILE"; sleep 1
        if kill -0 "$HPID" 2>/dev/null; then
          echo "httpd 시작: http://$WLAN_IP:8899/  pid $HPID"
        else
          echo "httpd 시작 실패:"; cat "$OUT/httpd.out" 2>&1; rm -f "$PIDFILE"
        fi
      elif has_applet telnetd; then
        # -F: 포그라운드 유지(우리가 nohup ...& 로 직접 백그라운드 관리하므로
        # 이 프로세스가 스스로 이중 fork 해서 daemonize 하면 $! 로 잡은 PID 가
        # 죽어버린 좀비가 된다 — kill -0 오탐 방지를 위해 -F 필수).
        # usage 를 실기기에서 실측 확인한 뒤 붙인 플래그(-b ADDR:PORT, -l 쉘).
        nohup busybox telnetd -F -b "$WLAN_IP:2323" -l /bin/sh \
          > "$OUT/telnetd.out" 2>&1 &
        HPID=$!; echo "$HPID" > "$PIDFILE"; sleep 1
        if kill -0 "$HPID" 2>/dev/null; then
          echo "telnetd 시작: telnet $WLAN_IP 2323  pid $HPID  ⚠ 인증 없음, 루트 쉘 전체 노출(system/ 만이 아님) — 다 쓰면 즉시 끌 것"
        else
          echo "telnetd 시작 실패:"; cat "$OUT/telnetd.out" 2>&1; rm -f "$PIDFILE"
        fi
      elif has_applet tcpsvd && has_applet ftpd; then
        # busybox ftpd 자체는 단독 바인드를 지원하지 않는다(usage 실측 확인 —
        # inetd 로만 돌게 설계됨, telnetd 없을 때만 시도하는 검증 안 된 폴백).
        nohup busybox tcpsvd -vE "$WLAN_IP" 21 busybox ftpd -w /mnt/us/system \
          > "$OUT/ftpd.out" 2>&1 &
        HPID=$!; echo "$HPID" > "$PIDFILE"; sleep 1
        if kill -0 "$HPID" 2>/dev/null; then
          echo "ftpd(tcpsvd) 시작: ftp://$WLAN_IP:21/  pid $HPID"
        else
          echo "ftpd(tcpsvd) 시작 실패:"; cat "$OUT/ftpd.out" 2>&1; rm -f "$PIDFILE"
        fi
      else
        echo "httpd/telnetd/ftpd(+tcpsvd) 전부 안 됨 — 자체 정적 바이너리가 필요하다"
      fi
    fi
  fi
} >> "$LOG" 2>&1

# ── Kingul (한글 자판 조합 데몬) ────────────────────────────────────────
# (2026-12-14 저장소 반영) 기기 배치본에만 있던 블록. 상시 감시는 kingul_daemon.sh 가 하고,
# 여기서는 ;log mrpi 때 꺼져 있으면 한 번 더 켠다.
if [ -x /mnt/us/kingul/bin/kingul ]; then
  if ! pidof kingul >/dev/null 2>&1; then
    DISPLAY=:0.0 nohup /mnt/us/kingul/bin/kingul >/dev/null 2>&1 &
    echo "kingul 시작: pid $!" >> "$LOG"
  else
    echo "kingul 이미 실행 중: pid $(pidof kingul)" >> "$LOG"
  fi
fi

ls -la "$OUT" >> "$LOG" 2>&1
# (2026-12-14) 예전엔 여기서 /mnt/us/documents/ksdk_export_done.txt 를 만들어 MTP 로 완료를 확인했지만,
# documents/ 의 .txt 라 킨들 홈에 문서로 떠서 제거했다. 완료 여부는 $LOG 끝줄로 확인한다.
echo "[$(date '+%Y-%m-%d %H:%M:%S')] done" >> "$LOG"
exit 0
