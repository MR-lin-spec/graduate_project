"""数据集与模型版本评估接口。"""
from __future__ import annotations

from flask import Blueprint
from sqlalchemy import select

from backend.db import get_session, session_scope
from backend.orm import Defect, Evaluation, FeedbackSample, ModelVersion
from backend.routes._helpers import err, json_body, ok
from backend.security import actor_name, audit, check_action_permission, current_user
from backend.serializers import iso_now, payload, serialize

bp = Blueprint("evaluation", __name__, url_prefix="/api")


def _sample_stats(db) -> dict:
    defects = list(db.scalars(select(Defect)).all())
    return {
        "confirmed": sum(1 for d in defects if d.review_status in ("confirmed", "corrected")),
        "false_positive": sum(1 for d in defects if d.is_false_positive),
        "pending": sum(1 for d in defects if d.review_status == "pending"),
        "feedback_total": len(db.scalars(select(FeedbackSample)).all()),
    }


@bp.get("/evaluation")
def list_evaluation():
    db = get_session()
    items = [serialize(e) for e in db.scalars(select(Evaluation).order_by(Evaluation.id.desc())).all()]
    return payload(items, samples=_sample_stats(db))


@bp.post("/evaluation/run")
def run_evaluation():
    body = json_body()
    try:
        model_id = int(body.get("model_id", 0))
    except (TypeError, ValueError):
        return err("model_id 格式非法")
    dataset = str(body.get("dataset") or "复核反馈样本集")
    with session_scope() as db:
        model = db.get(ModelVersion, model_id)
        if not model:
            return err("模型版本不存在", 404)
        defects = [d for d in db.scalars(select(Defect).where(Defect.model_version == model.version)).all()]
        confirmed = sum(1 for d in defects if d.review_status in ("confirmed", "corrected"))
        fp = sum(1 for d in defects if d.is_false_positive)
        judged = [d for d in defects if d.vlm_judged]
        agreement = sum(1 for d in judged if d.review_status in ("confirmed", "corrected")) / len(judged) if judged else model.vlm_agreement
        precision = confirmed / (confirmed + fp) if (confirmed + fp) else model.precision
        recall = confirmed / (confirmed + sum(1 for d in defects if d.review_status == "pending")) if defects else model.recall
        row = Evaluation(
            model_id=model.id, version=model.version, dataset=dataset,
            precision=round(precision, 3), recall=round(recall, 3), map50=model.map50,
            vlm_agreement=round(agreement, 3), latency_ms=model.latency_ms, fps=model.fps,
            size_mb=model.size_mb, params=model.params, gpu_mem_mb=model.gpu_mem_mb,
            false_positive_samples=fp,
            status=f"基于 {len(defects)} 条模型缺陷样本与 {len(db.scalars(select(FeedbackSample)).all())} 条回流样本评估",
            created_at=iso_now(),
        )
        db.add(row)
        db.flush()
        audit(db, actor_name(), "生成评估", f"{model.name} {model.version}", f"数据集={dataset} · {row.status}")
        return ok(item=serialize(row), meta={"source": "mysql"}), 201


@bp.delete("/evaluation/<int:item_id>")
def delete_evaluation(item_id: int):
    if not check_action_permission(current_user(), "删除评估"):
        return err("当前角色无权删除评估记录", 403)
    with session_scope() as db:
        item = db.get(Evaluation, item_id)
        if not item:
            return err("评估记录不存在", 404)
        audit(db, actor_name(), "删除评估", f"#{item_id}", f"{item.version} · {item.dataset}")
        db.delete(item)
        return ok(meta={"source": "mysql"})


@bp.post("/evaluation/batch")
def batch_evaluation():
    if not check_action_permission(current_user(), "删除评估"):
        return err("当前角色无权删除评估记录", 403)
    try:
        ids = [int(x) for x in json_body().get("ids", [])]
    except (TypeError, ValueError):
        return err("ids 格式非法")
    if not ids:
        return err("请选择评估记录")
    with session_scope() as db:
        rows = db.scalars(select(Evaluation).where(Evaluation.id.in_(ids))).all()
        for r in rows:
            db.delete(r)
        audit(db, actor_name(), "批量删除评估", f"{len(rows)} 条记录", f"IDS={','.join(map(str, ids[:20]))}")
        return ok(deleted=len(rows), meta={"source": "mysql"})
