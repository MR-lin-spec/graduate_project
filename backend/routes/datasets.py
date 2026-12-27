"""检测数据管理：图片/压缩包/视频/RTSP 上传、EXIF/GPS 解析与元数据维护。"""
from __future__ import annotations

import os

from flask import Blueprint, request
from sqlalchemy import select

from backend import storage
from backend.config import config
from backend.db import get_session, session_scope
from backend.orm import Dataset, Task
from backend.pipeline import IMAGE_EXTS, VIDEO_EXTS, parse_dataset
from backend.routes._helpers import err, json_body, ok, safe_filename
from backend.security import actor_name, audit, check_action_permission, current_user, in_data_scope
from backend.serializers import iso_now, list_response, serialize

bp = Blueprint("datasets", __name__, url_prefix="/api")
ALLOWED_EXT = IMAGE_EXTS | VIDEO_EXTS | {".zip"}


def _linked_task_names(db, dataset_id: int) -> list[str]:
    return [t.name for t in db.scalars(select(Task)).all() if dataset_id in (t.data_ids or [])]


@bp.get("/datasets")
def list_datasets():
    user = current_user()
    return list_response(
        get_session(), Dataset,
        ["name", "kind", "status", "road_name", "route_code", "stake", "linked_tasks"],
        predicate=lambda x: in_data_scope(user, x.get("road_name", ""), x.get("name", "")),
    )


@bp.post("/datasets")
def create_dataset():
    user = current_user()
    file = request.files.get("file")
    body = request.form.to_dict() if request.is_json is False else json_body()
    filename = safe_filename(file.filename if file else str(body.get("name") or ""))
    if not filename:
        return err("文件名不能为空")
    if filename.startswith("rtsp://"):
        kind = "rtsp"
    else:
        ext = os.path.splitext(filename)[1].lower()
        if ext not in ALLOWED_EXT:
            return err(f"不支持的文件类型 {ext or '（无后缀）'}；仅支持图片、压缩包、MP4/AVI/MOV 或 RTSP")
        kind = "video" if ext in VIDEO_EXTS else "image"
    data = file.read() if file else b""
    if len(data) > config.max_upload_bytes:
        return err("上传文件超过大小上限", 413)
    with session_scope() as db:
        if db.scalars(select(Dataset).where(Dataset.name == filename)).first():
            return err(f"检测到重复文件：{filename}", 409, duplicate=True)
        item = Dataset(
            name=filename, kind=kind, road_name=body.get("road_name", ""),
            route_code=body.get("route_code", ""), stake=body.get("stake", ""),
            lane=body.get("lane", ""), direction=body.get("direction", ""),
            gps=body.get("gps", ""), captured_at=body.get("captured_at") or iso_now(),
            status="processing", created_at=iso_now(), updated_at=iso_now(),
        )
        db.add(item)
        db.flush()
        if kind == "rtsp":
            item.status = "offline"
            item.error = "RTSP 扩展数据源已登记，待摄像头连通性探测"
            item.exif = "扩展数据源（可选）"
        elif file:
            parse_dataset(item, data)
            if item.status == "failed" and item.duration > config.max_video_seconds:
                item.error = f"视频时长超过 {config.max_video_seconds} 秒限制"
        else:
            item.status = "parsed"
            item.exif = "仅元数据登记，未上传文件内容"
            item.file_size = "0.0 MB"
        try:
            linked = _linked_task_names(db, item.id)
        except Exception:  # noqa: BLE001
            linked = []
        out = serialize(item)
        out["linked_tasks"] = "、".join(linked)
        return ok(item=out, notice="已写入对象存储并完成真实解析" if file else "仅登记元数据",
                  meta={"source": "mysql"}), 201


@bp.put("/datasets/<int:item_id>")
def update_dataset(item_id: int):
    body = json_body()
    with session_scope() as db:
        item = db.get(Dataset, item_id)
        if not item:
            return err("检测数据不存在", 404)
        for key in ("name", "road_name", "route_code", "stake", "lane", "direction", "gps", "captured_at"):
            if key in body:
                setattr(item, key, body[key])
        item.updated_at = iso_now()
        out = serialize(item)
        out["linked_tasks"] = "、".join(_linked_task_names(db, item.id))
        return ok(item=out, meta={"source": "mysql"})


@bp.delete("/datasets/<int:item_id>")
def delete_dataset(item_id: int):
    if not check_action_permission(current_user(), "删除数据"):
        return err("当前角色无权删除检测数据", 403)
    with session_scope() as db:
        item = db.get(Dataset, item_id)
        if not item:
            return err("检测数据不存在", 404)
        linked = _linked_task_names(db, item_id)
        if linked:
            return err(f"已关联任务「{'、'.join(linked)}」，请先解除关联后再删除", 409)
        if item.object_key:
            storage.remove(item.object_key)
        audit(db, actor_name(), "删除数据", item.name, "未关联任务，对象存储文件已清理")
        db.delete(item)
        return ok(meta={"source": "mysql"})
