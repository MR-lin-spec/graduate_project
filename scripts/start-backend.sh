#!/usr/bin/env bash
# 启动/停止真实后端 API 与 Redis 队列 Worker。
# 用法：scripts/start-backend.sh [start|stop|status]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-conda run -n yolomaster python}"
mkdir -p logs infra
API_PID_FILE=infra/backend-api.pid
WORKER_PID_FILE=infra/backend-worker.pid

alive() {
  local pid_file="$1"
  [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null
}

start_one() {
  local name="$1" pid_file="$2" log_file="$3"
  shift 3
  if alive "$pid_file"; then
    echo "$name 已在运行 (PID $(cat "$pid_file"))"
    return
  fi
  nohup $PY "$@" >"$log_file" 2>&1 &
  echo $! >"$pid_file"
  echo "$name 已启动 (PID $(cat "$pid_file")，日志 $log_file)"
}

stop_one() {
  local name="$1" pid_file="$2"
  if alive "$pid_file"; then
    kill "$(cat "$pid_file")"
    rm -f "$pid_file"
    echo "$name 已停止"
  else
    echo "$name 未运行"
    rm -f "$pid_file"
  fi
}

case "${1:-start}" in
  start)
    start_one "后端 API" "$API_PID_FILE" logs/backend-api.log -m backend.app
    start_one "检测 Worker" "$WORKER_PID_FILE" logs/backend-worker.log -m backend.worker
    echo "后端 API 地址：http://127.0.0.1:${BACKEND_PORT:-8081}"
    echo "前端代理开关：在 .env 中设置 BACKEND_API_BASE_URL=http://127.0.0.1:${BACKEND_PORT:-8081}"
    ;;
  stop)
    stop_one "后端 API" "$API_PID_FILE"
    stop_one "检测 Worker" "$WORKER_PID_FILE"
    ;;
  status)
    alive "$API_PID_FILE" && echo "后端 API 运行中 (PID $(cat "$API_PID_FILE"))" || echo "后端 API 未运行"
    alive "$WORKER_PID_FILE" && echo "检测 Worker 运行中 (PID $(cat "$WORKER_PID_FILE"))" || echo "检测 Worker 未运行"
    ;;
  *)
    echo "用法：$0 [start|stop|status]" >&2
    exit 1
    ;;
esac
