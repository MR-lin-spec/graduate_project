"""巡检助手：基于真实业务数据与 VLM 同源问答模型的自然语言查询与任务草稿生成。

问答模型复用 VLM_API_BASE_URL / VLM_API_KEY，默认模型与 VLM_MODEL 一致，
可通过 ASSISTANT_MODEL 单独覆盖；模型不可用时自动回退确定性模板回答，保证可用。
"""
from __future__ import annotations

import time
from collections import Counter

import requests
from sqlalchemy import select

from backend.algolog import get_logger
from backend.config import config
from backend.db import session_scope
from backend.orm import Dataset, Defect, ModelVersion, Rule, Standard, Task
from backend.security import in_data_scope

assistant_log = get_logger("assistant")


def _dashboard_stats(user) -> dict:
    with session_scope() as db:
        datasets = [d for d in db.scalars(select(Dataset)).all() if in_data_scope(user, d.road_name, d.name)]
        tasks = [t for t in db.scalars(select(Task)).all() if in_data_scope(user, "", t.name)]
        defects = [d for d in db.scalars(select(Defect)).all() if in_data_scope(user, d.road_name, d.task_name)]
        standards = list(db.scalars(select(Standard)).all())
        rules = list(db.scalars(select(Rule).where(Rule.status == "enabled")).all())
        pending_review = sum(1 for d in defects if d.review_status == "pending")
        return {
            "datasets": len(datasets), "tasks": len(tasks),
            "tasks_running": sum(1 for t in tasks if t.status not in ("done", "failed", "canceled", "stopped")),
            "defects": len(defects),
            "severe": sum(1 for d in defects if d.severity == "critical"),
            "pending": pending_review, "pending_review": pending_review,
            "degraded": sum(1 for d in defects if d.degraded),
            "roads": Counter(d.road_name for d in defects if d.road_name).most_common(5),
            "categories": Counter(d.category_name for d in defects if d.category_name).most_common(5),
            "standards": len(standards), "rules": len(rules),
            "standard_names": [x.name for x in standards][:8],
            "rule_titles": [f"[{r.code}] {r.title}" for r in rules][:12],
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


def _template_answer(question: str, s: dict) -> str:
    if any(k in question for k in ("严重", "缺陷", "统计", "桩号")):
        roads = "、".join(f"{r}({c})" for r, c in s["roads"]) or "暂无"
        cats = "、".join(f"{r}({c})" for r, c in s["categories"]) or "暂无"
        return (
            f"当前权限范围内共记录 {s['defects']} 条缺陷，其中严重缺陷 {s['severe']} 条、"
            f"待复核 {s['pending']} 条、VLM 未精细判断（降级）{s['degraded']} 条。"
            f"高发类别：{cats}；主要路段：{roads}。"
        )
    if any(k in question for k in ("任务", "进度", "队列")):
        return (
            f"当前共有 {s['tasks']} 个巡检检测任务，运行中 {s['tasks_running']} 个。"
            "VLM 队列延迟超过阈值时自动降级，缺陷记录标记「未精细判断」并保留 YOLO 粗筛结果。"
        )
    if any(k in question for k in ("规范", "RAG", "严重度")):
        return f"已入库 {s['standards']} 份评定规范、{s['rules']} 条启用规则；任务开启 RAG 后将相关条款注入 VLM 提示词。"
    return (
        f"我是道路巡检助手，已收到「{question}」。当前可见 {s['datasets']} 项检测数据、"
        f"{s['tasks']} 个任务、{s['defects']} 条缺陷；可切换到「创建任务草稿」生成待确认任务。"
    )


def _llm_chat(system: str, question: str, actor: str, mode: str, max_tokens: int = 600) -> str | None:
    """调用与 VLM 同源的 OpenAI 兼容对话端点；失败返回 None 以回退模板。"""
    if not config.vlm_configured:
        assistant_log.warning("模型问答跳过（未配置 API Key / Base URL）：user=%s mode=%s", actor, mode)
        return None
    model = config.assistant_model
    started = time.time()
    assistant_log.info("模型问答请求：user=%s mode=%s model=%s endpoint=%s question=%s",
                       actor, mode, model, config.vlm_api_base_url, question)
    try:
        resp = requests.post(
            f"{config.vlm_api_base_url}/chat/completions",
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": question},
                ],
                "temperature": 0.2,
                "max_tokens": max_tokens,
            },
            headers={"Authorization": f"Bearer {config.vlm_api_key}", "Content-Type": "application/json"},
            timeout=config.vlm_timeout,
        )
        resp.raise_for_status()
        body = resp.json()
        content = (body["choices"][0]["message"]["content"] or "").strip()
        if not content:
            assistant_log.warning("模型问答返回空内容：user=%s mode=%s elapsed=%sms",
                                  actor, mode, int((time.time() - started) * 1000))
            return None
        usage = body.get("usage") or {}
        assistant_log.info("模型问答成功：user=%s mode=%s model=%s status=200 elapsed=%sms prompt_tokens=%s completion_tokens=%s answer_len=%s",
                           actor, mode, model, int((time.time() - started) * 1000),
                           usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), len(content))
        return content
    except Exception as exc:  # noqa: BLE001 - 模型异常时回退模板，保证助手可用
        assistant_log.error("模型问答失败（回退模板）：user=%s mode=%s model=%s elapsed=%sms %s: %s",
                            actor, mode, model, int((time.time() - started) * 1000), type(exc).__name__, exc)
        return None


