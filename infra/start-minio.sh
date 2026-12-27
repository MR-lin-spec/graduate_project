#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ -f "${SCRIPT_DIR}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${SCRIPT_DIR}/.env"
  set +a
fi

MINIO_BINARY="${MINIO_BINARY:-${PROJECT_DIR}/bin/minio}"
MINIO_DATA_DIR="${MINIO_DATA_DIR:-${HOME}/mnt/data/graduate/minio-data}"
MINIO_LOG="${MINIO_LOG:-${SCRIPT_DIR}/minio.log}"
MINIO_PID_FILE="${MINIO_PID_FILE:-${SCRIPT_DIR}/minio.pid}"
MINIO_BIND_ADDRESS="${MINIO_BIND_ADDRESS:-127.0.0.1}"
MINIO_API_PORT="${MINIO_API_PORT:-9000}"
MINIO_CONSOLE_PORT="${MINIO_CONSOLE_PORT:-9001}"
MINIO_ROOT_USER="${MINIO_ROOT_USER:-graduate_minio}"
MINIO_ROOT_PASSWORD="${MINIO_ROOT_PASSWORD:-graduate_minio_dev}"

if [[ ! -x "${MINIO_BINARY}" ]]; then
  echo "缺少 MinIO 可执行文件：${MINIO_BINARY}" >&2
  echo "请下载完整官方二进制，或按环境说明从官方 GitHub release 源码构建。" >&2
  exit 1
fi

mkdir -p "${MINIO_DATA_DIR}"
export MINIO_ROOT_USER MINIO_ROOT_PASSWORD

if curl -fsS --max-time 2 "http://${MINIO_BIND_ADDRESS}:${MINIO_API_PORT}/minio/health/live" >/dev/null 2>&1; then
  echo "MinIO 已运行：API http://${MINIO_BIND_ADDRESS}:${MINIO_API_PORT}，Console http://${MINIO_BIND_ADDRESS}:${MINIO_CONSOLE_PORT}"
  exit 0
fi

nohup "${MINIO_BINARY}" server "${MINIO_DATA_DIR}" \
  --address "${MINIO_BIND_ADDRESS}:${MINIO_API_PORT}" \
  --console-address "${MINIO_BIND_ADDRESS}:${MINIO_CONSOLE_PORT}" \
  >"${MINIO_LOG}" 2>&1 </dev/null &
echo $! > "${MINIO_PID_FILE}"

if curl -fsS --max-time 2 --retry 30 --retry-connrefused --retry-delay 1 --retry-max-time 45 \
  "http://${MINIO_BIND_ADDRESS}:${MINIO_API_PORT}/minio/health/ready" >/dev/null 2>&1; then
  echo "MinIO 已启动：API http://${MINIO_BIND_ADDRESS}:${MINIO_API_PORT}，Console http://${MINIO_BIND_ADDRESS}:${MINIO_CONSOLE_PORT}"
  echo "数据目录：${MINIO_DATA_DIR}"
  exit 0
fi

if ! kill -0 "$(cat "${MINIO_PID_FILE}")" 2>/dev/null; then
  echo "MinIO 启动失败；请查看日志：${MINIO_LOG}" >&2
  exit 1
fi

echo "MinIO 进程已启动，但健康检查尚未就绪；请查看日志：${MINIO_LOG}" >&2
exit 1
