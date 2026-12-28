"""评定规范 PDF 上传、规则库与任务绑定接口。"""
from __future__ import annotations

import os

from flask import Blueprint, request
from sqlalchemy import delete, select

from backend import storage
from backend.config import config
from backend.db import get_session, session_scope
from backend.orm import Rule, Standard
from backend.routes._helpers import err, json_body, ok, safe_filename
from backend.security import actor_name, audit, check_action_permission, current_user
from backend.serializers import iso_now, list_response, payload, serialize

bp = Blueprint("standards", __name__, url_prefix="/api")


@bp.get("/standards")
def list_standards():
    return payload([serialize(x) for x in get_session().scalars(select(Standard)).all()])


@bp.get("/standards/rules")
def list_rules():
    return list_response(get_session(), Rule, ["code", "title", "status", "severity_basis"])


@bp.post("/standards")
def upload_standard():
    file = request.files.get("file")
    filename = safe_filename(file.filename if file else "")
    if not filename.lower().endswith(".pdf"):
        return err("仅支持上传 PDF 评定规范文档")
    raw = file.read()
    if len(raw) > config.max_upload_bytes:
        return err("PDF 文件超过大小上限", 413)
    with session_scope() as db:
        item = Standard(
            name=filename, size=f"{round(len(raw) / 1024)} KB",
            status="processing", updated_at=iso_now(), created_at=iso_now(),
        )
        db.add(item)
        db.flush()
        item.object_key = storage.put_bytes(f"standards/{item.id}/{filename}", raw, "application/pdf")
        return ok(item=serialize(item),
                  notice="PDF 已写入对象存储；点击「进度」订阅 SSE 执行真实解析",
                  meta={"source": "mysql"}), 201


@bp.delete("/standards/<int:item_id>")
def delete_standard(item_id: int):
    if not check_action_permission(current_user(), "删除规范"):
        return err("当前角色无权删除规范文档", 403)
    with session_scope() as db:
        item = db.get(Standard, item_id)
        if not item:
            return err("规范文档不存在", 404)
        if item.object_key:
            storage.remove(item.object_key)
        db.execute(delete(Rule).where(Rule.doc_id == item_id))
        audit(db, actor_name(), "删除规范", item.name, "文档与规则已删除")
        db.delete(item)
        return ok(meta={"source": "mysql"})


@bp.delete("/standards/rules/<int:item_id>")
def delete_rule(item_id: int):
    if not check_action_permission(current_user(), "删除规范"):
        return err("当前角色无权删除规则", 403)
    with session_scope() as db:
        item = db.get(Rule, item_id)
        if not item:
            return err("规则不存在", 404)
        audit(db, actor_name(), "删除规则", item.code or f"#{item_id}", item.title)
        db.delete(item)
        return ok(meta={"source": "mysql"})


@bp.post("/standards/rules/batch")
def batch_rules():
    if not check_action_permission(current_user(), "删除规范"):
        return err("当前角色无权删除规则", 403)
    try:
        ids = [int(x) for x in json_body().get("ids", [])]
    except (TypeError, ValueError):
        return err("ids 格式非法")
    if not ids:
        return err("请选择规则")
    with session_scope() as db:
        rows = db.scalars(select(Rule).where(Rule.id.in_(ids))).all()
        for r in rows:
            db.delete(r)
        audit(db, actor_name(), "批量删除规则", f"{len(rows)} 条规则", f"IDS={','.join(map(str, ids[:20]))}")
        return ok(deleted=len(rows), meta={"source": "mysql"})


@bp.post("/standards/<int:item_id>/bind")
def bind_standard(item_id: int):
    body = json_body()
    with session_scope() as db:
        item = db.get(Standard, item_id)
        if not item:
            return err("规范文档不存在", 404)
        item.bound_tasks = "、".join(str(t) for t in body.get("tasks", []))
        item.updated_at = iso_now()
        return ok(item=serialize(item), meta={"source": "mysql"})
