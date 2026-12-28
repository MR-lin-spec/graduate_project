"""巡检报告生成、归档与导出接口。"""
from __future__ import annotations

from flask import Blueprint, Response, request
from sqlalchemy import delete, select

from backend import storage
from backend.db import get_session, session_scope
from backend.orm import Report
from backend.reports import export_defects_csv, generate
from backend.routes._helpers import err, json_body, ok
from backend.security import actor_name, audit, check_action_permission, current_user
from backend.serializers import iso_now, payload, serialize

bp = Blueprint("reports", __name__, url_prefix="/api")


def _filters_from_scope(scope: str) -> dict:
    f = {}
    if "任务 #1" in scope:
        f["task_id"] = 1
    elif "仅严重缺陷" in scope:
        f["severity"] = "critical"
    elif "待复核缺陷" in scope:
        f["review_status"] = "pending"
    elif "误报" in scope:
        f["review_status"] = "false_positive"
    return f


@bp.get("/reports")
def list_reports():
    return payload([serialize(r) for r in get_session().scalars(select(Report).order_by(Report.id.desc())).all()])


@bp.post("/reports")
def create_report():
    body = json_body()
    name = str(body.get("name") or "").strip()
    if not name:
        return err("报告名称为必填项")
    fmt = str(body.get("format", "PDF")).upper()
    if fmt not in ("PDF", "EXCEL", "JSON"):
        return err("导出格式仅支持 PDF / Excel / JSON")
    scope = str(body.get("scope", "全部路段 · 按时间范围"))
    with session_scope() as db:
        try:
            result = generate(db, name, scope, fmt, _filters_from_scope(scope))
        except Exception as exc:  # noqa: BLE001 - 明确报告生成失败原因
            return err(f"报告生成失败：{exc}", 500)
        item = Report(
            name=name, scope=scope, format=fmt,
            defect_count=result["defect_count"], severe_count=result["severe_count"],
            model_version=result["model_version"], created_at=iso_now(),
            created_by=actor_name(), object_key=result["object_key"],
        )
        db.add(item)
        db.flush()
        audit(db, actor_name(), "导出报告", name,
              f"格式={fmt} · 缺陷{result['defect_count']}条 · 模型={result['model_version']} · 文件={result['object_key']}")
        out = serialize(item)
        out["download_url"] = f"/api/media/{result['object_key']}"
        return ok(item=out, notice="报告文件已生成并归档至对象存储", meta={"source": "mysql"}), 201


@bp.delete("/reports/<int:item_id>")
def delete_report(item_id: int):
    if not check_action_permission(current_user(), "删除报告"):
        return err("当前角色无权删除报告记录", 403)
    with session_scope() as db:
        item = db.get(Report, item_id)
        if not item:
            return err("报告记录不存在", 404)
        if item.object_key:
            storage.remove(item.object_key)
        audit(db, actor_name(), "删除报告", item.name, "报告记录与归档文件已删除")
        db.delete(item)
        return ok(meta={"source": "mysql"})


@bp.post("/reports/batch")
def batch_reports():
    if not check_action_permission(current_user(), "删除报告"):
        return err("当前角色无权删除报告记录", 403)
    try:
        ids = [int(x) for x in json_body().get("ids", [])]
    except (TypeError, ValueError):
        return err("ids 格式非法")
    if not ids:
        return err("请选择报告记录")
    with session_scope() as db:
        rows = db.scalars(select(Report).where(Report.id.in_(ids))).all()
        for r in rows:
            if r.object_key:
                storage.remove(r.object_key)
            db.delete(r)
        audit(db, actor_name(), "批量删除报告", f"{len(rows)} 条报告", f"IDS={','.join(map(str, ids[:20]))}")
        return ok(deleted=len(rows), meta={"source": "mysql"})


@bp.get("/reports/export")
def export_report():
    fmt = request.args.get("format", "json").lower()
    with session_scope() as db:
        if fmt == "csv":
            data = export_defects_csv(db)
            audit(db, actor_name(), "导出报告", "缺陷清单.csv", "按筛选条件导出 CSV")
            return Response(data, mimetype="text/csv; charset=utf-8",
                            headers={"Content-Disposition": "attachment; filename=defects.csv"})
        if fmt == "xlsx":
            result = generate(db, "道路缺陷巡检明细", "按筛选条件导出", "Excel")
            audit(db, actor_name(), "导出报告", "缺陷清单.xlsx", "按筛选条件导出 Excel")
            return Response(result["data"], mimetype=result["mime"],
                            headers={"Content-Disposition": "attachment; filename=defects.xlsx"})
        result = generate(db, "道路缺陷巡检明细", "按筛选条件导出", "JSON")
        audit(db, actor_name(), "导出报告", "缺陷清单.json", "按筛选条件导出 JSON")
        return Response(result["data"], mimetype="application/json",
                        headers={"Content-Disposition": "attachment; filename=defects.json"})
