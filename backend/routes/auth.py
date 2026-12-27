"""登录、登出与会话查询。"""
from __future__ import annotations

from flask import Blueprint, jsonify, make_response
from sqlalchemy import select

from backend.db import session_scope
from backend.orm import User
from backend.routes._helpers import err, json_body
from backend.security import COOKIE_NAME, ROLE_LABELS, current_user, issue_token, verify_password

bp = Blueprint("auth", __name__, url_prefix="/api")


@bp.post("/login")
def login():
    body = json_body()
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    if not username or not password:
        return err("用户名和密码为必填项"), 400
    with session_scope() as db:
        user = db.scalars(select(User).where(User.username == username)).first()
        if not user or not user.enabled or not verify_password(user.password_hash, password):
            return err("用户名或密码错误，或账号已禁用"), 401
        token = issue_token(user)
        payload = {
            "ok": True, "token": token,
            "user": {"username": user.username, "display_name": user.display_name,
                     "role": user.role, "role_label": ROLE_LABELS.get(user.role, user.role)},
            "demo_mode": False,
        }
    resp = make_response(jsonify(payload))
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="Lax", max_age=86400, path="/")
    return resp


@bp.post("/logout")
def logout():
    user = current_user()
    if user:
        with session_scope() as db:
            row = db.get(User, user.id)
            if row:
                row.token_version += 1
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@bp.get("/session")
def session_info():
    user = current_user()
    if not user:
        return err("未登录或登录已过期"), 401
    return jsonify({
        "user": {"username": user.username, "display_name": user.display_name,
                 "role": user.role, "role_label": ROLE_LABELS.get(user.role, user.role),
                 "menus": user.menus, "data_scope": user.data_scope},
        "demo_mode": False,
    })
