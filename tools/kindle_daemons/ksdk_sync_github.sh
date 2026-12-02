#!/bin/sh
##
# KSDK + KFX 온디바이스 본문 포함 TSV → Private GitHub Repo 자동 업로드
#
# - 킨들 내장 /var/local/cc.db + /mnt/us/documents/*.kfx + 포터블 Python 3.12 + kfxlib 로
#   제목·저자·페이지·KL·챕터·하이라이트 본문·메모까지 완전한 clippings_full.tsv 생성
# - 책당 최초 1회만 KFX 파싱해 /mnt/us/kingul/text_cache/<ASIN>.json.gz 에 캐싱 (~250KB)
# - SHA-256 해시로 변경분만 업로드 (변경 없으면 네트워크 0)
# - 폴백: 포터블 Python 이 없으면 기존 sqlite3 좌표 전용 ksdk_extract.sh 사용
#
# 사용법:
#   ksdk_sync_github.sh [--force]
##

set -u

BASE_DIR="/mnt/us/kingul"
CONF_FILE="$BASE_DIR/github_sync.conf"
PY_BIN="$BASE_DIR/py3_slim/bin/python3.12"
FULL_PY="$BASE_DIR/ksdk_extract_full.py"
EXTRACT_SH="$BASE_DIR/ksdk_extract.sh"
LOG_FILE="$BASE_DIR/sync.log"
STATE_SHA="$BASE_DIR/.last_tsv_sha256"
STATE_TS="$BASE_DIR/.last_sync_ts"
LOCK_FILE="/tmp/ksdk_sync.lock"

FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

log_msg() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOG_FILE"
  if [ -f "$LOG_FILE" ]; then
    lines=$(wc -l < "$LOG_FILE" 2>/dev/null || echo 0)
    if [ "$lines" -gt 300 ]; then
      tail -n 200 "$LOG_FILE" > "${LOG_FILE}.tmp" && mv "${LOG_FILE}.tmp" "$LOG_FILE"
    fi
  fi
}

# 동시 실행 방지
if [ -f "$LOCK_FILE" ]; then
  lpid=$(cat "$LOCK_FILE" 2>/dev/null || true)
  if [ -n "$lpid" ] && kill -0 "$lpid" 2>/dev/null; then
    exit 0
  fi
  rm -f "$LOCK_FILE"
fi
echo $$ > "$LOCK_FILE"
trap 'rm -f "$LOCK_FILE" /tmp/ksdk_sync.tsv /tmp/gh_payload.json /tmp/gh_resp.json' EXIT

if [ ! -f "$CONF_FILE" ]; then
  exit 0
fi

# 설정 로드
GITHUB_OWNER=""
GITHUB_REPO=""
GITHUB_BRANCH="main"
GITHUB_PATH="clippings_full.tsv"
GITHUB_TOKEN=""
MIN_INTERVAL_SEC=300
MAX_NEW_BOOKS=5
. "$CONF_FILE"

if [ -z "$GITHUB_OWNER" ] || [ -z "$GITHUB_REPO" ] || [ -z "$GITHUB_TOKEN" ]; then
  [ "$FORCE" -eq 1 ] && log_msg "SKIP: github_sync.conf 미설정 (OWNER/REPO/TOKEN 필요)"
  exit 0
fi

# WiFi 연결 확인
WIFI_STATE=$(lipc-get-prop com.lab126.wifid cmState 2>/dev/null || true)
if [ "$WIFI_STATE" != "CONNECTED" ]; then
  [ "$FORCE" -eq 1 ] && log_msg "SKIP: WiFi 미연결 (state=$WIFI_STATE)"
  exit 0
fi

# 최소 간격 확인 (--force 가 아닐 때)
NOW_TS=$(date +%s)
if [ "$FORCE" -eq 0 ] && [ -f "$STATE_TS" ]; then
  LAST_TS=$(cat "$STATE_TS" 2>/dev/null || echo 0)
  DIFF=$((NOW_TS - LAST_TS))
  if [ "$DIFF" -lt "$MIN_INTERVAL_SEC" ]; then
    exit 0
  fi
fi

# DB 경로 탐색
DB=$(ls /mnt/us/system/ksdk/.annotations/amzn1.account.*/ksdk_annotation_v1.db 2>/dev/null | head -n 1)
if [ -z "$DB" ] || [ ! -f "$DB" ]; then
  log_msg "ERROR: ksdk_annotation_v1.db 없음"
  exit 1
fi

