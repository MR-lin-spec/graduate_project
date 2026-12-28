"""ORM 对象 → 前端 JSON 契约序列化与统一筛选分页。"""
from __future__ import annotations

import time
from typing import Any, Callable

from flask import jsonify, request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.orm import (
    AuditLog, Category, ChatMessage, ChatSession, Dataset, Defect, Evaluation,
    FeedbackSample, ModelVersion, Report, Rule, Standard, Task, User,
)


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def meta(source: str = "mysql", **extra) -> dict:
    out = {"source": source, "updated_at": iso_now()}
    out.update(extra)
    return out


def _user(u: User) -> dict:
    return {
        "id": u.id, "username": u.username, "display_name": u.display_name,
        "role": u.role, "menus": u.menus, "data_scope": u.data_scope,
        "enabled": bool(u.enabled), "updated_at": u.updated_at.isoformat(timespec="seconds") if u.updated_at else "",
    }


def _dataset(d: Dataset) -> dict:
    return {
        "id": d.id, "name": d.name, "kind": d.kind, "object_key": d.object_key,
        "road_name": d.road_name, "route_code": d.route_code, "stake": d.stake,
        "lane": d.lane, "direction": d.direction, "gps": d.gps, "captured_at": d.captured_at,
        "file_size": d.file_size, "duration": d.duration, "width": d.width, "height": d.height,
        "exif": d.exif, "frames": d.frames, "status": d.status, "error": d.error,
        "linked_tasks": "", "created_at": d.created_at, "updated_at": d.updated_at,
    }


def _category(c: Category) -> dict:
    return {
        "id": c.id, "code": c.code, "name": c.name, "definition": c.definition,
        "severity_rules": c.severity_rules, "color": c.color, "enabled": bool(c.enabled),
    }


def _model(m: ModelVersion) -> dict:
    return {
        "id": m.id, "name": m.name, "version": m.version, "file": m.file,
        "object_key": m.object_key, "params": m.params, "size_mb": m.size_mb,
        "map50": m.map50, "precision": m.precision, "recall": m.recall,
        "fps": m.fps, "latency_ms": m.latency_ms, "vlm_agreement": m.vlm_agreement,
        "gpu_mem_mb": m.gpu_mem_mb, "enabled": bool(m.enabled), "is_gray": bool(m.is_gray),
        "created_at": m.created_at, "prompt_template": m.prompt_template, "note": m.note,
    }


def _task(t: Task) -> dict:
    return {
        "id": t.id, "name": t.name, "data_ids": t.data_ids or [], "data_names": t.data_names,
        "category_ids": t.category_ids or [], "model_id": t.model_id, "model_version": t.model_version,
        "mode": t.mode, "vlm_enabled": bool(t.vlm_enabled),
        "yolo_threshold": t.yolo_threshold, "vlm_threshold": t.vlm_threshold,
        "low_conf_review": bool(t.low_conf_review), "roi": t.roi or [],
        "frame_interval": t.frame_interval, "temporal_window": t.temporal_window,
        "rag_enabled": bool(t.rag_enabled), "evidence_video": bool(t.evidence_video),
        "status": t.status, "stage_index": t.stage_index, "progress": t.progress,
        "degraded": bool(t.degraded), "data_count": t.data_count, "defect_count": t.defect_count,
        "error": t.error, "created_at": t.created_at, "updated_at": t.updated_at,
    }


def _defect(d: Defect) -> dict:
    return {
        "id": d.id, "task_id": d.task_id, "task_name": d.task_name,
        "data_id": d.data_id, "data_name": d.data_name,
        "category_code": d.category_code, "category_name": d.category_name,
        "severity": d.severity, "yolo_conf": d.yolo_conf, "vlm_conf": d.vlm_conf,
        "vlm_judged": bool(d.vlm_judged), "degraded": bool(d.degraded),
        "review_status": d.review_status, "reviewed_by": d.reviewed_by,
        "reviewed_at": d.reviewed_at, "remark": d.remark,
        "geometry": {
            "bbox": d.bbox or [], "length_m": d.length_m, "width_m": d.width_m,
            "area_m2": d.area_m2, "roi_ratio": d.roi_ratio,
        },
        "location": {
            "road_name": d.road_name, "route_code": d.route_code, "stake": d.stake,
            "lane": d.lane, "direction": d.direction, "gps": d.gps, "captured_at": d.captured_at,
        },
        "evidence": d.evidence or {},
        "model_version": d.model_version, "params_snapshot": d.params_snapshot,
        "reasoning": d.reasoning, "frame_time": d.frame_time, "track_id": d.track_id,
        "is_false_positive": bool(d.is_false_positive), "created_at": d.created_at,
    }


