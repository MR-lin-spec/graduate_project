#!/usr/bin/env bash
# 一键启动/停止道路缺陷巡检智能分析系统全链路：
#   infra/.env + .env → MySQL/Redis/MediaMTX/MinIO → 建表初始化 → 后端 API + Worker → 前端代理
# 用法：scripts/start-all.sh [start|stop|status|restart] [--infra]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
mkdir -p logs infra

CMD="${1:-start}"
WITH_INFRA=0
[[ "${2:-}" == "--infra" || "${1:-}" == "--infra" ]] && WITH_INFRA=1

# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
if [[ -n "${PYTHON:-}" ]]; then
  PY="$PYTHON"
elif command -v conda >/dev/null 2>&1; then
  PY="$(conda run -n yolomaster python -c 'import sys; print(sys.executable)')"
else
  PY="python3"
fi

log() { printf '\n==> %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
die() { printf '错误：%s\n' "$*" >&2; exit 1; }

alive() {
  local pid_file="$1"
  [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null
}

stop_pid() {
  local name="$1" pid_file="$2"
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
  rm -f "$pid_file"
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

http_ok() {
  "$PY" - "$1" <<'PY'
import sys
import urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    with opener.open(sys.argv[1], timeout=2) as resp:
        sys.exit(0 if resp.status == 200 else 1)
except Exception:
    sys.exit(1)
PY
}

wait_http() {
  local name="$1" url="$2" timeout="${3:-45}"
  for _ in $(seq 1 "$timeout"); do
    if http_ok "$url"; then
      info "$name 就绪：$url"
      return 0
    fi
    sleep 1
  done
  die "$name 在 ${timeout}s 内未就绪，请查看 logs/ 下日志"
}

upsert_env() {
  "$PY" - "$1" "$2" "$3" <<'PY'
import sys
path, key, value = sys.argv[1:4]
lines = open(path, encoding="utf-8").read().splitlines()
prefix = key + "="
for idx, line in enumerate(lines):
    stripped = line.strip()
    if stripped.startswith("#"):
        continue
    if stripped.startswith(prefix):
        lines[idx] = f"{key}={value}"
        break
else:
    lines.append(f"{key}={value}")
open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
}

# 将模板中的应用/算法键补齐到根目录 .env（不覆盖已有值）；
# 中间件凭据只在 infra/.env 管理，避免根目录 .env 出现空值覆盖 infra/.env。
ensure_app_env_keys() {
  "$PY" - <<'PY'
import os
infra_keys = set()
for line in open("infra/.env", encoding="utf-8"):
    s = line.strip()
    if s and not s.startswith("#") and "=" in s:
        infra_keys.add(s.split("=", 1)[0].strip())

target = ".env"
lines = open(target, encoding="utf-8").read().splitlines()
# 清理根目录 .env 中与 infra/.env 重复且为空的中间件键
cleaned = []
for line in lines:
    s = line.strip()
    if s and not s.startswith("#") and "=" in s:
        k, v = s.split("=", 1)
        if k.strip() in infra_keys and not v.strip():
            continue
    cleaned.append(line)
keys = set()
for line in cleaned:
    s = line.strip()
    if s and not s.startswith("#") and "=" in s:
        keys.add(s.split("=", 1)[0].strip())
missing = []
for line in open(".env.example", encoding="utf-8"):
    s = line.strip()
    if not s or s.startswith("#") or "=" not in s:
        continue
    key, value = s.split("=", 1)
    key, value = key.strip(), value.strip()
    if key in infra_keys or key in keys:
        continue
    keys.add(key)
    missing.append(f"{key}={value}")
out = "\n".join(cleaned).rstrip() + "\n"
if missing:
    out += "\n# 由 scripts/start-all.sh 从 .env.example 补齐的应用/算法配置\n"
    out += "\n".join(missing) + "\n"
open(target, "w", encoding="utf-8").write(out)
print(f"    已向 {target} 补齐 {len(missing)} 个应用/算法配置项（中间件凭据保留在 infra/.env）")
PY
}

check_infra() {
  "$PY" - <<'PY'
import os, sys
import pymysql, redis
from minio import Minio

def load(path):
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

load("infra/.env")
load(".env")
failed = []
try:
    c = pymysql.connect(host=os.getenv("MYSQL_HOST", "127.0.0.1"),
                        port=int(os.getenv("MYSQL_PORT", "3306")),
                        user=os.getenv("MYSQL_USER"), password=os.getenv("MYSQL_PASSWORD"),
                        database=os.getenv("MYSQL_DATABASE", "graduate_video"), connect_timeout=2)
    c.close()
except Exception as exc:
    failed.append(f"MySQL({type(exc).__name__})")
try:
    r = redis.Redis(host=os.getenv("REDIS_HOST", "127.0.0.1"),
                    port=int(os.getenv("REDIS_PORT", "6379")),
                    password=os.getenv("REDIS_PASSWORD") or None,
                    socket_connect_timeout=2)
    r.ping()
except Exception as exc:
    failed.append(f"Redis({type(exc).__name__})")
try:
    m = Minio(os.getenv("MINIO_ENDPOINT", "127.0.0.1:9000"),
              access_key=os.getenv("MINIO_ROOT_USER"),
              secret_key=os.getenv("MINIO_ROOT_PASSWORD"),
              secure=os.getenv("MINIO_SECURE", "false").lower() == "true")
    m.list_buckets()
except Exception as exc:
    failed.append(f"MinIO({type(exc).__name__})")
if failed:
    print("未就绪：" + "、".join(failed))
    sys.exit(1)
print("MySQL / Redis / MinIO 均就绪")
PY
}

# ---------------------------------------------------------------------------
# start
# ---------------------------------------------------------------------------
cmd_start() {
  log "[1/6] 检查 Python 环境与依赖"
  "$PY" -c 'import flask, sqlalchemy, pymysql, redis, minio, cv2, PIL; print("    Python:", __import__("sys").executable)' \
    || die "请使用 conda yolomaster 环境（或设置 PYTHON=<python 可执行文件路径>）"

  log "[2/6] 准备环境变量（infra/.env 与 .env）"
  [[ -f infra/.env ]] || { cp infra/.env.example infra/.env && chmod 600 infra/.env && info "已由 infra/.env.example 生成 infra/.env"; }
  [[ -f .env ]] || { cp .env.example .env && chmod 600 .env && info "已由 .env.example 生成 .env"; }
  ensure_app_env_keys
  CALLER_FLASK_PORT="${FLASK_PORT:-}"
  CALLER_BACKEND_PORT="${BACKEND_PORT:-}"
  set -a
  # shellcheck disable=SC1091
  source .env
  # shellcheck disable=SC1091
  source infra/.env   # 中间件凭据以 infra/.env 为准
  set +a
  [[ -n "$CALLER_FLASK_PORT" ]] && export FLASK_PORT="$CALLER_FLASK_PORT"
  [[ -n "$CALLER_BACKEND_PORT" ]] && export BACKEND_PORT="$CALLER_BACKEND_PORT"
  BACKEND_PORT="${BACKEND_PORT:-8081}"
  FLASK_PORT="${FLASK_PORT:-8080}"
  upsert_env .env BACKEND_API_BASE_URL "http://127.0.0.1:${BACKEND_PORT}"
  if [[ -z "${APP_SECRET_KEY:-}" ]]; then
    SECRET="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(48))')"
    upsert_env .env APP_SECRET_KEY "$SECRET"
    info "已生成随机会话密钥 APP_SECRET_KEY"
  fi
  export PYTHON="$PY"
  info "后端代理已指向 http://127.0.0.1:${BACKEND_PORT}，前端端口 ${FLASK_PORT}"

  log "[3/6] 启动数据库与中间件（MySQL / Redis / MediaMTX / MinIO）"
  if check_infra; then
    info "基础服务已运行，跳过启动"
  else
    info "正在启动基础服务（注意：infra/start-infra.sh 会重建同名容器，数据卷保留）"
    infra/start-infra.sh >logs/infra-start.log 2>&1 || die "基础服务启动失败，详见 logs/infra-start.log"
    for _ in $(seq 1 60); do
      if check_infra >/dev/null 2>&1; then break; fi
      sleep 1
    done
    check_infra || die "基础服务在 60s 内未就绪，详见 logs/infra-start.log"
  fi

  log "[4/6] 初始化 MySQL 业务表与基础字典"
  "$PY" scripts/init-db.py

  log "[5/6] 启动后端 API (${BACKEND_PORT}) 与 Redis 队列 Worker"
  scripts/start-backend.sh start
  wait_http "后端 API" "http://127.0.0.1:${BACKEND_PORT}/api/health" 45

  log "[6/6] 启动前端 (${FLASK_PORT})"
  if alive infra/frontend.pid; then
    info "前端已在运行 (PID $(cat infra/frontend.pid))"
  else
    if port_busy "$FLASK_PORT"; then
      die "前端端口 ${FLASK_PORT} 已被其它进程占用；请先停止该进程，或设置 FLASK_PORT=8090 后重试"
    fi
    nohup "$PY" app.py >logs/frontend.log 2>&1 &
    echo $! >infra/frontend.pid
    info "前端已启动 (PID $(cat infra/frontend.pid)，日志 logs/frontend.log)"
  fi
  wait_http "前端页面" "http://127.0.0.1:${FLASK_PORT}/login" 30

  log "全链路启动完成"
  info "前端工作台   : http://127.0.0.1:${FLASK_PORT}"
  info "后端 API     : http://127.0.0.1:${BACKEND_PORT}/api/health"
  info "MinIO Console: http://127.0.0.1:9001"
  info "账号         : admin / .env 中 INIT_ADMIN_PASSWORD（首次初始化会打印随机密码）"
  info "算法配置     : 仅支持 ONNX，在「缺陷类别与模型」上传 .onnx；VLM 在 .env 配置 OpenAI 兼容端点（见 report/算法接口说明.md）"
  info "查看状态     : scripts/start-all.sh status"
  info "停止应用     : scripts/start-all.sh stop（加 --infra 同时停止 MySQL/Redis/MediaMTX/MinIO）"
}

# ---------------------------------------------------------------------------
# stop
# ---------------------------------------------------------------------------
cmd_stop() {
  log "停止应用服务"
  stop_pid "前端" infra/frontend.pid
  PYTHON="$PY" scripts/start-backend.sh stop
  if [[ "$WITH_INFRA" == "1" ]]; then
    log "停止基础服务（保留数据卷与 MinIO 数据目录）"
    docker stop graduate-video-mysql graduate-video-redis graduate-video-mediamtx 2>/dev/null || true
    if [[ -f infra/minio.pid ]]; then
      kill "$(cat infra/minio.pid)" 2>/dev/null || true
      rm -f infra/minio.pid
    fi
    info "MySQL / Redis / MediaMTX / MinIO 已停止"
  else
    info "数据库与中间件保持运行；如需一并停止请执行：scripts/start-all.sh stop --infra"
  fi
}

# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------
cmd_status() {
  [[ -f infra/.env ]] && { set -a; source infra/.env; set +a; }
  [[ -f .env ]] && { set -a; source .env; set +a; }
  log "运行状态"
  if http_ok "http://127.0.0.1:${BACKEND_PORT:-8081}/api/health"; then
    info "后端 API  : 在线 (http://127.0.0.1:${BACKEND_PORT:-8081}/api/health)"
  else
    info "后端 API  : 离线或未就绪"
  fi
  if alive infra/backend-api.pid; then info "后端进程  : 运行中 (PID $(cat infra/backend-api.pid))"; else info "后端进程  : 未运行"; fi
  if alive infra/backend-worker.pid; then info "Worker    : 运行中 (PID $(cat infra/backend-worker.pid))"; else info "Worker    : 未运行"; fi
  if alive infra/frontend.pid; then info "前端进程  : 运行中 (PID $(cat infra/frontend.pid))"; else info "前端进程  : 未运行"; fi
  if http_ok "http://127.0.0.1:${FLASK_PORT:-8080}/login"; then
    info "前端页面  : 在线 (http://127.0.0.1:${FLASK_PORT:-8080})"
  else
    info "前端页面  : 离线或未就绪"
  fi
  check_infra || true
}

case "$CMD" in
  start)   cmd_start ;;
  stop)    cmd_stop ;;
  restart) cmd_stop; cmd_start ;;
  status)  cmd_status ;;
  *)       die "用法：$0 [start|stop|status|restart] [--infra]" ;;
esac