# TSV 추출 (포터블 Python3 + kfxlib 우선, 없으면 sqlite3 폴백)
EXTRACT_INFO=""
if [ -x "$PY_BIN" ] && [ -f "$FULL_PY" ]; then
  LIMIT="$MAX_NEW_BOOKS"
  [ "$FORCE" -eq 1 ] && LIMIT=0
  EXTRACT_INFO=$(nice -n 19 "$PY_BIN" "$FULL_PY" \
    --db "$DB" \
    --cc-db /var/local/cc.db \
    --docs /mnt/us/documents \
    --cache "$BASE_DIR/text_cache" \
    --index "$BASE_DIR/kfx_index.json" \
    --out /tmp/ksdk_sync.tsv \
    --max-new "$LIMIT" 2>> "$LOG_FILE")
  if [ $? -ne 0 ] || [ ! -f /tmp/ksdk_sync.tsv ]; then
    log_msg "ERROR: ksdk_extract_full.py 실패"
    exit 1
  fi
else
  if ! SQLITE_BIN=/usr/bin/sqlite3 sh "$EXTRACT_SH" "$DB" > /tmp/ksdk_sync.tsv 2>> "$LOG_FILE"; then
    log_msg "ERROR: ksdk_extract.sh 실패"
    exit 1
  fi
fi

LINES=$(wc -l < /tmp/ksdk_sync.tsv 2>/dev/null || echo 0)
BYTES=$(wc -c < /tmp/ksdk_sync.tsv 2>/dev/null || echo 0)
if [ "$LINES" -lt 10 ]; then
  log_msg "ERROR: TSV 행 수 비정상 ($LINES lines) — 업로드 중단"
  exit 1
fi

# 변경 감지 (SHA-256 — 킨들에서 awk 세그폴트 회피를 위해 cut 사용)
NEW_SHA=$(sha256sum /tmp/ksdk_sync.tsv | cut -d' ' -f1)
OLD_SHA=$(cat "$STATE_SHA" 2>/dev/null || true)
if [ "$FORCE" -eq 0 ] && [ "$NEW_SHA" = "$OLD_SHA" ]; then
  echo "$NOW_TS" > "$STATE_TS"
  exit 0
fi

API_URL="https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/contents/${GITHUB_PATH}"

# 1) 기존 파일 SHA 조회 (업데이트 시 필수)
HTTP_GET=$(curl -sS --max-time 20 -o /tmp/gh_resp.json -w '%{http_code}' \
  -H "Authorization: Bearer ${GITHUB_TOKEN}" \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  "${API_URL}?ref=${GITHUB_BRANCH}" 2>> "$LOG_FILE") || HTTP_GET="000"

FILE_SHA=""
if [ "$HTTP_GET" = "200" ]; then
  FILE_SHA=$(grep -o '"sha"[[:space:]]*:[[:space:]]*"[0-9a-f]\{40\}"' /tmp/gh_resp.json | head -n 1 | sed 's/.*"sha"[[:space:]]*:[[:space:]]*"\([0-9a-f]\{40\}\)".*/\1/')
elif [ "$HTTP_GET" != "404" ]; then
  log_msg "ERROR: GitHub GET 실패 (HTTP $HTTP_GET)"
  exit 1
fi

# 2) JSON 페이로드 스트리밍 생성 (커맨드라인 길이 제한 회피)
COMMIT_MSG="kindle sync: $(date '+%Y-%m-%d %H:%M:%S') (${LINES} lines, ${BYTES}B)"
{
  printf '{"message":"%s","branch":"%s",' "$COMMIT_MSG" "$GITHUB_BRANCH"
  if [ -n "$FILE_SHA" ]; then
    printf '"sha":"%s",' "$FILE_SHA"
  fi
  printf '"content":"'
  base64 /tmp/ksdk_sync.tsv | tr -d '\r\n'
  printf '"}\n'
} > /tmp/gh_payload.json

# 3) GitHub Contents API PUT 업로드
HTTP_PUT=$(curl -sS --max-time 90 -o /tmp/gh_resp.json -w '%{http_code}' \
  -X PUT \
  -H "Authorization: Bearer ${GITHUB_TOKEN}" \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  -H "Content-Type: application/json" \
  --data-binary @/tmp/gh_payload.json \
  "$API_URL" 2>> "$LOG_FILE") || HTTP_PUT="000"

if [ "$HTTP_PUT" = "200" ] || [ "$HTTP_PUT" = "201" ]; then
  echo "$NEW_SHA" > "$STATE_SHA"
  echo "$NOW_TS" > "$STATE_TS"
  SHORT_SHA=$(printf '%s' "$NEW_SHA" | cut -c1-12)
  log_msg "OK: GitHub 업로드 완료 (HTTP $HTTP_PUT, ${LINES} lines, ${BYTES}B, sha256=${SHORT_SHA}) ${EXTRACT_INFO}"
else
  ERR_SNIP=$(head -c 200 /tmp/gh_resp.json 2>/dev/null | tr '\r\n' ' ')
  log_msg "ERROR: GitHub PUT 실패 (HTTP $HTTP_PUT) $ERR_SNIP"
  exit 1
fi
