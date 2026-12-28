"""缺陷类别、YOLO 模型版本、权重上传与 VLM 提示词接口。"""
from __future__ import annotations

import os
import re

from flask import Blueprint, request
from sqlalchemy import select

from backend import cache, storage
from backend.config import config
from backend.db import get_session, session_scope
from backend.orm import Category, ModelVersion, SystemSetting
from backend.routes._helpers import err, json_body, ok, safe_filename
from backend.security import actor_name, audit, check_action_permission, current_user
from backend.serializers import iso_now, list_response, payload, serialize

bp = Blueprint("models", __name__, url_prefix="/api")
PROMPT_KEY = "vlm_prompt"
DEFAULT_PROMPT = (
    "你是道路工程巡检专家。请仔细观察道路巡检画面，仅对确实存在的路面缺陷给出判定；"
    "若画面中没有可认定的道路缺陷，输出 defect_type 为 none、confidence 为 0。"
    "需要输出缺陷在提交图像中的归一化紧致边界框 bbox=[x1,y1,x2,y2]（0~1），严禁框选整张图片。"
)


def _get_prompt(db) -> str:
    row = db.get(SystemSetting, PROMPT_KEY)
    return row.value if row else DEFAULT_PROMPT


# ---------------------------------------------------------------------------
# 缺陷类别
# ---------------------------------------------------------------------------
@bp.get("/categories")
def list_categories():
    return list_response(get_session(), Category, ["name", "code", "enabled"])


@bp.post("/categories")
def create_category():
    body = json_body()
    code = str(body.get("code") or "").strip()
    name = str(body.get("name") or "").strip()
    if not name or not code:
        return err("类别名称与编码为必填项")
    if not re.fullmatch(r"[A-Za-z0-9_]+", code):
        return err("类别编码仅允许字母、数字和下划线")
    with session_scope() as db:
        if db.scalars(select(Category).where(Category.code == code)).first():
            return err("类别编码已存在", 409)
        item = Category(
            code=code, name=name, definition=body.get("definition", ""),
            severity_rules=body.get("severity_rules", ""),
            color=body.get("color", "#2474F5"), enabled=bool(body.get("enabled", True)),
        )
        db.add(item)
        db.flush()
        return ok(item=serialize(item), meta={"source": "mysql"}), 201


@bp.put("/categories/<int:item_id>")
def update_category(item_id: int):
    body = json_body()
    with session_scope() as db:
        item = db.get(Category, item_id)
        if not item:
            return err("缺陷类别不存在", 404)
        for key in ("name", "definition", "severity_rules", "color", "enabled"):
            if key in body:
                setattr(item, key, body[key])
        return ok(item=serialize(item), meta={"source": "mysql"})


@bp.delete("/categories/<int:item_id>")
def delete_category(item_id: int):
    with session_scope() as db:
        item = db.get(Category, item_id)
        if not item:
            return err("缺陷类别不存在", 404)
        db.delete(item)
        return ok(meta={"source": "mysql"})


# ---------------------------------------------------------------------------
# YOLO 模型版本
# ---------------------------------------------------------------------------
@bp.get("/models")
def list_models():
    return list_response(get_session(), ModelVersion, ["name", "version", "file", "enabled", "is_gray"])


@bp.post("/models")
def create_model():
    body = json_body()
    if not body.get("name") or not body.get("version") or not body.get("file"):
        return err("模型名称、版本与权重文件名为必填项")
    filename = safe_filename(str(body["file"]))
    if not filename.lower().endswith(".onnx"):
        return err("仅支持 ONNX 模型文件（.onnx）")
    with session_scope() as db:
        item = ModelVersion(
            name=body["name"], version=body["version"], file=filename,
            params=body.get("params", "-"), size_mb=float(body.get("size_mb", 0) or 0),
            enabled=False, is_gray=bool(body.get("is_gray", False)),
            created_at=iso_now(), prompt_template=body.get("prompt_template") or _get_prompt(db),
            note=body.get("note", ""),
        )
        db.add(item)
        db.flush()
        return ok(item=serialize(item), meta={"source": "mysql"}), 201


