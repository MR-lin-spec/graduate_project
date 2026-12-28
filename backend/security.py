"""认证、角色/数据权限与审计日志。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from functools import wraps

from flask import g, request
from werkzeug.security import check_password_hash, generate_password_hash

from backend.config import config
from backend.db import session_scope
from backend.orm import AuditLog, User

COOKIE_NAME = "rdi_auth_token"
ROLE_LABELS = {"admin": "管理员", "reviewer": "复核员", "inspector": "巡检员"}
ADMIN_ACTIONS = {
    "删除数据", "删除任务", "删除模型", "删除用户", "删除缺陷", "删除规范",
    "删除规则", "删除报告", "删除评估", "删除热重载历史", "删除会话",
    "替换权重", "灰度切换", "修改权限", "修改配置", "热重载", "新增用户",
}


def hash_password(password: str) -> str:
    return generate_password_hash(password, method="pbkdf2:sha256:260000")


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return check_password_hash(password_hash, password)
    except (ValueError, TypeError):
        return False


def _sign(payload: str) -> str:
    return hmac.new(config.secret_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_token(user: User) -> str:
    body = {
        "uid": user.id,
        "tv": user.token_version,
        "exp": int(time.time()) + config.token_ttl_seconds,
    }
    raw = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode("utf-8")).decode("ascii")
    return f"{raw}.{_sign(raw)}"


def parse_token(token: str) -> dict | None:
    try:
        raw, sig = token.rsplit(".", 1)
        if not hmac.compare_digest(sig, _sign(raw)):
            return None
        body = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
        if int(body.get("exp", 0)) < time.time():
            return None
        return body
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return None


def current_user() -> User | None:
    return getattr(g, "current_user", None)


def actor_name() -> str:
    user = current_user()
    return user.display_name if user else "系统"


def resolve_user() -> User | None:
    """从 Cookie 或 Authorization 头解析当前用户。"""
    token = request.cookies.get(COOKIE_NAME) or ""
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
    body = parse_token(token) if token else None
    if not body:
        return None
    with session_scope() as db:
        user = db.get(User, int(body["uid"]))
        if not user or not user.enabled or user.token_version != int(body["tv"]):
            return None
        db.expunge(user)
        return user


def require_auth() -> User:
    user = current_user()
    if not user:
        from flask import jsonify
        return None, (jsonify({"message": "未登录或登录已过期，请重新登录"}), 401)
    return user, None


def require_role(*roles: str):
    """角色校验装饰器，未登录返回 401，角色不足返回 403。"""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user, err = require_auth()
            if err:
                return err
            if user.role != "admin" and user.role not in roles:
                from flask import jsonify
                return jsonify({"message": "当前角色无权执行此操作"}), 403
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def check_action_permission(user: User, action: str) -> bool:
    if user.role == "admin":
        return True
    if action in ADMIN_ACTIONS:
        return False
    if action in {"复核确认", "修正复核", "标记误报", "重新打开", "批量复核确认", "批量标记误报", "样本回流"}:
        return user.role in ("admin", "reviewer")
    return True


def visible_road_names(user: User) -> list[str] | None:
    """返回允许访问的路段关键词；None 表示无限制。"""
    if user.role == "admin" or not user.data_scope or "全部" in user.data_scope:
        return None
    return [x.strip() for x in user.data_scope.replace("，", ",").replace("、", ",").split(",") if x.strip()]


def in_data_scope(user: User, road_name: str, fallback_text: str = "") -> bool:
    roads = visible_road_names(user)
    if roads is None:
        return True
    haystack = f"{road_name} {fallback_text}"
    return any(tok in haystack for tok in roads)


def audit(db, actor: str, action: str, target: str, detail: str, result: str = "success") -> AuditLog:
    entry = AuditLog(
        time=time.strftime("%Y-%m-%dT%H:%M:%S"),
        actor=actor or actor_name(),
        action=action,
        target=str(target)[:255],
        detail=detail,
        result=result,
    )
    db.add(entry)
    return entry