def _standard(s: Standard) -> dict:
    return {
        "id": s.id, "name": s.name, "size": s.size, "object_key": s.object_key,
        "chunks": s.chunks, "rules": s.rules, "status": s.status, "error": s.error,
        "bound_tasks": s.bound_tasks, "updated_at": s.updated_at,
    }


def _rule(r: Rule) -> dict:
    return {
        "id": r.id, "doc_id": r.doc_id, "code": r.code, "title": r.title,
        "content": r.content, "severity_basis": r.severity_basis, "status": r.status,
    }


def _evaluation(e: Evaluation) -> dict:
    return {
        "id": e.id, "model_id": e.model_id, "version": e.version, "dataset": e.dataset,
        "precision": e.precision, "recall": e.recall, "map50": e.map50,
        "vlm_agreement": e.vlm_agreement, "latency_ms": e.latency_ms, "fps": e.fps,
        "size_mb": e.size_mb, "params": e.params, "gpu_mem_mb": e.gpu_mem_mb,
        "false_positive_samples": e.false_positive_samples, "status": e.status,
        "created_at": e.created_at,
    }


def _report(r: Report) -> dict:
    return {
        "id": r.id, "name": r.name, "scope": r.scope, "format": r.format,
        "defect_count": r.defect_count, "severe_count": r.severe_count,
        "model_version": r.model_version, "created_at": r.created_at,
        "created_by": r.created_by, "object_key": r.object_key,
    }


def _audit(a: AuditLog) -> dict:
    return {
        "id": a.id, "time": a.time, "actor": a.actor, "action": a.action,
        "target": a.target, "detail": a.detail, "result": a.result,
    }


def _session(s: ChatSession) -> dict:
    return {"id": s.id, "title": s.title, "mode": s.mode, "updated_at": s.updated_at}


def _message(m: ChatMessage) -> dict:
    return {"role": m.role, "content": m.content, "time": m.time}


def _sample(s: FeedbackSample) -> dict:
    return {
        "id": s.id, "defect_id": s.defect_id, "category_code": s.category_code,
        "severity": s.severity, "is_false_positive": bool(s.is_false_positive),
        "object_key": s.object_key, "remark": s.remark, "created_at": s.created_at,
    }


SERIALIZERS: dict[type, Callable[[Any], dict]] = {
    User: _user, Dataset: _dataset, Category: _category, ModelVersion: _model,
    Task: _task, Defect: _defect, Standard: _standard, Rule: _rule,
    Evaluation: _evaluation, Report: _report, AuditLog: _audit,
    ChatSession: _session, ChatMessage: _message, FeedbackSample: _sample,
}


def serialize(obj: Any) -> dict:
    return SERIALIZERS[type(obj)](obj)


def get_field(item: dict, path: str):
    cur: Any = item
    for part in path.split("."):
        if not isinstance(cur, dict):
            return ""
        cur = cur.get(part, "")
    return cur if cur is not None else ""


def filter_paginate(items: list[dict], allowed_fields: list[str]) -> tuple[list[dict], int, int, int]:
    """与前端演示路由保持一致的 q / 精确筛选 / limit / page / page_size 语义。"""
    q = (request.args.get("q") or "").strip().lower()
    try:
        page = max(1, int(request.args.get("page", 1) or 1))
        page_size = max(1, min(100, int(request.args.get("page_size", 20) or 20)))
    except ValueError:
        page, page_size = 1, 20

    filtered = []
    for item in items:
        if q and not any(q in str(get_field(item, f)).lower() for f in allowed_fields):
            continue
        matched = True
        for field in allowed_fields:
            val = request.args.get(field)
            if val is not None and val != "":
                exact_key = field.split(".")[-1]
                if str(get_field(item, field)).lower() != val.lower() and str(item.get(exact_key, "")).lower() != val.lower():
                    matched = False
                    break
        if matched:
            filtered.append(item)

    limit = request.args.get("limit")
    if limit:
        try:
            filtered = filtered[:max(1, min(100, int(limit)))]
        except ValueError:
            pass
        return filtered, len(filtered), 1, page_size
    start = (page - 1) * page_size
    return filtered[start:start + page_size], len(filtered), page, page_size


def list_response(db: Session, model, allowed_fields: list[str],
                  predicate=None, extra: dict | None = None, order_by=None):
    stmt = select(model)
    if order_by is not None:
        stmt = stmt.order_by(order_by)
    rows = list(db.scalars(stmt).all())
    items = [serialize(r) for r in rows]
    if predicate:
        items = [x for x in items if predicate(x)]
    page_items, total, page, page_size = filter_paginate(items, allowed_fields)
    out = {
        "items": page_items, "total": total, "page": page, "page_size": page_size,
        "meta": meta(),
    }
    if extra:
        out.update(extra)
    return jsonify(out)


def payload(items: list, **extra):
    out = {"items": items, "total": len(items), "meta": meta()}
    out.update(extra)
    return jsonify(out)
