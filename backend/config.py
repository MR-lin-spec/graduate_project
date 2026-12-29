"""后端配置：全部来自环境变量，禁止硬编码密钥、账号与硬件型号。"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parent.parent
# 优先级：显式环境变量 > 根目录 .env（非空值） > infra/.env（中间件凭据）
load_dotenv(ROOT / ".env")
for _key, _val in dotenv_values(ROOT / "infra" / ".env").items():
    if _val and not os.getenv(_key):
        os.environ[_key] = _val


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class BackendConfig:
    host: str = os.getenv("BACKEND_HOST", "127.0.0.1")
    port: int = _int("BACKEND_PORT", 8081)
    debug: bool = _bool("BACKEND_DEBUG", False)

    # 会话令牌签名密钥；未配置时每次进程启动生成临时密钥（重启需重新登录）
    secret_key: str = os.getenv("APP_SECRET_KEY") or secrets.token_urlsafe(32)
    token_ttl_seconds: int = _int("AUTH_TOKEN_TTL_SECONDS", 86400)

    mysql_host: str = os.getenv("MYSQL_HOST", "127.0.0.1")
    mysql_port: int = _int("MYSQL_PORT", 3306)
    mysql_user: str = os.getenv("MYSQL_USER", "")
    mysql_password: str = os.getenv("MYSQL_PASSWORD", "")
    mysql_database: str = os.getenv("MYSQL_DATABASE", "graduate_video")

    redis_host: str = os.getenv("REDIS_HOST", "127.0.0.1")
    redis_port: int = _int("REDIS_PORT", 6379)
    redis_password: str = os.getenv("REDIS_PASSWORD", "")
    redis_db: int = _int("REDIS_DB", 0)

    minio_endpoint: str = os.getenv("MINIO_ENDPOINT", "127.0.0.1:9000")
    minio_access_key: str = os.getenv("MINIO_ACCESS_KEY") or os.getenv("MINIO_ROOT_USER", "")
    minio_secret_key: str = os.getenv("MINIO_SECRET_KEY") or os.getenv("MINIO_ROOT_PASSWORD", "")
    minio_bucket: str = os.getenv("MINIO_BUCKET", "graduate-video")
    minio_secure: bool = _bool("MINIO_SECURE", False)

    mediamtx_api_url: str = os.getenv("MEDIAMTX_API_URL", "http://127.0.0.1:9997")
    mediamtx_rtsp_url: str = os.getenv("MEDIAMTX_RTSP_URL", "rtsp://127.0.0.1:8554")

    vlm_api_base_url: str = os.getenv("VLM_API_BASE_URL", "").rstrip("/")
    vlm_api_key: str = os.getenv("VLM_API_KEY", "")
    vlm_model: str = os.getenv("VLM_MODEL", "")
    vlm_timeout: float = _float("VLM_TIMEOUT_SECONDS", 20)
    vlm_queue_delay_threshold: int = _int("VLM_QUEUE_DELAY_THRESHOLD", 15)
    # 巡检助手与 VLM 共用同一 API Key / Base URL；模型默认与 VLM 一致，可单独覆盖
    assistant_model: str = os.getenv("ASSISTANT_MODEL", "").strip() or vlm_model

    weights_dir: str = os.getenv("YOLO_WEIGHTS_DIR") or str(ROOT / "storage" / "models")
    evidence_dir: str = os.getenv("EVIDENCE_WORK_DIR") or str(ROOT / "storage" / "tmp")
    # 推理引擎仅支持 ONNX（通过 Ultralytics + ONNX Runtime 加载）
    yolo_imgsz: int = _int("YOLO_IMGSZ", 640)
    yolo_batch_size: int = _int("YOLO_INFER_BATCH_SIZE", 1)
    yolo_coarse_threshold: float = _float("YOLO_COARSE_THRESHOLD", 0.35)
    yolo_unavailable_fail: bool = _bool("YOLO_UNAVAILABLE_FAIL", True)

    max_upload_bytes: int = _int("MAX_UPLOAD_MB", 200) * 1024 * 1024
    max_video_seconds: int = _int("MAX_VIDEO_SECONDS", 600)
    evidence_video_seconds: int = _int("EVIDENCE_VIDEO_SECONDS", 10)
    probe_timeout: float = _float("PROBE_TIMEOUT_SECONDS", 1)

    task_queue_key: str = "rdi:task:queue"
    config_reload_channel: str = "rdi:config:reload"
    worker_heartbeat_key: str = "rdi:worker:heartbeat"

    @property
    def mysql_dsn(self) -> str:
        from urllib.parse import quote_plus
        return (
            f"mysql+pymysql://{quote_plus(self.mysql_user)}:{quote_plus(self.mysql_password)}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}?charset=utf8mb4"
        )

    @property
    def vlm_configured(self) -> bool:
        return bool(self.vlm_api_base_url and self.vlm_api_key)


config = BackendConfig()
