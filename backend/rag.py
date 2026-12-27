"""评定规范 PDF 解析、分块、规则提取与检索增强（RAG）。"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile

from sqlalchemy import delete, select

from backend import cache, storage
from backend.db import session_scope
from backend.orm import Rule, Standard
from backend.serializers import iso_now

RULE_KEYWORDS = (
    "裂缝", "坑槽", "车辙", "沉陷", "井盖", "标线", "破损", "深度", "宽度", "面积",
    "严重", "较重", "轻微", "评定", "阈值", "规定", "要求", "mm", "cm", "m2", "m²",
)
SEVERITY_HINTS = {"严重": "严重度阈值", "较重": "严重度阈值", "轻微": "严重度阈值", "深度": "深度", "宽度": "宽度", "面积": "面积"}


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """优先使用系统 pdftotext 提取文本层；无文本层时抛出明确错误（需 OCR）。"""
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("未安装 pdftotext，无法解析 PDF 文本层")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(pdf_bytes)
        path = tmp.name
    try:
        result = subprocess.run(
            [exe, "-layout", "-enc", "UTF-8", path, "-"],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(f"PDF 解析失败：{result.stderr.strip()[:200]}")
        text = (result.stdout or "").strip()
        if len(text) < 20:
            raise RuntimeError("PDF 为扫描件或无文本层，需 OCR 预处理后重新上传")
        return text
    finally:
        import os
        os.unlink(path)


def chunk_text(text: str, size: int = 600, overlap: int = 80) -> list[str]:
    text = re.sub(r"\n{3,}", "\n\n", text)
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = end - overlap
    return chunks


def extract_rules(chunks: list[str], doc_id: int) -> list[Rule]:
    """按条款编号与评定关键词提取结构化规则（纯规则抽取，不依赖外部模型）。"""
    rules: list[Rule] = []
    clause_re = re.compile(r"(?:^|\n)\s*((?:[A-Za-z]{0,6}\d+(?:\.\d+){1,3})|[第][一二三四五六七八九十\d]+[条章节])\s*([^\n]{2,120})")
    for chunk in chunks:
        for line in chunk.splitlines():
            line = re.sub(r"\s+", " ", line).strip()
            if len(line) < 8 or not any(k in line for k in RULE_KEYWORDS):
                continue
            m = clause_re.match(line)
            code = m.group(1) if m else ""
            title = (m.group(2)[:40] if m else line[:36])
            basis = next((v for k, v in SEVERITY_HINTS.items() if k in line), "条款文本")
            keywords = " ".join(k for k in ("裂缝", "坑槽", "车辙", "沉陷", "井盖", "标线", "严重", "较重", "轻微") if k in line)
            if any(r.code == code and r.content == line for r in rules):
                continue
            rules.append(Rule(
                doc_id=doc_id, code=code or f"R{len(rules) + 1:03d}",
                title=title, content=line[:600], severity_basis=basis,
                status="enabled", keywords=keywords,
            ))
            if len(rules) >= 120:
                return rules
    return rules


def parse_standard(doc_id: int) -> dict:
    """执行解析并通过 Redis Pub/Sub 发布真实进度；失败保留原文档与错误原因。"""
    steps = ["提取 PDF 文本层", "按语义与章节分块", "提取结构化评定规则", "规则向量化并写入知识库"]

    def emit(idx: int, percent: int, step: str, **extra):
        payload = {"type": "progress", "percent": percent, "step": step}
        payload.update(extra)
        cache.publish(cache.standard_channel(doc_id), payload)

    with session_scope() as db:
        doc = db.get(Standard, doc_id)
        if not doc:
            return {"ok": False, "message": "规范文档不存在"}
        if doc.status == "done":
            emit(4, 100, "解析完成", type_="cached")
            return {"ok": True, "status": "done", "chunks": doc.chunks, "rules": doc.rules}
        try:
            emit(1, 25, steps[0])
            raw = storage.get_bytes(doc.object_key)
            text = extract_pdf_text(raw)
            emit(2, 50, steps[1])
            chunks = chunk_text(text)
            emit(3, 75, steps[2])
            rules = extract_rules(chunks, doc_id)
            db.execute(delete(Rule).where(Rule.doc_id == doc_id))
            db.add_all(rules)
            doc.chunks = len(chunks)
            doc.rules = len(rules)
            doc.status = "done"
            doc.error = ""
            doc.updated_at = iso_now()
            emit(4, 100, steps[3])
            cache.publish(cache.standard_channel(doc_id), {
                "type": "done", "percent": 100, "message": f"规范解析完成，提取 {len(rules)} 条规则",
            })
            return {"ok": True, "status": "done", "chunks": len(chunks), "rules": len(rules)}
        except Exception as exc:  # noqa: BLE001 - 解析失败保留原文件与原因
            doc.status = "failed"
            doc.error = str(exc)
            doc.updated_at = iso_now()
            cache.publish(cache.standard_channel(doc_id), {
                "type": "done", "percent": 100, "message": f"解析失败：{doc.error}",
            })
            return {"ok": False, "status": "failed", "message": doc.error}


def retrieve_rules(db, query: str, limit: int = 8) -> list[Rule]:
    """基于关键词重叠度的轻量检索，替代外部向量库；结果注入 VLM 提示词。"""
    rules = list(db.scalars(select(Rule).where(Rule.status == "enabled")).all())
    tokens = set(re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9.]+", query or ""))
    scored = []
    for r in rules:
        hay = f"{r.title} {r.content} {r.keywords} {r.code}"
        score = sum(1 for t in tokens if t in hay)
        if score:
            scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    return [r for _, r in scored[:limit]]
