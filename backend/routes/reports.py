"""巡检报告生成、归档与导出接口。"""
from __future__ import annotations

from flask import Blueprint, Response, request
from sqlalchemy import select

from backend.db import get_session, session_scope
from backend.orm import Report
from backend.reports import export_defects_csv, generate
from backend.routes._helpers import err, json_body, ok
from backend.security import actor_name, audit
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