@bp.put("/models/<int:item_id>")
def update_model(item_id: int):
    body = json_body()
    with session_scope() as db:
        item = db.get(ModelVersion, item_id)
        if not item:
            return err("模型版本不存在", 404)
        for key in ("name", "version", "params", "note", "prompt_template", "is_gray"):
            if key in body:
                setattr(item, key, body[key])
        return ok(item=serialize(item), meta={"source": "mysql"})


@bp.delete("/models/<int:item_id>")
def delete_model(item_id: int):
    if not check_action_permission(current_user(), "删除模型"):
        return err("当前角色无权删除模型", 403)
    with session_scope() as db:
        item = db.get(ModelVersion, item_id)
        if not item:
            return err("模型版本不存在", 404)
        if item.enabled:
            return err("请先停用该模型再删除", 409)
        if item.object_key:
            storage.remove(item.object_key)
        audit(db, actor_name(), "删除模型", f"{item.name} {item.version}", "已删除模型版本记录")
        db.delete(item)
        return ok(meta={"source": "mysql"})


def _onnx_error(raw: bytes) -> str | None:
    """校验上传/绑定的文件是否为可解析的 ONNX 模型，阻止占位或损坏文件进入推理链路。"""
    if len(raw) < 64:
        return "ONNX 文件过小或为空，疑似占位文件"
    try:
        import io
        import onnx
        model = onnx.load(io.BytesIO(raw))
        onnx.checker.check_model(model)
    except Exception as exc:  # noqa: BLE001
        return f"ONNX 文件解析失败：{type(exc).__name__}: {str(exc)[:160]}"
    return None


@bp.post("/models/<int:item_id>/upload")
def upload_weights(item_id: int):
    if not check_action_permission(current_user(), "替换权重"):
        return err("当前角色无权替换模型权重", 403)
    file = request.files.get("file")
    filename = safe_filename(file.filename if file else "")
    if not filename.lower().endswith(".onnx"):
        return err("仅支持上传 ONNX 模型文件（.onnx）")
    raw = file.read()
    if len(raw) > config.max_upload_bytes:
        return err("权重文件超过大小上限", 413)
    onnx_err = _onnx_error(raw)
    if onnx_err:
        return err(onnx_err)
    with session_scope() as db:
        item = db.get(ModelVersion, item_id)
        if not item:
            return err("模型版本不存在", 404)
        key = f"models/{item.id}/{filename}"
        storage.put_bytes(key, raw, "application/octet-stream")
        item.file = filename
        item.object_key = key
        item.size_mb = round(len(raw) / 1024 / 1024, 2)
        audit(db, actor_name(), "替换权重", f"{item.name} {item.version}", f"权重文件={filename} ({key})")
        return ok(item=serialize(item), message="ONNX 模型已写入 MinIO；启动任务时自动加载",
                  meta={"source": "mysql"})


@bp.get("/models/objects")
def list_model_objects():
    """列出 MinIO 中已有的 .onnx 对象，供前端直接选择绑定。"""
    objects = [o for o in storage.list_objects("models/") if o["file"].lower().endswith(".onnx")]
    return ok(items=objects, meta={"source": "minio"})


