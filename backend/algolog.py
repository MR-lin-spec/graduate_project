"""算法与巡检业务精细化日志：YOLO / VLM / 巡检任务 / 巡检助手分文件记录。

每个域独立写入 logs/<domain>.log（按 10MB 滚动，保留 5 份），同时 propagate 到
worker/api 主日志；日志目录由 .gitignore 的 *.log 排除，不进入版本控制。
"""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
os.makedirs(LOG_DIR, exist_ok=True)

DOMAINS = ("yolo", "vlm", "task", "assistant")
_FORMAT = logging.Formatter("[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S")
_INITIALIZED: set[str] = set()

for _domain in DOMAINS:
    _logger = logging.getLogger(f"rdi.{_domain}")
    _logger.setLevel(logging.INFO)
    _logger.propagate = True
    if _domain not in _INITIALIZED:
        _handler = RotatingFileHandler(
            os.path.join(LOG_DIR, f"{_domain}.log"),
            maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8",
        )
        _handler.setFormatter(_FORMAT)
        _logger.addHandler(_handler)
        _INITIALIZED.add(_domain)


def get_logger(domain: str) -> logging.Logger:
    if domain not in DOMAINS:
        raise ValueError(f"未知日志域：{domain}")
    return logging.getLogger(f"rdi.{domain}")
