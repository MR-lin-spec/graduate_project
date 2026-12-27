"""路由公共工具：响应格式、文件名清洗与 SSE。"""
from __future__ import annotations

import json
import os

from flask import Response, jsonify, request, stream_with_context


def json_body() -> dict:
    return request.get_json(silent=True) or {}


def err(message: str, status: int = 400, **extra):
    out = {"message": message}
    out.update(extra)
    return jsonify(out), status


def ok(**extra):
    return jsonify(extra)


def safe_filename(name: str) -> str:
    return os.path.basename((name or "").replace("\\", "/"))


def sse_data(obj: dict) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


def sse_response(generator):
    return Response(
        stream_with_context(generator), mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