@bp.post("/models/<int:item_id>/bind")
def bind_existing_object(item_id: int):
    """直接绑定 MinIO 中已存在的 .onnx 对象，无需重复上传本地文件。"""
    if not check_action_permission(current_user(), "替换权重"):
        return err("当前角色无权绑定模型权重", 403)
    object_key = str(json_body().get("object_key") or "").replace("\\", "/").lstrip("/")
    if ".." in object_key.split("/") or not object_key.lower().endswith(".onnx") or not storage.exists(object_key):
        return err("所选 MinIO 对象不存在或不是 .onnx 文件")
    onnx_err = _onnx_error(storage.get_bytes(object_key))
    if onnx_err:
        return err(onnx_err)
    with session_scope() as db:
        item = db.get(ModelVersion, item_id)
        if not item:
            return err("模型版本不存在", 404)
        item.object_key = object_key
        item.file = object_key.rsplit("/", 1)[-1]
        try:
            item.size_mb = round(storage.client.stat_object(config.minio_bucket, object_key).size / 1024 / 1024, 2)
        except Exception:  # noqa: BLE001
            pass
        audit(db, actor_name(), "绑定已有模型", f"{item.name} {item.version}", f"绑定对象={object_key}")
        return ok(item=serialize(item), message=f"已绑定 MinIO 对象 {object_key}",
                  meta={"source": "mysql"})


@bp.post("/models/<int:item_id>/deactivate")
def deactivate_model(item_id: int):
    """停用当前主版本（不删除记录），以便删除或切换其它版本。"""
    if not check_action_permission(current_user(), "灰度切换"):
        return err("当前角色无权停用模型版本", 403)
    with session_scope() as db:
        item = db.get(ModelVersion, item_id)
        if not item:
            return err("模型版本不存在", 404)
        item.enabled = False
        item.is_gray = False
        audit(db, actor_name(), "停用模型", f"{item.name} {item.version}", "主版本已停用，需重新启用后才能执行任务")
        cache.broadcast_reload("YOLO Worker", f"停用模型版本 {item.version}")
        return ok(item=serialize(item), meta={"source": "mysql"})


@bp.post("/models/<int:item_id>/activate")
def activate_model(item_id: int):
    if not check_action_permission(current_user(), "灰度切换"):
        return err("当前角色无权切换模型版本", 403)
    with session_scope() as db:
        target = db.get(ModelVersion, item_id)
        if not target:
            return err("模型版本不存在", 404)
        filename = safe_filename(target.file)
        if not filename.lower().endswith(".onnx"):
            return err("仅支持启用 ONNX 模型（.onnx）")
        canonical_key = f"models/{target.id}/{filename}"
        if not target.object_key and storage.exists(canonical_key):
            target.object_key = canonical_key
        if not target.object_key or not storage.exists(target.object_key):
            return err("该模型尚未上传 .onnx 模型文件，无法启用")
        onnx_err = _onnx_error(storage.get_bytes(target.object_key))
        if onnx_err:
            return err(f"无法启用损坏的 ONNX 模型：{onnx_err}")
        previous = next((m.version for m in db.scalars(select(ModelVersion)).all() if m.enabled), "-")
        for m in db.scalars(select(ModelVersion)).all():
            m.enabled = m.id == item_id
        target.is_gray = False
        audit(db, actor_name(), "灰度切换", f"{target.name} {target.version}",
              f"主版本由 {previous} 切换至 {target.version}")
        cache.broadcast_reload("YOLO Worker", f"激活模型版本 {target.version}")
        return ok(item=serialize(target), previous=previous, meta={"source": "mysql"})


@bp.get("/models/compare")
def compare_models():
    ids = [int(x) for x in request.args.get("ids", "").split(",") if x.strip().isdigit()]
    db = get_session()
    rows = [serialize(m) for m in db.scalars(select(ModelVersion)).all() if (not ids or m.id in ids)]
    return payload(rows)


@bp.get("/vlm-prompt")
def get_vlm_prompt():
    with session_scope() as db:
        return ok(content=_get_prompt(db), meta={"source": "mysql"})


@bp.put("/vlm-prompt")
def save_vlm_prompt():
    content = str(json_body().get("content") or "").strip()
    if not content:
        return err("提示词不能为空")
    with session_scope() as db:
        row = db.get(SystemSetting, PROMPT_KEY)
        if row:
            row.value = content
            row.updated_at = iso_now()
        else:
            db.add(SystemSetting(key=PROMPT_KEY, value=content, updated_at=iso_now()))
        return ok(content=content, meta={"source": "mysql"})
