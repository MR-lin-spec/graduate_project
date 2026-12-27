"""巡检报告生成：PDF（HTML→LibreOffice）、Excel（原生 XLSX）、CSV、JSON。"""
from __future__ import annotations

import csv
import html
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime

from sqlalchemy import select

from backend import storage
from backend.db import session_scope
from backend.orm import Defect, ModelVersion
from backend.serializers import iso_now


def query_defects(db, filters: dict | None = None) -> list[Defect]:
    stmt = select(Defect)
    f = filters or {}
    if f.get("task_id"):
        stmt = stmt.where(Defect.task_id == int(f["task_id"]))
    if f.get("road_name"):
        stmt = stmt.where(Defect.road_name.like(f"%{f['road_name']}%"))
    if f.get("severity"):
        stmt = stmt.where(Defect.severity == f["severity"])
    if f.get("review_status"):
        stmt = stmt.where(Defect.review_status == f["review_status"])
    if f.get("start_date"):
        stmt = stmt.where(Defect.created_at >= f["start_date"])
    if f.get("end_date"):
        stmt = stmt.where(Defect.created_at <= f["end_date"])
    return list(db.scalars(stmt.order_by(Defect.id.desc())).all())


def _rows(defects: list[Defect]) -> list[list[str]]:
    head = ["编号", "类别", "严重度", "路段", "桩号", "车道", "YOLO置信度", "VLM结论", "判定依据", "复核状态", "模型版本", "采集时间"]
    rows = [head]
    for d in defects:
        rows.append([
            str(d.id), d.category_name,
            {"critical": "严重", "major": "较重", "minor": "轻微"}.get(d.severity, d.severity),
            d.road_name, d.stake, d.lane, f"{d.yolo_conf:.2f}",
            f"{d.vlm_conf:.2f}" if d.vlm_judged else "未精细判断",
            d.reasoning or "", d.review_status, d.model_version, d.captured_at or d.created_at,
        ])
    return rows


def _csv_bytes(rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows(rows)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _xlsx_bytes(rows: list[list[str]]) -> bytes:
    """零第三方依赖生成合法 XLSX（inlineStr 单元格）。"""
    def esc(s: str) -> str:
        return html.escape(str(s), quote=True)

    def col_name(idx: int) -> str:
        name = ""
        idx += 1
        while idx:
            idx, rem = divmod(idx - 1, 26)
            name = chr(65 + rem) + name
        return name

    sheet_rows = []
    for r_idx, row in enumerate(rows, 1):
        cells = []
        for c_idx, val in enumerate(row):
            ref = f"{col_name(c_idx)}{r_idx}"
            cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{esc(val)}</t></is></c>')
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    wb = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="缺陷清单" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", wb)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def _html_report(name: str, scope: str, rows: list[list[str]]) -> str:
    head = rows[0]
    body_rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in r) + "</tr>"
        for r in rows[1:]
    )
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<style>
@page {{ size: A4 landscape; margin: 14mm; }}
body {{ font-family: "Noto Sans CJK SC", "AR PL UKai TW", sans-serif; color:#1B2A41; font-size:11px; }}
h1 {{ font-size:20px; margin:0 0 6px; }}
.meta {{ color:#5A6B82; margin-bottom:14px; }}
table {{ border-collapse:collapse; width:100%; table-layout:fixed; }}
th, td {{ border:1px solid #C9D4E3; padding:4px 5px; word-break:break-all; }}
th {{ background:#E9F0F9; font-weight:600; }}
</style></head><body>
<h1>{html.escape(name)}</h1>
<div class="meta">道路缺陷巡检智能分析系统 · 范围：{html.escape(scope)} · 生成时间：{iso_now()} · 共 {len(rows) - 1} 条缺陷</div>
<table><thead><tr>{''.join(f'<th>{html.escape(h)}</th>' for h in head)}</tr></thead><tbody>{body_rows}</tbody></table>
</body></html>"""


def _pdf_bytes(name: str, scope: str, rows: list[list[str]]) -> bytes:
    exe = shutil.which("libreoffice") or shutil.which("soffice")
    if not exe:
        raise RuntimeError("未安装 LibreOffice，无法生成 PDF 报告；请改用 Excel / JSON 导出")
    with tempfile.TemporaryDirectory() as work:
        src = os.path.join(work, "report.html")
        profile = os.path.join(work, "profile")
        Path(src).write_text(_html_report(name, scope, rows), encoding="utf-8")
        result = subprocess.run(
            [exe, f"-env:UserInstallation=file://{profile}", "--headless",
             "--convert-to", "pdf", "--outdir", work, src],
            capture_output=True, text=True, timeout=120,
        )
        pdf = os.path.join(work, "report.pdf")
        if result.returncode != 0 or not os.path.exists(pdf):
            raise RuntimeError(f"PDF 转换失败：{result.stderr.strip()[:200]}")
        return Path(pdf).read_bytes()


def generate(db, name: str, scope: str, fmt: str, filters: dict | None = None) -> dict:
    """生成报告字节、归档到 MinIO 并返回统计摘要。"""
    defects = query_defects(db, filters)
    rows = _rows(defects)
    fmt = fmt.upper()
    if fmt == "PDF":
        data = _pdf_bytes(name, scope, rows)
        ext, mime = "pdf", "application/pdf"
    elif fmt == "EXCEL":
        data = _xlsx_bytes(rows)
        ext, mime = "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif fmt == "CSV":
        data = _csv_bytes(rows)
        ext, mime = "csv", "text/csv; charset=utf-8"
    elif fmt == "JSON":
        data = json.dumps({
            "name": name, "scope": scope, "exported_at": iso_now(),
            "total": len(defects), "defects": [d.__dict__ for d in defects],
        }, ensure_ascii=False, default=str).encode("utf-8")
        ext, mime = "json", "application/json"
    else:
        raise ValueError("导出格式仅支持 PDF / Excel / JSON / CSV")

    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    key = storage.put_bytes(f"reports/{stamp}_{abs(hash(name)) % 100000}.{ext}", data, mime)
    active_model = db.scalars(select(ModelVersion).where(ModelVersion.enabled.is_(True))).first()
    return {
        "data": data, "mime": mime, "ext": ext, "object_key": key,
        "defect_count": len(defects),
        "severe_count": sum(1 for d in defects if d.severity == "critical"),
        "model_version": active_model.version if active_model else "-",
    }


def export_defects_csv(db, filters: dict | None = None) -> bytes:
    return _csv_bytes(_rows(query_defects(db, filters)))
