"""后端 Flask 应用工厂：注册业务蓝图、鉴权守卫与统一错误响应。"""
from __future__ import annotations

import os
import time
from datetime import datetime

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from backend import storage
from backend.config import config
from backend.db import close_app_session
from backend.routes import (
    assistant, auth, datasets, defects, evaluation, models, reports,
    standards, system, tasks, users,
)
from backend.routes import stream as stream_routes
from backend.security import resolve_user

PUBLIC_APIS = {"/api/login", "/api/register", "/api/health", "/api/version"}
ADMIN_PREFIXES = ("/api/users", "/api/audit", "/api/settings")
TRACE_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "api-trace.log")
os.makedirs(os.path.dirname(TRACE_LOG), exist_ok=True)


def trace(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] [API] {msg}"
    try:
        with open(TRACE_LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = config.secret_key
    app.config["MAX_CONTENT_LENGTH"] = config.max_upload_bytes
    app.teardown_appcontext(close_app_session)

    @app.before_request
    def trace_request():
        if not request.path.startswith("/api/"):
            return
        request._trace_start = time.time()
        qs = ("?" + request.query_string.decode("utf-8", errors="replace")) if request.query_string else ""
        trace(f"→ {request.method} {request.path}{qs}")

    @app.after_request
    def trace_response(response):
        start = getattr(request, "_trace_start", None)
        if start is not None:
            ms = int((time.time() - start) * 1000)
            actor = getattr(g, "current_user", None)
            user = getattr(actor, "username", "-") if actor else "-"
            trace(f"← {request.method} {request.path} -> {response.status_code} ({ms}ms, user={user})")
        return response

    @app.before_request
    def guard():
        path = request.path
        if not path.startswith("/api/") or path in PUBLIC_APIS:
            return None
        user = resolve_user()
        g.current_user = user
        if not user:
            return jsonify({"message": "未登录或登录已过期，请重新登录"}), 401
        if path.startswith(ADMIN_PREFIXES) and user.role != "admin":
            return jsonify({"message": "仅管理员可访问用户、审计与系统配置"}), 403
        return None

    for bp in (
        auth.bp, users.bp, system.bp, datasets.bp, models.bp, tasks.bp,
        defects.bp, standards.bp, reports.bp, evaluation.bp, assistant.bp,
        stream_routes.bp,
    ):
        app.register_blueprint(bp)

    @app.errorhandler(HTTPException)
    def handle_http(exc: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"message": exc.description}), exc.code
        return exc

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        app.logger.exception("未处理的后端异常")
        if request.path.startswith("/api/"):
            return jsonify({"message": f"服务内部异常：{type(exc).__name__}"}), 500
        raise exc

    return app


app = create_app()


if __name__ == "__main__":
    storage.ensure_bucket()
    app.run(host=config.host, port=config.port, debug=config.debug, threaded=True)
