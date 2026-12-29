#!/usr/bin/env bash
# 后端服务管理：API (8081) 与 Redis 队列 Worker 的启停、代码变更自动重启与单组件热插拔。
# 用法：scripts/start-backend.sh [start|stop|status|restart|start-api|stop-api|restart-api|start-worker|stop-worker|restart-worker]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -n "${PYTHON:-}" ]]; then
  PY="$PYTHON"
elif command -v conda >/dev/null 2>&1; then
  PY="$(conda run -n yolomaster python -c 'import sys; print(sys.executable)')"
else
  PY="python3"
fi
read -r -a PY_CMD <<< "$PY"
mkdir -p logs infra
API_PID_FILE=infra/backend-api.pid
WORKER_PID_FILE=infra/backend-worker.pid
API_HASH_FILE=infra/backend-api.hash
WORKER_HASH_FILE=infra/backend-worker.hash
BACKEND_PORT="${BACKEND_PORT:-8081}"

log() { printf '==> %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
die() { printf '错误：%s\n' "$*" >&2; exit 1; }

alive() {
  local pid_file="$1"
  [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null
}

port_busy() {
  "$PY" - "$1" <<'PY'
import socket, sys
s = socket.socket()
try:
    s.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(0)
finally:
    s.close()
sys.exit(1)
PY
}

# 后端代码指纹：源码变化时自动重启对应进程，避免旧进程继续服务
code_hash() {
  "$PY" - <<'PY'
import hashlib, pathlib
h = hashlib.sha256()
for p in sorted(pathlib.Path("backend").rglob("*.py")):
    h.update(str(p).encode())
    h.update(p.read_bytes())
print(h.hexdigest()[:16])
PY
}

stop_one() {
  local name="$1" pid_file="$2" hash_file="$3"
  if alive "$pid_file"; then
    local pid
    pid="$(cat "$pid_file")"
    kill "$pid" 2>/dev/null || true
    for _ in {1..12}; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.3
    done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    info "$name 已停止"
  else
    info "$name 未运行"
  fi
  rm -f "$pid_file" "$hash_file"
}

start_one() {
  local name="$1" pid_file="$2" hash_file="$3" log_file="$4"
  shift 4
  local hash_now mod="${@: -1}" tracked_pid=""
  hash_now="$(code_hash)"
  [[ -f "$pid_file" ]] && tracked_pid="$(cat "$pid_file")"
  # 清理历史多次启动遗留的同模块进程：旧代码 Worker 会抢占 Redis 队列并跳过日志/精细判断
  local p
  for p in $(pgrep -f " -m ${mod}$" 2>/dev/null || true); do
    [[ "$p" == "$$" || "$p" == "$PPID" || "$p" == "$tracked_pid" ]] && continue
    info "清理遗留 $name 进程 PID $p"
    kill "$p" 2>/dev/null || true
  done
  if alive "$pid_file"; then
    if [[ -f "$hash_file" && "$(cat "$hash_file")" == "$hash_now" ]]; then
      info "$name 已在运行 (PID $(cat "$pid_file"))，代码未变化"
      return 0
    fi
    info "检测到后端代码变更，重启 $name (旧 PID $(cat "$pid_file"))"
    stop_one "$name" "$pid_file" "$hash_file"
  fi
  nohup "${PY_CMD[@]}" "$@" >"$log_file" 2>&1 &
  echo $! >"$pid_file"
  echo "$hash_now" >"$hash_file"
  info "$name 已启动 (PID $(cat "$pid_file")，日志 $log_file)"
}

start_api() {
  if port_busy "$BACKEND_PORT" && ! alive "$API_PID_FILE"; then
    die "后端端口 ${BACKEND_PORT} 已被其它进程占用（很可能是旧版后端）。请先执行：fuser -k -n tcp ${BACKEND_PORT}，或 scripts/start-all.sh cleanup-ports --force"
  fi
  start_one "后端 API" "$API_PID_FILE" "$API_HASH_FILE" logs/backend-api.log -m backend.app
}

start_worker() {
  start_one "检测 Worker" "$WORKER_PID_FILE" "$WORKER_HASH_FILE" logs/backend-worker.log -m backend.worker
}

stop_api()    { stop_one "后端 API" "$API_PID_FILE" "$API_HASH_FILE"; }
stop_worker() { stop_one "检测 Worker" "$WORKER_PID_FILE" "$WORKER_HASH_FILE"; }

status_one() {
  local name="$1" pid_file="$2" hash_file="$3"
  if alive "$pid_file"; then
    local fresh="代码一致"
    [[ -f "$hash_file" && "$(cat "$hash_file")" != "$(code_hash)" ]] && fresh="代码已变化，待重启"
    info "$name 运行中 (PID $(cat "$pid_file")，$fresh)"
  else
    info "$name 未运行"
  fi
}

case "${1:-start}" in
  start)
    start_api
    start_worker
    info "后端 API 地址：http://127.0.0.1:${BACKEND_PORT}"
    ;;
  stop)
    stop_api
    stop_worker
    ;;
  restart)
    stop_api; stop_worker
    start_api; start_worker
    ;;
  status)
    status_one "后端 API" "$API_PID_FILE" "$API_HASH_FILE"
    status_one "检测 Worker" "$WORKER_PID_FILE" "$WORKER_HASH_FILE"
    ;;
  start-api)      start_api ;;
  stop-api)       stop_api ;;
  restart-api)    stop_api; start_api ;;
  start-worker)   start_worker ;;
  stop-worker)    stop_worker ;;
  restart-worker) stop_worker; start_worker ;;
  *) die "用法：$0 [start|stop|status|restart|start-api|stop-api|restart-api|start-worker|stop-worker|restart-worker]" ;;
esac
