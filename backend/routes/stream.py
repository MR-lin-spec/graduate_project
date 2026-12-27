"""任务阶段进度与规范解析进度的 SSE 接口（基于 Redis Pub/Sub）。"""
from __future__ import annotations

import json
import time

from flask import Blueprint

from backend import cache, rag
from backend.db import get_session
from backend.orm import Standard, Task
from backend.pipeline import STAGES
from backend.routes._helpers import err, sse_data, sse_response
from backend.serializers import serialize

bp = Blueprint("stream", __name__, url_prefix="/api/stream")


@bp.get("/tasks/<int:task_id>")
def stream_task(task_id: int):
    db = get_session()
    task = db.get(Task, task_id)
    if not task:
        return err("任务不存在", 404)
    channel = cache.task_channel(task_id)
    snapshot = serialize(task)

    def gen():
        # 先订阅再读取状态，避免错过 Worker 的阶段事件
        pubsub = cache.subscribe(channel)
        try:
            if snapshot["status"] in ("done", "failed", "canceled", "paused"):
                for idx, (key, label) in enumerate(STAGES):
                    yield sse_data({"type": "stage", "index": idx, "total": len(STAGES),
                                    "key": key, "label": label, "done": idx <= snapshot["stage_index"],
                                    "progress": min(100, int((idx + 1) / len(STAGES) * 100))})
                yield sse_data({"type": "done", "task": snapshot})
                return
            for idx, (key, label) in enumerate(STAGES):
                yield sse_data({"type": "stage", "index": idx, "total": len(STAGES),
                                "key": key, "label": label, "done": idx <= snapshot["stage_index"],
                                "progress": snapshot["progress"]})
            start = time.time()
            while time.time() - start < 90:
                msg = pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if not msg:
                    yield ": keep-alive\n\n"
                    continue
                if msg.get("type") == "message":
                    try:
                        data = json.loads(msg["data"])
                    except (ValueError, TypeError):
                        continue
                    if data.get("type") == "keepalive":
                        continue
                    yield sse_data(data)
                    if data.get("type") in ("done", "error"):
                        return
        finally:
            pubsub.close()

    return sse_response(gen())


@bp.get("/standards/<int:doc_id>")
def stream_standard(doc_id: int):
    db = get_session()
    doc = db.get(Standard, doc_id)
    if not doc:
        return err("规范文档不存在", 404)
    status = doc.status

    def gen():
        pubsub = cache.subscribe(cache.standard_channel(doc_id))
        try:
            if status == "processing":
                rag.parse_standard(doc_id)
            start = time.time()
            while time.time() - start < 90:
                msg = pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if not msg:
                    yield ": keep-alive\n\n"
                    continue
                if msg.get("type") == "message":
                    try:
                        data = json.loads(msg["data"])
                    except (ValueError, TypeError):
                        continue
                    if data.get("type") == "keepalive":
                        continue
                    yield sse_data(data)
                    if data.get("type") == "done":
                        return
        finally:
            pubsub.close()

    return sse_response(gen())
