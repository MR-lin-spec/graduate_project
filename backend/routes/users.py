"""用户权限与审计日志接口。"""
from __future__ import annotations

from flask import Blueprint
from sqlalchemy import select

from backend.db import get_session, session_scope
from backend.orm import AuditLog, User
from backend.routes._helpers import err, json_body, ok
from backend.security import ROLE_LABELS, actor_name, audit, hash_password
from backend.serializers import iso_now, list_response

bp = Blueprint("users", __name__, url_prefix="/api")


@bp.get("/users")
def list_users():
    return list_response(
        get_session(), User,
        ["username", "display_name", "role", "menus", "data_scope", "enabled"],
    )


@bp.post("/users")
def create_user():
    body = json_body()
    username = str(body.get("username") or "").strip()
    display_name = str(body.get("display_name") or "").strip()
    password = str(body.get("password") or "").strip()
    role = body.get("role", "inspector")
    if not username or not display_name or not password:
        return err("用户名、显示名称与初始密码为必填项")
    if role not in ROLE_LABELS:
        return err("角色非法")
    with session_scope() as db:
        if db.scalars(select(User).where(User.username == username)).first():
            return err("用户名已存在", 409)
        user = User(
            username=username, display_name=display_name, role=role,
            password_hash=hash_password(password),
            menus=body.get("menus", ""), data_scope=body.get("data_scope", ""),
            enabled=bool(body.get("enabled", True)),
        )
        db.add(user)
        db.flush()
        audit(db, actor_name(), "新增用户", display_name, f"角色={ROLE_LABELS[role]}")
        from backend.serializers import serialize
        return ok(item=serialize(user)), 201


@bp.put("/users/<int:item_id>")
def update_user(item_id: int):
    body = json_body()
    with session_scope() as db:
        user = db.get(User, item_id)
        if not user:
            return err("用户不存在", 404)
        for key in ("display_name", "menus", "data_scope", "enabled"):
            if key in body:
                setattr(user, key, body[key])
        if "role" in body:
            if body["role"] not in ROLE_LABELS:
                return err("角色非法")
            user.role = body["role"]
        if "enabled" in body and not body["enabled"]:
            user.token_version += 1
        user.updated_at = iso_now()
        audit(db, actor_name(), "修改权限", user.display_name,
              f"角色={ROLE_LABELS.get(user.role, user.role)} · 数据权限={user.data_scope}")
        from backend.serializers import serialize
        return ok(item=serialize(user))


@bp.put("/users/<int:item_id>/password")
def change_password(item_id: int):
    """重置密码后递增 token_version，撤销全部旧登录态。"""
    body = json_body()
    password = str(body.get("password") or "")
    if len(password) < 6:
        return err("密码长度至少 6 位")
    with session_scope() as db:
        user = db.get(User, item_id)
        if not user:
            return err("用户不存在", 404)
        user.password_hash = hash_password(password)
        user.token_version += 1
        user.updated_at = iso_now()
        audit(db, actor_name(), "重置密码", user.display_name, "旧登录态已撤销")
        return ok(message="密码已重置，旧登录态已撤销")


@bp.delete("/users/<int:item_id>")
def delete_user(item_id: int):
    with session_scope() as db:
        user = db.get(User, item_id)
        if not user:
            return err("用户不存在", 404)
        if user.username == "admin":
            return err("内置管理员账号不可删除")
        db.delete(user)
        audit(db, actor_name(), "删除用户", f"用户 #{item_id}", "账号已删除")
        return ok()


@bp.get("/audit")
def list_audit():
    db = get_session()
    return list_response(
        db, AuditLog, ["actor", "action", "target", "result"],
        order_by=AuditLog.id.desc(),
    )
