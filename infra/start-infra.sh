#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "${SCRIPT_DIR}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${SCRIPT_DIR}/.env"
  set +a
fi

PROJECT_NAME="graduate-video"
MYSQL_PORT="3306"
REDIS_PORT="6379"
MINIO_API_PORT="9000"
MINIO_CONSOLE_PORT="9001"
MEDIAMTX_RTSP_PORT="8554"
MEDIAMTX_HLS_PORT="8888"
MEDIAMTX_WEBRTC_PORT="8889"
MEDIAMTX_API_PORT="9997"

MYSQL_ROOT_PASSWORD="${MYSQL_ROOT_PASSWORD:-graduate_root_dev}"
MYSQL_DATABASE="${MYSQL_DATABASE:-graduate_video}"
MYSQL_USER="${MYSQL_USER:-graduate_app}"
MYSQL_PASSWORD="${MYSQL_PASSWORD:-graduate_app_dev}"
REDIS_PASSWORD="${REDIS_PASSWORD:-graduate_redis_dev}"
MINIO_ROOT_USER="${MINIO_ROOT_USER:-graduate_minio}"
MINIO_ROOT_PASSWORD="${MINIO_ROOT_PASSWORD:-graduate_minio_dev}"

ensure_volume() { docker volume inspect "$1" >/dev/null 2>&1 || docker volume create "$1" >/dev/null; }
remove_container() { docker rm -f "$1" >/dev/null 2>&1 || true; }

ensure_volume "${PROJECT_NAME}-mysql"
ensure_volume "${PROJECT_NAME}-redis"
ensure_volume "${PROJECT_NAME}-mediamtx"

remove_container "${PROJECT_NAME}-mysql"
docker run -d --name "${PROJECT_NAME}-mysql" --restart unless-stopped \
  -p "${MYSQL_PORT}:3306" -e "MYSQL_ROOT_PASSWORD=${MYSQL_ROOT_PASSWORD}" \
  -e "MYSQL_DATABASE=${MYSQL_DATABASE}" -e "MYSQL_USER=${MYSQL_USER}" \
  -e "MYSQL_PASSWORD=${MYSQL_PASSWORD}" -v "${PROJECT_NAME}-mysql:/var/lib/mysql" \
  mysql:8.4 --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci

remove_container "${PROJECT_NAME}-redis"
docker run -d --name "${PROJECT_NAME}-redis" --restart unless-stopped \
  -p "${REDIS_PORT}:6379" -v "${PROJECT_NAME}-redis:/data" \
  redis:7.4-alpine redis-server --appendonly yes --requirepass "${REDIS_PASSWORD}"

remove_container "${PROJECT_NAME}-mediamtx"
docker run -d --name "${PROJECT_NAME}-mediamtx" --restart unless-stopped \
  -p "${MEDIAMTX_RTSP_PORT}:8554" -p "${MEDIAMTX_HLS_PORT}:8888" \
  -p "${MEDIAMTX_WEBRTC_PORT}:8889/tcp" -p "${MEDIAMTX_API_PORT}:9997" \
  -v "${PROJECT_NAME}-mediamtx:/recordings" bluenviron/mediamtx:latest

printf '基础容器已启动：MySQL、Redis、MediaMTX\n'
printf '启动本机 MinIO Server（二进制服务，非容器）：\n'
"${SCRIPT_DIR}/start-minio.sh"

printf '\n环境变量见 infra/.env.example\n'
docker ps --filter "name=${PROJECT_NAME}-" --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
