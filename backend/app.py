"""后端 Flask 应用工厂：注册业务蓝图、鉴权守卫与统一错误响应。"""
from __future__ import annotations

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from backend import storage
from backend.config import config
from backend.routes import (
    assistant, auth, datasets, defects, evaluation, models, reports,
    standards, system, tasks, users,
)
from backend.routes import stream as stream_routes
from backend.security import resolve_user

PUBLIC_APIS = {"/api/login", "/api/health"}
ADMIN_PREFIXES = ("/api/users", "/api/audit", "/api/settings")


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = config.secret_key
    app.config["MAX_CONTENT_LENGTH"] = config.max_upload_bytes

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