def _system_prompt(s: dict, mode: str, draft: dict | None = None) -> str:
    stats = (
        f"当前权限范围内：检测数据 {s['datasets']} 项，巡检任务 {s['tasks']} 个（运行中 {s['tasks_running']} 个），"
        f"缺陷 {s['defects']} 条（严重 {s['severe']} 条、待复核 {s['pending']} 条、VLM 未精细判断 {s['degraded']} 条）；"
        f"高发类别 {s['categories']}；主要路段 {s['roads']}。"
        f"已入库评定规范 {s['standards']} 份：{s['standard_names'] or '无'}；"
        f"启用规则 {s['rules']} 条：{s['rule_titles'] or '无'}。"
    )
    draft_line = ""
    if draft:
        draft_line = (
            f"\n已根据规则匹配生成待确认任务草稿（未启动）：数据 {draft['data_name']}（{draft['road_name']}），"
            f"模型 {draft['model_version']}，模式 {draft['mode']}，YOLO 阈值 {draft['yolo_threshold']}，"
            f"VLM 阈值 {draft['vlm_threshold']}，RAG {'开启' if draft['rag_enabled'] else '关闭'}。"
        )
    return (
        "你是道路缺陷巡检智能分析系统的助手，服务对象是道路养护与巡检人员。"
        "请基于以下系统实时统计数据回答，不要编造未提供的缺陷、路段或规范条款；"
        "涉及公路技术状况评定标准时，仅可概括已入库规范/规则的名称与要点，未入库的具体条文请说明需上传规范 PDF 后才能依据 RAG 解答。"
        "回答简洁、准确、使用中文，控制在 300 字以内，必要时给出 1~2 条可执行的下一步建议。\n"
        f"实时数据：{stats}{draft_line}\n"
        f"当前模式：{'创建任务草稿' if mode == 'draft' else '业务查询'}。"
    )


def stream_events(question: str, mode: str, user):
    """产出 SSE 事件字典序列（thinking / step / task_draft / delta / done）。"""
    started = time.time()
    actor = getattr(user, "username", "-")
    assistant_log.info("问答开始：user=%s mode=%s question=%s", actor, mode, question)
    if not question:
        assistant_log.warning("问答空白输入：user=%s mode=%s", actor, mode)
        yield {"type": "done", "content": "请输入巡检问题后再发送。"}
        return

    s = _dashboard_stats(user)
    draft = None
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
    else:
        yield {"type": "thinking", "text": "正在检索任务、缺陷统计与规范规则，并调用问答模型..."}

    llm_answer = _llm_chat(_system_prompt(s, mode, draft), question, actor, mode)
    if llm_answer:
        answer, engine = llm_answer, "llm"
    else:
        answer = _template_answer(question, s) if mode != "draft" else (
            f"已根据「{question}」生成检测任务草稿：数据匹配到【{draft['data_name']}】（{draft['road_name']}），"
            f"模型为 {draft['model_version']}。草稿未启动，请确认后创建。"
        )
        engine = "template"
    assistant_log.info("问答完成：user=%s mode=%s engine=%s elapsed=%sms answer_len=%s answer=%s",
                       actor, mode, engine, int((time.time() - started) * 1000), len(answer),
                       answer[:300].replace("\n", " "))
    for start in range(0, len(answer), 12):
        yield {"type": "delta", "content": answer[start:start + 12]}
    yield {"type": "done", "content": answer}
