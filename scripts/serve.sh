#!/usr/bin/env bash
# Start, stop or inspect the QueryWise server.
#
#   ./scripts/serve.sh start     # API + built UI on $PORT (default 12000)
#   ./scripts/serve.sh stop
#   ./scripts/serve.sh restart
#   ./scripts/serve.sh status
#   ./scripts/serve.sh logs
#
# $PROXY_PORT (default 12001) mirrors the same server onto a second preview port when the
# sandbox exposes two. Set PROXY_PORT=0 to skip it.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$ROOT/.run"
PORT="${PORT:-12000}"
PROXY_PORT="${PROXY_PORT:-12001}"
PYTHON="$ROOT/backend/.venv/bin/python"
PID_FILE="$RUN_DIR/api.pid"
PROXY_PID_FILE="$RUN_DIR/proxy.pid"

mkdir -p "$RUN_DIR"

_pids_for() {
  # Match on the command line rather than trusting pid files: a detached server can
  # outlive the shell that started it, and a stale server silently serves old code.
  ps -eo pid,cmd 2>/dev/null | awk -v pattern="$1" 'index($0, pattern) && !/awk/ {print $1}'
}

_kill_pattern() {
  local pattern="$1" pid
  for pid in $(_pids_for "$pattern"); do
    kill "$pid" 2>/dev/null
  done
  for _ in $(seq 1 20); do
    [[ -z "$(_pids_for "$pattern")" ]] && return 0
    sleep 0.25
  done
  for pid in $(_pids_for "$pattern"); do
    kill -9 "$pid" 2>/dev/null
  done
}

_stop_pid_file() {
  local file="$1"
  [[ -f "$file" ]] || return 0
  local pid
  pid="$(cat "$file")"
  if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null
    for _ in $(seq 1 20); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.25
    done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null
  fi
  rm -f "$file"
}

start() {
  stop
  if [[ ! -x "$PYTHON" ]]; then
    echo "missing virtualenv at $ROOT/backend/.venv (see README)" >&2
    exit 1
  fi
  if [[ ! -f "$ROOT/frontend/dist/index.html" ]]; then
    echo "frontend/dist not built; run: cd frontend && npm run build" >&2
  fi

  if curl -sf -m 2 "http://127.0.0.1:$PORT/api/v1/health" > /dev/null; then
    echo "port $PORT is still serving another process; refusing to start a second server" >&2
    exit 1
  fi

  ( cd "$ROOT/backend" && setsid nohup "$PYTHON" -m uvicorn app.main:app \
      --host 0.0.0.0 --port "$PORT" > "$RUN_DIR/api.log" 2>&1 < /dev/null & echo $! > "$PID_FILE" )

  for _ in $(seq 1 60); do
    if curl -sf -m 2 "http://127.0.0.1:$PORT/api/v1/health" > /dev/null; then break; fi
    sleep 0.5
  done
  if ! curl -sf -m 2 "http://127.0.0.1:$PORT/api/v1/health" > /dev/null; then
    echo "API did not become healthy; see $RUN_DIR/api.log" >&2
    tail -20 "$RUN_DIR/api.log" >&2
    exit 1
  fi
  echo "api      http://127.0.0.1:$PORT"

  if [[ "$PROXY_PORT" != "0" && "$PROXY_PORT" != "$PORT" ]]; then
    setsid nohup "$PYTHON" "$ROOT/scripts/tcp_forward.py" --listen "$PROXY_PORT" \
      --target "127.0.0.1:$PORT" > "$RUN_DIR/proxy.log" 2>&1 < /dev/null & echo $! > "$PROXY_PID_FILE"
    sleep 1
    if curl -sf -m 2 "http://127.0.0.1:$PROXY_PORT/api/v1/health" > /dev/null; then
      echo "api copy http://127.0.0.1:$PROXY_PORT"
    else
      echo "warning: port $PROXY_PORT is not responding" >&2
    fi
  fi
}

stop() {
  _stop_pid_file "$PROXY_PID_FILE"
  _stop_pid_file "$PID_FILE"
  _kill_pattern "uvicorn app.main:app --host 0.0.0.0 --port $PORT"
  [[ "$PROXY_PORT" != "0" ]] && _kill_pattern "tcp_forward.py --listen $PROXY_PORT"
}

status() {
  if curl -sf -m 2 "http://127.0.0.1:$PORT/api/v1/health" > /dev/null; then
    echo "running on $PORT: $(curl -s -m 2 "http://127.0.0.1:$PORT/api/v1/health")"
  else
    echo "not running on $PORT"
  fi
  if [[ "$PROXY_PORT" != "0" ]]; then
    if curl -sf -m 2 "http://127.0.0.1:$PROXY_PORT/api/v1/health" > /dev/null; then
      echo "running on $PROXY_PORT"
    else
      echo "not running on $PROXY_PORT"
    fi
  fi
}

case "${1:-start}" in
  start) start ;;
  stop) stop; echo "stopped" ;;
  restart) start ;;
  status) status ;;
  logs) tail -n "${2:-40}" "$RUN_DIR/api.log" ;;
  *) echo "usage: $0 {start|stop|restart|status|logs}" >&2; exit 2 ;;
esac
