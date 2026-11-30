#!/usr/bin/env bash
# Run the backend, Celery worker and frontend in the background with file logs.
#
#   scripts/local-stack.sh start|stop|restart|status|rotate|clean
#
# Logs go to backend/logs/<service>.log. `rotate` moves a log larger than LOG_MAX_MB into
# backend/logs/archive/ (gzip, then truncates it in place; services append, so they keep
# writing); `start` archives the previous run's logs. `clean` deletes archives older than
# LOG_RETENTION_DAYS; run it by hand.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/backend/logs"
ARCHIVE="$LOG_DIR/archive"
RUN="$LOG_DIR/run"
LOG_MAX_MB="${LOG_MAX_MB:-10}"
LOG_RETENTION_DAYS="${LOG_RETENTION_DAYS:-14}"
PYTHON="${BACKEND_PYTHON:-}"
SERVICES=(backend worker frontend)

command_for() {
  case "$1" in
    backend) echo "cd '$ROOT/backend' && exec '$PYTHON' -m kira.main" ;;
    worker) echo "cd '$ROOT/backend' && exec '$PYTHON' -m celery -A kira.worker.celery_app worker --loglevel=info --pool=solo" ;;
    frontend) echo "cd '$ROOT/frontend' && exec npm run dev" ;;
  esac
}

running() { [[ -f "$RUN/$1.pid" ]] && kill -0 "$(cat "$RUN/$1.pid")" 2>/dev/null; }

rotate() {
  mkdir -p "$ARCHIVE"
  local service file size
  for service in "${SERVICES[@]}"; do # kira.log is rotated by loguru itself
    file="$LOG_DIR/$service.log"
    [[ -f "$file" ]] || continue
    size=$(($(wc -c <"$file") / 1024 / 1024))
    if ((size >= LOG_MAX_MB)) || [[ "${1:-}" == "--all" && -s "$file" ]]; then
      gzip -c "$file" >"$ARCHIVE/$service-$(date +%Y%m%d-%H%M%S).log.gz"
      : >"$file"
    fi
  done
}

clean() {
  # Our archives plus the zips loguru rotates out of kira.log.
  find "$ARCHIVE" "$LOG_DIR" -maxdepth 1 -type f \( -name "*.gz" -o -name "*.zip" \) \
    -mtime +"$LOG_RETENTION_DAYS" -print -delete 2>/dev/null || true
}

start() {
  [[ -x "$PYTHON" ]] || { echo "set BACKEND_PYTHON to the backend venv python (make start does)" >&2; exit 1; }
  mkdir -p "$RUN"
  rotate --all
  set -m # each service gets its own process group, so stop also ends its children
  local service
  for service in "${SERVICES[@]}"; do
    if running "$service"; then
      echo "$service already running (pid $(cat "$RUN/$service.pid"))"
      continue
    fi
    nohup bash -c "$(command_for "$service")" >>"$LOG_DIR/$service.log" 2>&1 &
    echo $! >"$RUN/$service.pid"
    echo "$service started (pid $!), log: backend/logs/$service.log"
  done
}

stop() {
  local service pid
  for service in "${SERVICES[@]}"; do
    if running "$service"; then
      pid=$(cat "$RUN/$service.pid")
      kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid"
      for _ in {1..20}; do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
      kill -KILL -- "-$pid" 2>/dev/null || true
      echo "$service stopped"
    fi
    rm -f "$RUN/$service.pid"
  done
}

status() {
  local service
  for service in "${SERVICES[@]}"; do
    if running "$service"; then
      echo "$service: running (pid $(cat "$RUN/$service.pid"))"
    else
      echo "$service: stopped"
    fi
  done
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  restart) stop && start ;;
  status) status ;;
  rotate) rotate ;;
  clean) clean ;;
  *) echo "usage: $0 start|stop|restart|status|rotate|clean" >&2; exit 2 ;;
esac
