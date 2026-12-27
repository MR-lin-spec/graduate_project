"""巡检检测任务：配置、校验、启停、Redis 调度与阶段进度。"""
from __future__ import annotations

from flask import Blueprint
from sqlalchemy import select

from backend import cache, storage
from backend.config import config
from backend.db import get_session, session_scope
from backend.orm import Dataset, ModelVersion, Task
from backend.pipeline import STAGES
from backend.routes._helpers import err, json_body, ok, safe_filename
from backend.security import actor_name, audit, check_action_permission, current_user, in_data_scope
from backend.serializers import iso_now, list_response, serialize

bp = Blueprint("tasks", __name__, url_prefix="/api")
MODES = {"yolo_only", "yolo_crop_vlm", "yolo_full_vlm", "temporal_vlm"}


def _validate(body: dict, db) -> str | None:
    if not body.get("name"):
        return "任务名称为必填项"
    if not body.get("data_ids"):
        return "至少选择一项检测数据"
    if body.get("mode") and body["mode"] not in MODES:
        return "分析模式非法"
    try:
        yolo_t = float(body.get("yolo_threshold", 0.35))
        vlm_t = float(body.get("vlm_threshold", 0.65))
    except (TypeError, ValueError):
        return "阈值必须为数字"
    if not (0 <= yolo_t <= 1 and 0 <= vlm_t <= 1):
        return "阈值必须在 0 到 1 之间"
    if body.get("model_id"):
        model = db.get(ModelVersion, int(body["model_id"]))
        if not model or not model.enabled:
            return "所选 YOLO 模型不存在或未启用"
    return None


def _weight_ready(model: ModelVersion) -> bool:
    from pathlib import Path
    filename = safe_filename(model.file)
    if not filename.lower().endswith(".onnx"):
        return False
    if (Path(config.weights_dir) / filename).exists():
        return True
    object_key = model.object_key or f"models/{model.id}/{filename}"
    return storage.exists(object_key)


@bp.get("/tasks")
def list_tasks():
    user = current_user()
    return list_response(
        get_session(), Task,
        ["name", "status", "mode", "model_version", "data_names", "degraded"],
        predicate=lambda x: in_data_scope(user, "", x.get("name", "")),
        extra={"stages": [{"key": k, "label": label} for k, label in STAGES]},
    )


@bp.post("/tasks")
def create_task():
    body = json_body()
    with session_scope() as db:
        error = _validate(body, db)
        if error:
            return err(error)
        try:
            data_ids = [int(x) for x in body["data_ids"]]
        except (TypeError, ValueError):
            return err("data_ids 格式非法")
        datasets = [db.get(Dataset, did) for did in data_ids]
        datasets = [d for d in datasets if d]
        if not datasets:
            return err("所选检测数据不存在")
        model = db.get(ModelVersion, int(body["model_id"]))
        item = Task(
            name=body["name"], data_ids=data_ids,
            data_names=f"{datasets[0].name} 等 {len(datasets)} 项" if len(datasets) > 1 else datasets[0].name,
            category_ids=[int(x) for x in body.get("category_ids", []) if str(x).isdigit()],
            model_id=model.id, model_version=model.version,
            mode=body.get("mode", "yolo_crop_vlm"), vlm_enabled=bool(body.get("vlm_enabled", True)),
            yolo_threshold=float(body.get("yolo_threshold", 0.35)),
            vlm_threshold=float(body.get("vlm_threshold", 0.65)),
            low_conf_review=bool(body.get("low_conf_review", True)),
            roi=body.get("roi") or [], frame_interval=int(body.get("frame_interval", 10) or 10),
            temporal_window=int(body.get("temporal_window", 5) or 5),
            rag_enabled=bool(body.get("rag_enabled", False)),
            evidence_video=bool(body.get("evidence_video", False)),
            status="waiting", stage_index=0, progress=0, degraded=False,
            data_count=len(datasets), defect_count=0,
            created_at=iso_now(), updated_at=iso_now(),
        )
        db.add(item)
        db.flush()
        return ok(item=serialize(item), meta={"source": "mysql"}), 201


@bp.put("/tasks/<int:item_id>")
def update_task(item_id: int):
    body = json_body()
    with session_scope() as db:
        item = db.get(Task, item_id)
        if not item:
            return err("任务不存在", 404)
        merged = serialize(item)
        merged.update(body)
        error = _validate(merged, db)
        if error:
            return err(error)
        for key in ("name", "mode", "vlm_enabled", "yolo_threshold", "vlm_threshold", "low_conf_review",
                    "roi", "frame_interval", "temporal_window", "rag_enabled", "evidence_video", "data_ids"):
            if key in body:
                setattr(item, key, body[key])
        if "model_id" in body:
            model = db.get(ModelVersion, int(body["model_id"]))
            if model:
                item.model_id, item.model_version = model.id, model.version
        item.updated_at = iso_now()
        return ok(item=serialize(item), meta={"source": "mysql"})


@bp.delete("/tasks/<int:item_id>")
def delete_task(item_id: int):
    if not check_action_permission(current_user(), "删除任务"):
        return err("当前角色无权删除任务", 403)
    with session_scope() as db:
        item = db.get(Task, item_id)
        if not item:
            return err("任务不存在", 404)
        audit(db, actor_name(), "删除任务", item.name, "任务记录已删除")
        db.delete(item)
        return ok(meta={"source": "mysql"})


@bp.post("/tasks/<int:item_id>/action")
def task_action(item_id: int):
    action = json_body().get("action")
    if action not in ("start", "pause", "cancel", "retry"):
        return err("非法任务操作")
    with session_scope() as db:
        item = db.get(Task, item_id)
        if not item:
            return err("任务不存在", 404)
        if action in ("start", "retry"):
            if not item.data_ids:
                return err("无检测数据，无法启动任务")
            model = db.get(ModelVersion, item.model_id)
            if not model or not model.enabled:
                return err("YOLO 模型不可用，无法启动任务")
            if not _weight_ready(model):
                return err("ONNX 模型文件未上传，无法启动任务")
            item.status, item.stage_index, item.progress, item.degraded, item.error = "parsing", 1, 5, False, ""
            item.updated_at = iso_now()
            cache.enqueue_task(item.id)
            cache.publish(cache.task_channel(item.id), {
                "type": "stage", "index": 1, "total": len(STAGES), "key": "parsing",
                "label": "文件解析", "done": True, "progress": 5,
            })
        elif action == "pause":
            item.status = "paused"
            item.updated_at = iso_now()
        else:
            item.status, item.stage_index, item.progress = "canceled", 0, 0
            item.updated_at = iso_now()
        label = {"start": "启动", "retry": "重试", "pause": "暂停", "cancel": "取消"}[action]
        audit(db, actor_name(), f"任务{label}", item.name,
              f"状态={item.status} · 模型={item.model_version}")
        return ok(item=serialize(item), meta={"source": "mysql"})


@bp.get("/tasks/<int:item_id>/progress")
def task_progress(item_id: int):
    db = get_session()
    item = db.get(Task, item_id)
    if not item:
        return err("任务不存在", 404)
    stages = [{"key": k, "label": label, "done": idx <= item.stage_index}
              for idx, (k, label) in enumerate(STAGES)]
    return ok(task=serialize(item), stages=stages, meta={"source": "mysql"})
