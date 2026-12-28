"""巡检助手：基于真实业务数据的自然语言查询与待确认任务草稿生成。"""
from __future__ import annotations

import time
from collections import Counter

from sqlalchemy import select

from backend.algolog import get_logger
from backend.db import session_scope

assistant_log = get_logger("assistant")
from backend.orm import Dataset, Defect, ModelVersion, Rule, Standard, Task
from backend.security import in_data_scope


def _dashboard_stats(user) -> dict:
    with session_scope() as db:
        datasets = [d for d in db.scalars(select(Dataset)).all() if in_data_scope(user, d.road_name, d.name)]
        tasks = [t for t in db.scalars(select(Task)).all() if in_data_scope(user, "", t.name)]
        defects = [d for d in db.scalars(select(Defect)).all() if in_data_scope(user, d.road_name, d.task_name)]
        return {
            "datasets": len(datasets), "tasks": len(tasks),
            "tasks_running": sum(1 for t in tasks if t.status not in ("done", "failed", "canceled", "stopped")),
            "defects": len(defects),
            "severe": sum(1 for d in defects if d.severity == "critical"),
            "pending": sum(1 for d in defects if d.review_status == "pending"),
            "degraded": sum(1 for d in defects if d.degraded),
            "roads": Counter(d.road_name for d in defects if d.road_name).most_common(3),
            "categories": Counter(d.category_name for d in defects if d.category_name).most_common(3),
            "standards": len(db.scalars(select(Standard)).all()),
            "rules": len(db.scalars(select(Rule).where(Rule.status == "enabled")).all()),
        }


def _draft(question: str, user) -> dict | None:
    with session_scope() as db:
        datasets = [d for d in db.scalars(select(Dataset).where(Dataset.status == "parsed")).all()
                    if in_data_scope(user, d.road_name, d.name)]
        model = db.scalars(select(ModelVersion).where(ModelVersion.enabled.is_(True))).first()
        if not datasets or not model:
            return None
        keywords = ("裂缝", "坑槽", "车辙", "沉陷", "井盖", "夜间", "视频", "G320", "S103", "X021")
        hit = next((k for k in keywords if k in question), "")
        picked = next((d for d in datasets if hit and hit in f"{d.name} {d.road_name}"), datasets[0])
        mode = "temporal_vlm" if picked.kind == "video" else "yolo_crop_vlm"
        return {
            "name": f"助手草稿 · {question[:16]}", "data_ids": [picked.id],
            "data_name": picked.name, "road_name": picked.road_name,
            "model_id": model.id, "model_version": model.version,
            "mode": mode, "yolo_threshold": 0.35, "vlm_threshold": 0.65,
            "rag_enabled": True, "evidence_video": picked.kind == "video",
        }


def stream_events(question: str, mode: str, user):
    """产出 SSE 事件字典序列（thinking / step / task_draft / delta / done）。"""
    started = time.time()
    actor = getattr(user, "username", "-")
    assistant_log.info("问答开始：user=%s mode=%s question=%s", actor, mode, question)
    if not question:
        assistant_log.warning("问答空白输入：user=%s mode=%s", actor, mode)
        yield {"type": "done", "content": "请输入巡检问题后再发送。"}
        return
    if mode == "draft":
        steps = ["解析巡检意图与路段关键词", "匹配已上传检测数据", "匹配启用模型与缺陷类别", "生成检测任务草稿（未启动）"]
        for idx, step in enumerate(steps, 1):
            yield {"type": "step", "index": idx, "total": len(steps), "text": step, "status": "running"}
            time.sleep(0.05)
            yield {"type": "step", "index": idx, "total": len(steps), "text": step, "status": "done"}
        draft = _draft(question, user)
        if not draft:
            answer = "当前没有可用的已解析检测数据或启用模型，请先上传数据并启用 YOLO 模型。"
            assistant_log.warning("草稿生成失败（无可用数据或模型）：user=%s", actor)
            yield {"type": "done", "content": answer}
            return
        assistant_log.info("任务草稿生成：user=%s data=%s model=%s mode=%s rag=%s",
                           actor, draft["data_name"], draft["model_version"], draft["mode"], draft["rag_enabled"])
        yield {"type": "task_draft", "draft": draft}
        answer = (
            f"已根据「{question}」生成检测任务草稿：数据匹配到【{draft['data_name']}】（{draft['road_name']}），"
            f"模型为 {draft['model_version']}。草稿未启动，请确认后创建。"
        )
    else:
        yield {"type": "thinking", "text": "正在检索任务、缺陷统计与路段信息..."}
        s = _dashboard_stats(user)
        if any(k in question for k in ("严重", "缺陷", "统计", "桩号")):
            roads = "、".join(f"{r}({c})" for r, c in s["roads"]) or "暂无"
            cats = "、".join(f"{r}({c})" for r, c in s["categories"]) or "暂无"
            answer = (
                f"当前权限范围内共记录 {s['defects']} 条缺陷，其中严重缺陷 {s['severe']} 条、"
                f"待复核 {s['pending']} 条、VLM 未精细判断（降级）{s['degraded']} 条。"
                f"高发类别：{cats}；主要路段：{roads}。"
            )
        elif any(k in question for k in ("任务", "进度", "队列")):
            answer = (
                f"当前共有 {s['tasks']} 个巡检检测任务，运行中 {s['tasks_running']} 个。"
                "VLM 队列延迟超过阈值时自动降级，缺陷记录标记「未精细判断」并保留 YOLO 粗筛结果。"
            )
        elif any(k in question for k in ("规范", "RAG", "严重度")):
            answer = f"已入库 {s['standards']} 份评定规范、{s['rules']} 条启用规则；任务开启 RAG 后将相关条款注入 VLM 提示词。"
        else:
            answer = (
                f"我是道路巡检助手，已收到「{question}」。当前可见 {s['datasets']} 项检测数据、"
                f"{s['tasks']} 个任务、{s['defects']} 条缺陷；可切换到「创建任务草稿」生成待确认任务。"
            )
    assistant_log.info("问答完成：user=%s mode=%s elapsed=%sms answer_len=%s answer=%s",
                       actor, mode, int((time.time() - started) * 1000), len(answer), answer[:300])
    for start in range(0, len(answer), 12):
        yield {"type": "delta", "content": answer[start:start + 12]}
    yield {"type": "done", "content": answer}
