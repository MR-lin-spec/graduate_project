"""缺陷记录、人工复核、误报样本回流与叠加预览接口。"""
from __future__ import annotations

from flask import Blueprint, request
from sqlalchemy import select

from backend.db import get_session, session_scope
from backend.orm import Dataset, Defect, FeedbackSample, Task
from backend.routes._helpers import err, json_body, ok
from backend.security import actor_name, audit, check_action_permission, current_user, in_data_scope
from backend.serializers import iso_now, list_response, serialize

bp = Blueprint("defects", __name__, url_prefix="/api")
REVIEW_STATUSES = {"pending", "confirmed", "corrected", "false_positive"}
BATCH_ACTIONS = {"confirm", "false_positive", "export_samples", "delete"}


def _feedback(db, defect: Defect, is_fp: bool) -> FeedbackSample:
    sample = FeedbackSample(
        defect_id=defect.id, category_code=defect.category_code,
        severity=defect.severity, is_false_positive=is_fp,
        object_key=(defect.evidence or {}).get("crop", ""),
        remark=defect.remark or ("误报回流" if is_fp else "复核确认回流"),
        created_at=iso_now(),
    )
    db.add(sample)
    return sample


@bp.get("/defects")
def list_defects():
    user = current_user()
    resp = list_response(
        get_session(), Defect,
        ["id", "task_id", "category_code", "category_name", "severity", "review_status",
         "degraded", "location.road_name", "location.stake", "data_name", "task_name", "model_version"],
        predicate=lambda x: in_data_scope(user, x.get("location", {}).get("road_name", ""), x.get("task_name", "")),
    )
    defect_id = request.args.get("id")
    if defect_id:
        data = resp.get_json()
        data["items"] = [x for x in data["items"] if str(x["id"]) == defect_id]
        data["total"] = len(data["items"])
        return ok(**data)
    return resp


@bp.put("/defects/<int:item_id>")
def review_defect(item_id: int):
    if not check_action_permission(current_user(), "复核确认"):
        return err("当前角色无权复核缺陷", 403)
    body = json_body()
    with session_scope() as db:
        item = db.get(Defect, item_id)
        if not item:
            return err("缺陷记录不存在", 404)
        review = body.get("review_status", item.review_status)
        if review not in REVIEW_STATUSES:
            return err("复核状态非法")
        changes = []
        for key in ("category_code", "category_name", "severity"):
            if key in body and body[key] != getattr(item, key):
                setattr(item, key, body[key])
                changes.append(f"{key}={body[key]}")
        if "remark" in body:
            item.remark = str(body["remark"])
        item.review_status = review
        item.is_false_positive = review == "false_positive"
        item.reviewed_by = actor_name() if review != "pending" else ""
        item.reviewed_at = iso_now() if review != "pending" else ""
        action = {"confirmed": "复核确认", "corrected": "修正复核",
                  "false_positive": "标记误报", "pending": "重新打开"}[review]
        if review in ("confirmed", "corrected", "false_positive"):
            _feedback(db, item, is_fp=review == "false_positive")
        audit(db, actor_name(), action, f"缺陷 #{item_id}",
              ("；".join(changes) or "保持原判定") + (f"；备注={item.remark}" if item.remark else ""))
        return ok(item=serialize(item), meta={"source": "mysql"})


@bp.delete("/defects/<int:item_id>")
def delete_defect(item_id: int):
    if not check_action_permission(current_user(), "删除缺陷"):
        return err("当前角色无权删除缺陷", 403)
    with session_scope() as db:
        item = db.get(Defect, item_id)
        if not item:
            return err("缺陷记录不存在", 404)
        audit(db, actor_name(), "删除缺陷", f"缺陷 #{item_id}", "删除单条缺陷记录")
        db.delete(item)
        return ok(meta={"source": "mysql"})


@bp.post("/defects/batch")
def batch_defects():
    body = json_body()
    try:
        ids = [int(x) for x in body.get("ids", [])]
    except (TypeError, ValueError):
        return err("ids 格式非法")
    action = body.get("action")
    if not ids or action not in BATCH_ACTIONS:
        return err("请选择缺陷并指定合法批量操作")
    action_perm = {"confirm": "复核确认", "false_positive": "复核确认",
                   "export_samples": "样本回流", "delete": "删除缺陷"}[action]
    if not check_action_permission(current_user(), action_perm):
        return err("当前角色无权执行该批量操作", 403)
    with session_scope() as db:
        rows = [d for d in db.scalars(select(Defect).where(Defect.id.in_(ids))).all()]
        if action == "delete":
            for d in rows:
                db.delete(d)
        else:
            for d in rows:
                if action == "confirm":
                    d.review_status, d.is_false_positive = "confirmed", False
                elif action == "false_positive":
                    d.review_status, d.is_false_positive = "false_positive", True
                if action in ("confirm", "false_positive"):
                    d.reviewed_by, d.reviewed_at = actor_name(), iso_now()
                if action in ("false_positive", "export_samples"):
                    _feedback(db, d, is_fp=d.is_false_positive)
        label = {"confirm": "批量复核确认", "false_positive": "批量标记误报",
                 "export_samples": "样本回流", "delete": "批量删除"}[action]
        audit(db, actor_name(), label, f"{len(rows)} 条缺陷", f"IDS={','.join(map(str, ids[:20]))}")
        return ok(affected=len(rows), meta={"source": "mysql"})


@bp.get("/preview")
def preview():
    data_id = request.args.get("data_id")
    task_id = request.args.get("task_id")
    user = current_user()
    db = get_session()
    datasets = [d for d in db.scalars(select(Dataset)).all() if in_data_scope(user, d.road_name, d.name)]
    dataset = next((d for d in datasets if str(d.id) == str(data_id)), datasets[0] if datasets else None)
    tasks = list(db.scalars(select(Task).order_by(Task.id.desc())).all())
    defects = [d for d in db.scalars(select(Defect)).all() if in_data_scope(user, d.road_name, d.task_name)]
    # 严格按当前图片过滤，换图后绝不混入其他图片的缺陷框
    items = [x for x in defects
             if dataset and x.data_id == dataset.id
             and (not task_id or str(x.task_id) == str(task_id))]
    items.sort(key=lambda x: x.id, reverse=True)

    # ROI 与巡检任务同步：显式 task_id > 产出该图缺陷的任务 > 最近包含该图的任务 > 默认
    task = next((t for t in tasks if str(t.id) == str(task_id)), None) if task_id else None
    roi, roi_source = [[0.05, 0.1], [0.95, 0.9]], "default"
    if task is not None:
        roi, roi_source = (task.roi or [[0, 0], [1, 1]]), "task"
    elif items:
        owner = next((t for t in tasks if t.id == items[0].task_id), None)
        if owner:
            roi, roi_source = (owner.roi or [[0, 0], [1, 1]]), "task"
    if roi_source != "task" and dataset:
        owner = next((t for t in tasks if dataset.id in (t.data_ids or [])), None)
        if owner:
            roi, roi_source = (owner.roi or [[0, 0], [1, 1]]), "task"
    return ok(
        dataset=serialize(dataset) if dataset else {},
        task_id=task.id if task else (items[0].task_id if items else None),
        roi=roi, roi_source=roi_source,
        defects=[serialize(x) for x in items[:12]],
        video_duration=(dataset.duration or 96) if dataset else 0,
        meta={"source": "mysql", "updated_at": iso_now()},
    )
