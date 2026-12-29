"""登录、登出与会话查询。"""
from __future__ import annotations

import re

from flask import Blueprint, jsonify, make_response
from sqlalchemy import select

from backend.db import session_scope
from backend.orm import User
from backend.routes._helpers import err, json_body
from backend.serializers import serialize
from backend.security import COOKIE_NAME, ROLE_LABELS, audit, current_user, hash_password, issue_token, verify_password

bp = Blueprint("auth", __name__, url_prefix="/api")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


@bp.post("/login")
def login():
    body = json_body()
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    if not username or not password:
        return err("用户名和密码为必填项"), 400
    with session_scope() as db:
        user = db.scalars(select(User).where(User.username == username)).first()
        if not user:
            return err("用户名不存在，请核对账号或注册新账号", 401)
        if not user.enabled:
            return err("账号已禁用，请联系管理员启用", 401)
        if not verify_password(user.password_hash, password):
            return err("密码错误，请核对；内置账号初始密码见 .env 中 INIT_*_PASSWORD", 401)
        selected_role = str(body.get("role") or "").strip()
        if selected_role and selected_role in ROLE_LABELS and selected_role != user.role:
            return err("所选身份与账号角色不一致，请重新选择身份或账号", 401)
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


@bp.post("/register")
def register():
    """公开注册：可自选身份（管理员/复核员/巡检员），注册成功直接签发登录态。"""
    body = json_body()
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    display_name = str(body.get("display_name") or "").strip() or username
    role = str(body.get("role") or "inspector").strip()
    if not USERNAME_RE.match(username):
        return err("用户名需为 3~32 位字母、数字、下划线、点或连字符")
    if len(password) < 6:
        return err("密码长度至少 6 位")
    if role not in ROLE_LABELS:
        return err("身份非法，仅支持管理员 / 复核员 / 巡检员")
    with session_scope() as db:
        if db.scalars(select(User).where(User.username == username)).first():
            return err(f"用户名「{username}」已存在，请更换用户名（admin / reviewer / inspector 为内置账号）", 409)
        user = User(
            username=username, display_name=display_name[:64], role=role,
            password_hash=hash_password(password),
            menus=body.get("menus", ""), data_scope=body.get("data_scope", ""),
            enabled=True,
        )
        db.add(user)
        db.flush()
        audit(db, "系统", "用户注册", username, f"身份={ROLE_LABELS[role]}")
        token = issue_token(user)
        payload = {
            "ok": True, "token": token, "item": serialize(user),
            "user": {"username": user.username, "display_name": user.display_name,
                     "role": user.role, "role_label": ROLE_LABELS.get(user.role, user.role)},
            "demo_mode": False, "notice": f"注册成功，已以「{ROLE_LABELS[role]}」身份登录",
        }
    resp = make_response(jsonify(payload))
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="Lax", max_age=86400, path="/")
    return resp, 201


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
