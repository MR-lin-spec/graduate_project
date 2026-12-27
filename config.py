"""前端应用配置：全部来自环境变量，不包含任何硬编码密钥或硬件型号。"""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import dotenv_values, load_dotenv

# 优先级：显式环境变量 > 根目录 .env（非空值） > infra/.env（中间件凭据）
_ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_ROOT, ".env"))
for _key, _val in dotenv_values(os.path.join(_ROOT, "infra", ".env")).items():
    if _val and not os.getenv(_key):
        os.environ[_key] = _val


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    host: str = os.getenv("FLASK_HOST", "0.0.0.0")
    port: int = _int("FLASK_PORT", 8080)
    debug: bool = _bool("FLASK_DEBUG", False)

    # 后端 API 基地址；为空表示使用内置演示数据，便于无中间件环境下独立运行
    backend_api_base_url: str = os.getenv("BACKEND_API_BASE_URL", "").rstrip("/")
    api_timeout: float = float(os.getenv("API_TIMEOUT_SECONDS", "5"))
    probe_timeout: float = float(os.getenv("PROBE_TIMEOUT_SECONDS", "1"))

    mysql_host: str = os.getenv("MYSQL_HOST", "127.0.0.1")
    mysql_port: int = _int("MYSQL_PORT", 3306)
    redis_host: str = os.getenv("REDIS_HOST", "127.0.0.1")
    redis_port: int = _int("REDIS_PORT", 6379)
    minio_endpoint: str = os.getenv("MINIO_ENDPOINT", "127.0.0.1:9000")
    mediamtx_api_url: str = os.getenv("MEDIAMTX_API_URL", "http://127.0.0.1:9997")
    mediamtx_rtsp_url: str = os.getenv("MEDIAMTX_RTSP_URL", "rtsp://127.0.0.1:8554")
    mediamtx_hls_url: str = os.getenv("MEDIAMTX_HLS_URL", "http://127.0.0.1:8888")

    # 仅服务端可见，绝不回传给浏览器
    vlm_api_base_url: str = os.getenv("VLM_API_BASE_URL", "")
    vlm_api_key: str = os.getenv("VLM_API_KEY", "")
    vlm_model: str = os.getenv("VLM_MODEL", "")

    @property
    def demo_mode(self) -> bool:
        return not self.backend_api_base_url


config = Config()
