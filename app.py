"""道路缺陷巡检智能分析系统 — 前端 Web 应用入口（Flask + Bootstrap）。

设计原则：
- 无 MySQL/Redis/MinIO/YOLO/VLM 服务时仍可独立运行，使用内置演示数据并明确标注 demo 来源；
- 配置 BACKEND_API_BASE_URL 后，未命中内置演示路由的 /api/* 自动转发至真实后端；
- 不硬编码 GPU 型号、显存、密码或密钥；所有连接探测带超时与明确错误信息；
- 复核、修正、误报标记、导出、删除与灰度切换均记录审计日志。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import socket
import subprocess
import time
from datetime import datetime
from urllib.parse import urlparse

import requests
from flask import (
    Flask, Response, jsonify, render_template, request, session, stream_with_context,
)

from config import config
from demo_data import DEMO, MODES, NAV_GROUPS, PAGE_META, STAGES, audit, dashboard_payload

app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = config.vlm_api_key or "frontend-demo-session-key-do-not-use-in-production"
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 单请求最大 200MB，防止超大上传

ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".zip"}
ALLOWED_VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv"}
MAX_VIDEO_SECONDS = 600

# 前端代理请求追踪：同时写入 logs/api-trace.log 并实时输出到终端（start-all.sh 会 tail 该文件）
TRACE_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "api-trace.log")
os.makedirs(os.path.dirname(TRACE_LOG), exist_ok=True)


def trace(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] [WEB] {msg}"
    try:
        with open(TRACE_LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


@app.before_request
def trace_request():
    if not request.path.startswith("/api/"):
        return
    request._trace_start = time.time()
    qs = ("?" + request.query_string.decode("utf-8", errors="replace")) if request.query_string else ""
    target = config.backend_api_base_url or "演示数据"
    trace(f"→ {request.method} {request.path}{qs}  [目标: {target}]")
    if request.is_json:
        body = request.get_json(silent=True) or {}
        if isinstance(body, dict):
            safe = {k: ("***" if k in ("password", "token", "vlm_api_key", "api_key") else v)
                    for k, v in body.items()}
            trace(f"  请求体: {json.dumps(safe, ensure_ascii=False)[:400]}")
    elif request.content_type and "multipart/form-data" in request.content_type:
        trace(f"  multipart 上传: Content-Type={request.content_type[:80]}")


@app.after_request
def trace_response(response):
    start = getattr(request, "_trace_start", None)
    if start is not None:
        ms = int((time.time() - start) * 1000)
        trace(f"← {request.method} {request.path} -> {response.status_code} ({ms}ms)")
    return response


_backend_session = requests.Session()
_backend_session.trust_env = False  # 本机后端代理不走环境 HTTP_PROXY


@app.before_request
def proxy_real_backend():
    """配置 BACKEND_API_BASE_URL 后，全部 /api/* 优先转发至真实后端（含 SSE 与文件上传）。"""
    if not config.backend_api_base_url or not request.path.startswith("/api/"):
        return None
    url = f"{config.backend_api_base_url}{request.path}"
    if request.query_string:
        url += "?" + request.query_string.decode("utf-8", errors="replace")
    headers = {
        k: v for k, v in request.headers
        if k.lower() not in ("host", "content-length", "connection", "accept-encoding")
    }
    raw_body = request.get_data()
    if raw_body and request.content_type and "multipart/form-data" in request.content_type:
        names = [m.decode("utf-8", errors="replace") for m in re.findall(rb'filename="([^"]+)"', raw_body)]
        if names:
            trace(f"  上传文件: {names} ({len(raw_body)} bytes)")
    is_sse = request.path.startswith("/api/stream/")
    try:
        resp = _backend_session.request(
            request.method, url, headers=headers, data=raw_body,
            stream=True, timeout=(config.api_timeout, 120 if is_sse else max(30, config.api_timeout)),
        )
    except requests.RequestException as exc:
        trace(f"  后端不可达: {type(exc).__name__}: {exc}")
        return jsonify({
            "message": f"后端服务不可达（{url}）：{type(exc).__name__}",
            "detail": str(exc),
            "hint": "请核对根目录 .env 的 BACKEND_API_BASE_URL 与 BACKEND_PORT 是否一致，"
                    "并执行 scripts/start-all.sh start --force 重启后端与前端",
        }), 502
    if resp.status_code >= 400:
        trace(f"  后端错误响应: {resp.status_code} {resp.text[:300]}")
    excluded = {"content-encoding", "content-length", "transfer-encoding", "connection"}
    resp_headers = {k: v for k, v in resp.headers.items() if k.lower() not in excluded}
    return Response(
        stream_with_context(resp.iter_content(chunk_size=8192)),
        status=resp.status_code, headers=resp_headers,
    )


@app.context_processor
def inject_globals():
    return {
        "nav_groups": NAV_GROUPS,
        "demo_mode": config.demo_mode,
        "app_config": {"apiTimeout": int(config.api_timeout * 1000), "demoMode": config.demo_mode},
    }


def _page(endpoint: str, template: str):
    title, subtitle = PAGE_META[endpoint]
    return render_template(
        f"pages/{template}",
        page_title=title,
        page_subtitle=subtitle,
        page_id=endpoint,
        active_endpoint=endpoint,
    )


# ---------------------------------------------------------------------------
# 页面路由
# ---------------------------------------------------------------------------
@app.route("/")
@app.route("/dashboard")
def dashboard():
    return _page("dashboard", "dashboard.html")


@app.route("/operations")
def operations():
    return _page("operations", "operations.html")


@app.route("/data")
def data():
    return _page("data", "data-management.html")


@app.route("/tasks")
def tasks():
    return _page("tasks", "task-management.html")


@app.route("/preview")
def preview():
    return _page("preview", "preview.html")


@app.route("/defects")
def defects():
    return _page("defects", "defect-review.html")


@app.route("/reports")
def reports():
    return _page("reports", "reports.html")


@app.route("/models")
def models():
    return _page("models", "models.html")


@app.route("/standards")
def standards():
    return _page("standards", "standards.html")


@app.route("/evaluation")
def evaluation():
    return _page("evaluation", "evaluation.html")


@app.route("/assistant")
def assistant():
    return _page("assistant", "assistant.html")


@app.route("/users")
def users():
    return _page("users", "user-management.html")


@app.route("/audit", endpoint="audit")
def audit_page():
    return _page("audit", "audit.html")


@app.route("/settings")
def settings():
    return _page("settings", "system-settings.html")


@app.route("/login")
def login():
    return render_template("login.html", demo_mode=config.demo_mode)


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _actor() -> str:
    return session.get("display_name") or "演示账号"


def _payload(items, total=None, **extra):
    out = {"items": items, "total": len(items) if total is None else total,
           "meta": {"source": "demo", "updated_at": _now()}}
    out.update(extra)
    return jsonify(out)


def _json_body():
    return request.get_json(silent=True) or {}


def _next_id(key: str) -> int:
    return max([int(x.get("id", 0)) for x in DEMO[key]] + [0]) + 1


def _get_field(item: dict, path: str):
    cur = item
    for part in path.split("."):
        if not isinstance(cur, dict):
            return ""
        cur = cur.get(part, "")
    return cur


def _filter_paginate(items, allowed_fields):
    q = (request.args.get("q") or "").strip().lower()
    page = max(1, int(request.args.get("page", 1) or 1))
    page_size = max(1, min(100, int(request.args.get("page_size", 20) or 20)))
    limit = request.args.get("limit")
    filtered = []
    for item in items:
        if q and not any(q in str(_get_field(item, f)).lower() for f in allowed_fields):
            continue
        matched = True
        for field in allowed_fields:
            val = request.args.get(field)
            if val and str(_get_field(item, field)).lower() != val.lower():
                matched = False
                break
        if matched:
            filtered.append(item)
    if limit:
        filtered = filtered[:max(1, min(100, int(limit)))]
        return filtered, len(filtered), 1, page_size
    start = (page - 1) * page_size
    return filtered[start:start + page_size], len(filtered), page, page_size


def _safe_filename(name: str) -> str:
    return os.path.basename((name or "").replace("\\", "/"))


def _probe(host: str, port: int) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=config.probe_timeout):
            return True, "可连接"
    except socket.timeout:
        return False, f"连接超时（{config.probe_timeout}s）"
    except OSError as exc:
        return False, f"未监听或不可达：{exc.strerror or type(exc).__name__}"


def _ffmpeg_version() -> tuple[bool, str]:
    exe = shutil.which("ffmpeg")
    if not exe:
        return False, "未在 PATH 中找到 ffmpeg"
    try:
        out = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=config.probe_timeout)
        return True, out.stdout.splitlines()[0] if out.stdout else exe
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"探测失败：{type(exc).__name__}"


def _gpu_info() -> dict:
    """运行时探测 GPU，不硬编码型号、显存或编号。"""
    try:
        import torch
        info = {"cuda_available": bool(torch.cuda.is_available()), "device_count": torch.cuda.device_count(),
                "torch_version": torch.__version__, "device": "", "memory_mb": 0}
        if info["cuda_available"]:
            info["device"] = torch.cuda.get_device_name(0)
            info["memory_mb"] = round(torch.cuda.get_device_properties(0).total_memory / 1024 / 1024)
        return info
    except Exception as exc:  # noqa: BLE001 - 无 torch 时优雅降级
        return {"cuda_available": False, "device_count": 0, "torch_version": "",
                "device": "", "memory_mb": 0, "error": f"运行时探测不可用：{type(exc).__name__}"}


def _resource_info() -> dict:
    try:
        import psutil
        vm = psutil.virtual_memory()
        return {"cpu_percent": psutil.cpu_percent(interval=None), "cpu_count": psutil.cpu_count(),
                "mem_percent": vm.percent, "mem_used_gb": round(vm.used / 1024 ** 3, 1),
                "mem_total_gb": round(vm.total / 1024 ** 3, 1)}
    except Exception:  # noqa: BLE001
        return {"cpu_percent": 0, "cpu_count": 0, "mem_percent": 0, "mem_used_gb": 0, "mem_total_gb": 0}


# ---------------------------------------------------------------------------
# 会话、仪表板与运行监控
# ---------------------------------------------------------------------------
@app.get("/api/session")
def api_session():
    role = session.get("role") or "admin"
    role_label = {"admin": "管理员", "reviewer": "复核员", "inspector": "巡检员"}.get(role, "巡检员")
    return jsonify({"user": {"username": session.get("user") or "admin",
                             "display_name": session.get("display_name") or ("系统管理员" if role == "admin" else role_label),
                             "role": role, "role_label": role_label}, "demo_mode": config.demo_mode})


@app.post("/api/login")
def api_login():
    body = _json_body()
    username = body.get("username") or "admin"
    role_labels = {"admin": "管理员", "reviewer": "复核员", "inspector": "巡检员"}
    selected = (body.get("role") or "").strip()
    if selected and selected in role_labels:
        if config.demo_mode:
            with DEMO["lock"]:
                row = next((x for x in DEMO["users"] if x["username"] == username), None)
            if row and row["role"] != selected:
                return jsonify({"message": "所选身份与账号角色不一致，请重新选择身份或账号"}), 401
    session["user"] = username
    session["role"] = selected if selected in role_labels else ("admin" if config.demo_mode else "inspector")
    session["display_name"] = role_labels[session["role"]] + (" · 演示账号" if config.demo_mode else "")
    return jsonify({"ok": True, "user": {"username": session["user"], "role": session["role"]},
                    "notice": "演示登录，未进行真实凭据校验" if config.demo_mode else "已登录"})


@app.post("/api/register")
def api_register():
    import re
    body = _json_body()
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    display_name = str(body.get("display_name") or "").strip() or username
    role = str(body.get("role") or "inspector").strip()
    role_labels = {"admin": "管理员", "reviewer": "复核员", "inspector": "巡检员"}
    if not re.match(r"^[A-Za-z0-9_.-]{3,32}$", username):
        return jsonify({"message": "用户名需为 3~32 位字母、数字、下划线、点或连字符"}), 400
    if len(password) < 6:
        return jsonify({"message": "密码长度至少 6 位"}), 400
    if role not in role_labels:
        return jsonify({"message": "身份非法，仅支持管理员 / 复核员 / 巡检员"}), 400
    with DEMO["lock"]:
        if any(x["username"] == username for x in DEMO["users"]):
            return jsonify({"message": f"用户名「{username}」已存在，请更换用户名（admin / reviewer / inspector 为内置账号）"}), 409
        item = {"id": _next_id("users"), "username": username, "display_name": display_name[:64],
                "role": role, "role_label": role_labels[role],
                "menus": "仪表板、检测数据、检测任务、缺陷记录", "data_scope": "本部门路段",
                "enabled": True, "updated_at": _now()}
        DEMO["users"].append(item)
        audit(DEMO, _actor(), "用户注册", username, f"身份={role_labels[role]}")
    session["user"] = username
    session["display_name"] = display_name
    session["role"] = role
    return jsonify({"ok": True, "item": item, "user": {"username": username, "display_name": display_name, "role": role},
                    "notice": f"注册成功，已以「{role_labels[role]}」身份登录", "meta": {"source": "demo"}}), 201


@app.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/dashboard")
def api_dashboard():
    with DEMO["lock"]:
        return jsonify(dashboard_payload(DEMO, request.args.get("range", "today")))


@app.get("/api/health")
def api_health():
    checks = [
        ("Redis", f"{config.redis_host}:{config.redis_port}", *_probe(config.redis_host, config.redis_port)),
        ("MySQL", f"{config.mysql_host}:{config.mysql_port}", *_probe(config.mysql_host, config.mysql_port)),
    ]
    minio_host, _, minio_port = config.minio_endpoint.partition(":")
    checks.append(("MinIO", config.minio_endpoint, *_probe(minio_host, int(minio_port or 9000))))
    checks.append(("FFmpeg", "本地可执行文件", *_ffmpeg_version()))
    services = [{"name": name, "address": addr, "status": "online" if ok else "offline", "detail": detail}
                for name, addr, ok, detail in checks]

    active_model = next((m for m in DEMO["models"] if m["enabled"]), DEMO["models"][0])
    degraded_count = sum(1 for d in DEMO["defects"] if d["degraded"])
    with DEMO["lock"]:
        engines = [
            {"name": "YOLO 粗筛引擎", "subtitle": "图片/抽帧目标检测与候选框生成", "icon": "bi-cpu", "tone": "blue",
             "status": "running", "active_model": f"{active_model['name']} {active_model['version']}",
             "queue": 3, "concurrency": 2, "detail": "演示数据：未启动真实推理进程"},
            {"name": "VLM 精细判断", "subtitle": "缺陷类别、严重度与判定依据输出", "icon": "bi-robot", "tone": "orange",
             "status": "degraded", "active_model": config.vlm_model or "未配置云端/本地端点",
             "queue": 12, "concurrency": 1, "detail": "演示降级：队列延迟超阈值，保留 YOLO 粗筛结果"},
            {"name": "存储与证据服务", "subtitle": "原图/抽帧/证据视频落盘与检索", "icon": "bi-hdd-stack", "tone": "cyan",
             "status": "offline", "active_model": "MinIO / MySQL", "queue": 0, "concurrency": 0,
             "detail": "演示数据：未启动真实存储服务"},
        ]
    return jsonify({
        "services": services,
        "engines": engines,
        "metrics": {
            "queue_length": 15, "vlm_degraded": True, "degraded_defects": degraded_count,
            "active_model_version": active_model["version"], "concurrency": 3,
            "gpu": _gpu_info(), "resource": _resource_info(),
        },
        "stages": [{"key": k, "label": label} for k, label in STAGES],
        "meta": {"source": "demo", "updated_at": _now(),
                 "notice": "基础环境、CPU/内存与 GPU 为运行时实时探测；推理引擎与队列为演示数据"},
    })


# ---------------------------------------------------------------------------
# 检测数据管理（图片 / 视频 / 压缩包 / 可选 RTSP）
# ---------------------------------------------------------------------------
@app.get("/api/datasets")
def api_datasets_list():
    with DEMO["lock"]:
        items, total, page, page_size = _filter_paginate(
            DEMO["datasets"], ["name", "kind", "status", "road_name", "route_code", "stake", "linked_tasks"])
        return jsonify({"items": items, "total": total, "page": page, "page_size": page_size,
                        "meta": {"source": "demo", "updated_at": _now()}})


@app.post("/api/datasets")
def api_datasets_create():
    """支持 multipart 文件上传或 JSON 元数据登记。"""
    file = request.files.get("file")
    body = _json_body() if request.is_json else request.form.to_dict()
    filename = _safe_filename(file.filename) if file else _safe_filename(body.get("name", ""))
    if not filename:
        return jsonify({"message": "文件名不能为空"}), 400
    ext = os.path.splitext(filename)[1].lower()
    if ext in ALLOWED_IMAGE_EXT:
        kind = "image"
    elif ext in ALLOWED_VIDEO_EXT:
        kind = "video"
    elif filename.startswith("rtsp://"):
        kind = "rtsp"
    else:
        return jsonify({"message": f"不支持的文件类型 {ext or '（无后缀）'}；仅支持图片、压缩包、MP4/AVI/MOV 或 RTSP"}), 400
    with DEMO["lock"]:
        if any(d["name"] == filename for d in DEMO["datasets"]):
            return jsonify({"message": f"检测到重复文件：{filename}", "duplicate": True}), 409
        item = {
            "id": _next_id("datasets"), "name": filename, "kind": kind,
            "road_name": body.get("road_name", ""), "route_code": body.get("route_code", ""),
            "stake": body.get("stake", ""), "lane": body.get("lane", ""), "direction": body.get("direction", ""),
            "gps": body.get("gps", ""), "captured_at": body.get("captured_at") or _now(),
            "file_size": f"{round((file.content_length or request.content_length or 0) / 1024 / 1024, 1)} MB" if file else "0.0 MB",
            "duration": int(body.get("duration", 0) or 0), "width": 0, "height": 0,
            "exif": "演示模式：未解析 EXIF/GPS" if kind == "image" else "演示模式：未解析视频元数据",
            "frames": 0, "status": "parsed", "error": "", "linked_tasks": "", "created_at": _now(),
        }
        if kind == "video" and item["duration"] > MAX_VIDEO_SECONDS:
            item["status"], item["error"] = "failed", f"视频时长超过 {MAX_VIDEO_SECONDS} 秒限制"
        DEMO["datasets"].append(item)
        return jsonify({"item": item, "notice": "演示模式仅登记元数据，未写入对象存储", "meta": {"source": "demo"}}), 201


@app.put("/api/datasets/<int:item_id>")
def api_datasets_update(item_id):
    body = _json_body()
    with DEMO["lock"]:
        item = next((x for x in DEMO["datasets"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "检测数据不存在"}), 404
        for key in ("name", "road_name", "route_code", "stake", "lane", "direction", "gps", "captured_at"):
            if key in body:
                item[key] = body[key]
        return jsonify({"item": item, "meta": {"source": "demo"}})


@app.delete("/api/datasets/<int:item_id>")
def api_datasets_delete(item_id):
    with DEMO["lock"]:
        item = next((x for x in DEMO["datasets"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "检测数据不存在"}), 404
        if item["linked_tasks"]:
            return jsonify({"message": f"已关联任务「{item['linked_tasks']}」，请先解除关联后再删除"}), 409
        DEMO["datasets"] = [x for x in DEMO["datasets"] if x["id"] != item_id]
        audit(DEMO, _actor(), "删除数据", item["name"], "未关联任务，删除成功")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


# ---------------------------------------------------------------------------
# 缺陷类别、YOLO 模型版本与 VLM 提示词
# ---------------------------------------------------------------------------
@app.get("/api/categories")
def api_categories_list():
    with DEMO["lock"]:
        items, total, page, page_size = _filter_paginate(DEMO["categories"], ["name", "code", "enabled"])
        return jsonify({"items": items, "total": total, "page": page, "page_size": page_size,
                        "meta": {"source": "demo", "updated_at": _now()}})


@app.post("/api/categories")
def api_categories_create():
    body = _json_body()
    code = (body.get("code") or "").strip()
    if not body.get("name") or not code:
        return jsonify({"message": "类别名称与编码为必填项"}), 400
    if not re.fullmatch(r"[A-Za-z0-9_]+", code):
        return jsonify({"message": "类别编码仅允许字母、数字和下划线"}), 400
    with DEMO["lock"]:
        if any(c["code"] == code for c in DEMO["categories"]):
            return jsonify({"message": "类别编码已存在"}), 409
        item = {"id": _next_id("categories"), "code": code, "name": body["name"],
                "definition": body.get("definition", ""), "severity_rules": body.get("severity_rules", ""),
                "color": body.get("color", "#2474F5"), "enabled": bool(body.get("enabled", True))}
        DEMO["categories"].append(item)
        return jsonify({"item": item, "meta": {"source": "demo"}}), 201


@app.put("/api/categories/<int:item_id>")
def api_categories_update(item_id):
    body = _json_body()
    with DEMO["lock"]:
        item = next((x for x in DEMO["categories"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "缺陷类别不存在"}), 404
        for key in ("name", "definition", "severity_rules", "color", "enabled"):
            if key in body:
                item[key] = body[key]
        return jsonify({"item": item, "meta": {"source": "demo"}})


@app.delete("/api/categories/<int:item_id>")
def api_categories_delete(item_id):
    with DEMO["lock"]:
        before = len(DEMO["categories"])
        DEMO["categories"] = [x for x in DEMO["categories"] if x["id"] != item_id]
        if len(DEMO["categories"]) == before:
            return jsonify({"message": "缺陷类别不存在"}), 404
        return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.get("/api/models")
def api_models_list():
    with DEMO["lock"]:
        items, total, page, page_size = _filter_paginate(DEMO["models"], ["name", "version", "file", "enabled", "is_gray"])
        return jsonify({"items": items, "total": total, "page": page, "page_size": page_size,
                        "meta": {"source": "demo", "updated_at": _now()}})


@app.post("/api/models")
def api_models_create():
    body = _json_body()
    if not body.get("name") or not body.get("version") or not body.get("file"):
        return jsonify({"message": "模型名称、版本与权重文件名为必填项"}), 400
    if not str(body["file"]).lower().endswith(".onnx"):
        return jsonify({"message": "模型权重必须为 .onnx 文件"}), 400
    with DEMO["lock"]:
        item = {"id": _next_id("models"), "name": body["name"], "version": body["version"],
                "file": _safe_filename(body["file"]), "params": body.get("params", "-"),
                "size_mb": float(body.get("size_mb", 0)), "map50": 0, "precision": 0, "recall": 0,
                "fps": 0, "latency_ms": 0, "vlm_agreement": 0, "gpu_mem_mb": 0,
                "enabled": False, "is_gray": False, "created_at": _now(),
                "prompt_template": body.get("prompt_template", DEMO["vlm_prompt"]), "note": body.get("note", "")}
        DEMO["models"].append(item)
        return jsonify({"item": item, "meta": {"source": "demo"}}), 201


@app.put("/api/models/<int:item_id>")
def api_models_update(item_id):
    body = _json_body()
    with DEMO["lock"]:
        item = next((x for x in DEMO["models"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "模型版本不存在"}), 404
        for key in ("name", "version", "params", "note", "prompt_template"):
            if key in body:
                item[key] = body[key]
        return jsonify({"item": item, "meta": {"source": "demo"}})


@app.delete("/api/models/<int:item_id>")
def api_models_delete(item_id):
    with DEMO["lock"]:
        item = next((x for x in DEMO["models"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "模型版本不存在"}), 404
        if item["enabled"]:
            return jsonify({"message": "请先停用该模型再删除"}), 409
        DEMO["models"] = [x for x in DEMO["models"] if x["id"] != item_id]
        audit(DEMO, _actor(), "删除模型", f"{item['name']} {item['version']}", "已删除模型版本记录")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.post("/api/models/<int:item_id>/upload")
def api_models_upload(item_id):
    file = request.files.get("file")
    filename = _safe_filename(file.filename) if file else ""
    if not filename.lower().endswith(".onnx"):
        return jsonify({"message": "仅支持上传 ONNX .onnx 模型文件"}), 400
    with DEMO["lock"]:
        item = next((x for x in DEMO["models"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "模型版本不存在"}), 404
        item["file"] = filename
        item["size_mb"] = round((file.content_length or request.content_length or 0) / 1024 / 1024, 1) or item["size_mb"]
        audit(DEMO, _actor(), "替换权重", f"{item['name']} {item['version']}", f"权重文件={filename}")
        return jsonify({"ok": True, "item": item, "message": "演示模式仅校验文件后缀，未写入模型仓库",
                        "meta": {"source": "demo"}})


@app.post("/api/models/<int:item_id>/activate")
def api_models_activate(item_id):
    """灰度切换 / 启用指定模型版本。"""
    with DEMO["lock"]:
        target = next((x for x in DEMO["models"] if x["id"] == item_id), None)
        if not target:
            return jsonify({"message": "模型版本不存在"}), 404
        previous = next((x["version"] for x in DEMO["models"] if x["enabled"]), "-")
        for m in DEMO["models"]:
            m["enabled"] = m["id"] == item_id
        target["is_gray"] = False
        audit(DEMO, _actor(), "灰度切换", f"{target['name']} {target['version']}",
              f"主版本由 {previous} 切换至 {target['version']}")
        return jsonify({"ok": True, "item": target, "previous": previous, "meta": {"source": "demo"}})


@app.get("/api/models/objects")
def api_models_objects():
    """演示态返回已登记模型对应的对象列表；真实后端返回 MinIO 中全部 .onnx 对象。"""
    with DEMO["lock"]:
        items = [{"object_key": f"models/{m['id']}/{m['file']}", "file": m["file"],
                  "size_mb": m.get("size_mb", 0), "last_modified": m.get("created_at", "")}
                 for m in DEMO["models"] if str(m.get("file", "")).lower().endswith(".onnx")]
        return jsonify({"items": items, "meta": {"source": "demo"}})


@app.post("/api/models/<int:item_id>/bind")
def api_models_bind(item_id):
    body = _json_body()
    key = str(body.get("object_key") or "")
    with DEMO["lock"]:
        item = next((x for x in DEMO["models"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "模型版本不存在"}), 404
        if not key.lower().endswith(".onnx"):
            return jsonify({"message": "请选择 .onnx 对象"}), 400
        item["file"] = key.rsplit("/", 1)[-1]
        audit(DEMO, _actor(), "绑定已有模型", f"{item['name']} {item['version']}", f"绑定对象={key}")
        return jsonify({"ok": True, "item": item, "message": f"已绑定对象 {key}", "meta": {"source": "demo"}})


@app.post("/api/models/<int:item_id>/deactivate")
def api_models_deactivate(item_id):
    with DEMO["lock"]:
        item = next((x for x in DEMO["models"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "模型版本不存在"}), 404
        item["enabled"] = False
        item["is_gray"] = False
        audit(DEMO, _actor(), "停用模型", f"{item['name']} {item['version']}", "主版本已停用")
        return jsonify({"ok": True, "item": item, "meta": {"source": "demo"}})


@app.get("/api/models/compare")
def api_models_compare():
    ids = [int(x) for x in request.args.get("ids", "1,2").split(",") if x.strip().isdigit()]
    with DEMO["lock"]:
        rows = [dict(m) for m in DEMO["models"] if m["id"] in ids]
        return _payload(rows)


@app.get("/api/vlm-prompt")
def api_vlm_prompt():
    with DEMO["lock"]:
        return jsonify({"content": DEMO["vlm_prompt"], "meta": {"source": "demo"}})


@app.put("/api/vlm-prompt")
def api_vlm_prompt_save():
    body = _json_body()
    if not (body.get("content") or "").strip():
        return jsonify({"message": "提示词不能为空"}), 400
    with DEMO["lock"]:
        DEMO["vlm_prompt"] = body["content"]
        return jsonify({"ok": True, "content": DEMO["vlm_prompt"], "meta": {"source": "demo"}})


# ---------------------------------------------------------------------------
# 巡检检测任务
# ---------------------------------------------------------------------------
@app.get("/api/tasks")
def api_tasks_list():
    with DEMO["lock"]:
        items, total, page, page_size = _filter_paginate(
            DEMO["tasks"], ["name", "status", "mode", "model_version", "data_names", "degraded"])
        return jsonify({"items": items, "total": total, "page": page, "page_size": page_size,
                        "meta": {"source": "demo", "updated_at": _now()}, "stages": STAGES})


def _validate_task(body: dict, store: dict):
    if not body.get("name"):
        return "任务名称为必填项"
    if not body.get("data_ids"):
        return "至少选择一项检测数据"
    if body.get("mode") and body["mode"] not in MODES:
        return "分析模式非法"
    yolo_t = float(body.get("yolo_threshold", 0.35))
    vlm_t = float(body.get("vlm_threshold", 0.65))
    if not (0 <= yolo_t <= 1 and 0 <= vlm_t <= 1):
        return "阈值必须在 0 到 1 之间"
    if body.get("model_id"):
        model = next((m for m in store["models"] if m["id"] == int(body["model_id"])), None)
        if not model or not model["enabled"]:
            return "所选 YOLO 模型不存在或未启用"
    return None


@app.post("/api/tasks")
def api_tasks_create():
    body = _json_body()
    with DEMO["lock"]:
        error = _validate_task(body, DEMO)
        if error:
            return jsonify({"message": error}), 400
        data_ids = [int(x) for x in body["data_ids"]]
        datasets = [d for d in DEMO["datasets"] if d["id"] in data_ids]
        if not datasets:
            return jsonify({"message": "所选检测数据不存在"}), 400
        model = next((m for m in DEMO["models"] if m["id"] == int(body["model_id"])), None)
        item = {"id": _next_id("tasks"), "name": body["name"], "data_ids": data_ids,
                "data_names": f"{datasets[0]['name']} 等 {len(datasets)} 项" if len(datasets) > 1 else datasets[0]["name"],
                "category_ids": [int(x) for x in body.get("category_ids", [])],
                "model_id": model["id"], "model_version": model["version"],
                "mode": body.get("mode", "yolo_crop_vlm"), "vlm_enabled": bool(body.get("vlm_enabled", True)),
                "yolo_threshold": float(body.get("yolo_threshold", 0.35)),
                "vlm_threshold": float(body.get("vlm_threshold", 0.65)),
                "low_conf_review": bool(body.get("low_conf_review", True)),
                "roi": body.get("roi", []), "frame_interval": int(body.get("frame_interval", 10)),
                "temporal_window": int(body.get("temporal_window", 5)),
                "rag_enabled": bool(body.get("rag_enabled", False)),
                "evidence_video": bool(body.get("evidence_video", False)),
                "status": "waiting", "stage_index": 0, "progress": 0, "degraded": False,
                "data_count": len(datasets), "defect_count": 0, "created_at": _now(), "updated_at": _now()}
        for d in datasets:
            d["linked_tasks"] = (d["linked_tasks"] + "、" if d["linked_tasks"] else "") + item["name"]
        DEMO["tasks"].append(item)
        return jsonify({"item": item, "meta": {"source": "demo"}}), 201


@app.put("/api/tasks/<int:item_id>")
def api_tasks_update(item_id):
    body = _json_body()
    with DEMO["lock"]:
        item = next((x for x in DEMO["tasks"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "任务不存在"}), 404
        merged = dict(item)
        merged.update(body)
        error = _validate_task(merged, DEMO)
        if error:
            return jsonify({"message": error}), 400
        for key in ("name", "mode", "vlm_enabled", "yolo_threshold", "vlm_threshold", "low_conf_review",
                    "roi", "frame_interval", "temporal_window", "rag_enabled", "evidence_video"):
            if key in body:
                item[key] = body[key]
        if "model_id" in body:
            model = next((m for m in DEMO["models"] if m["id"] == int(body["model_id"])), None)
            if model:
                item["model_id"], item["model_version"] = model["id"], model["version"]
        item["updated_at"] = _now()
        return jsonify({"item": item, "meta": {"source": "demo"}})


@app.post("/api/tasks/<int:item_id>/action")
def api_tasks_action(item_id):
    body = _json_body()
    action = body.get("action")
    if action not in ("start", "pause", "cancel", "retry"):
        return jsonify({"message": "非法任务操作"}), 400
    with DEMO["lock"]:
        item = next((x for x in DEMO["tasks"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "任务不存在"}), 404
        if action in ("start", "retry"):
            if not item["data_ids"]:
                return jsonify({"message": "无检测数据，无法启动任务"}), 400
            model = next((m for m in DEMO["models"] if m["id"] == item["model_id"] and m["enabled"]), None)
            if not model:
                return jsonify({"message": "YOLO 模型不可用，无法启动任务"}), 400
            item["status"], item["stage_index"], item["progress"], item["degraded"] = "parsing", 1, 8, False
        elif action == "pause":
            item["status"] = "paused"
        else:
            item["status"], item["stage_index"], item["progress"] = "canceled", 0, 0
        item["updated_at"] = _now()
        action_label = {"start": "启动", "retry": "重试", "pause": "暂停", "cancel": "取消"}[action]
        audit(DEMO, _actor(), f"任务{action_label}", item["name"],
              f"状态={item['status']} · 模型={item['model_version']}")
        return jsonify({"item": item, "meta": {"source": "demo"}})


@app.delete("/api/tasks/<int:item_id>")
def api_tasks_delete(item_id):
    with DEMO["lock"]:
        before = len(DEMO["tasks"])
        DEMO["tasks"] = [x for x in DEMO["tasks"] if x["id"] != item_id]
        if len(DEMO["tasks"]) == before:
            return jsonify({"message": "任务不存在"}), 404
        audit(DEMO, _actor(), "删除任务", f"任务 #{item_id}", "任务记录已删除")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.get("/api/tasks/<int:item_id>/progress")
def api_task_progress(item_id):
    with DEMO["lock"]:
        item = next((x for x in DEMO["tasks"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "任务不存在"}), 404
        stages = [{"key": k, "label": label, "done": idx <= item["stage_index"]}
                  for idx, (k, label) in enumerate(STAGES)]
        return jsonify({"task": item, "stages": stages, "meta": {"source": "demo"}})


# ---------------------------------------------------------------------------
# 缺陷记录与人工复核
# ---------------------------------------------------------------------------
@app.get("/api/defects")
def api_defects_list():
    with DEMO["lock"]:
        items, total, page, page_size = _filter_paginate(
            DEMO["defects"], ["id", "task_id", "category_code", "category_name", "severity",
                              "review_status", "degraded", "location.road_name", "location.stake",
                              "data_name", "task_name", "model_version"])
        defect_id = request.args.get("id")
        if defect_id:
            items = [x for x in DEMO["defects"] if str(x["id"]) == defect_id]
            total = len(items)
        return jsonify({"items": items, "total": total, "page": page, "page_size": page_size,
                        "meta": {"source": "demo", "updated_at": _now()}})


@app.put("/api/defects/<int:item_id>")
def api_defects_review(item_id):
    body = _json_body()
    with DEMO["lock"]:
        item = next((x for x in DEMO["defects"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "缺陷记录不存在"}), 404
        review = body.get("review_status", item["review_status"])
        if review not in ("pending", "confirmed", "corrected", "false_positive"):
            return jsonify({"message": "复核状态非法"}), 400
        changes = []
        for key in ("category_code", "category_name", "severity"):
            if key in body and body[key] != item[key]:
                item[key] = body[key]
                changes.append(f"{key}={body[key]}")
        if "remark" in body:
            item["remark"] = body["remark"]
        item["review_status"] = review
        item["is_false_positive"] = review == "false_positive"
        item["reviewed_by"] = _actor() if review != "pending" else ""
        item["reviewed_at"] = _now() if review != "pending" else ""
        action = {"confirmed": "复核确认", "corrected": "修正复核", "false_positive": "标记误报", "pending": "重新打开"}[review]
        audit(DEMO, _actor(), action, f"缺陷 #{item_id}",
              ("；".join(changes) or "保持原判定") + (f"；备注={item['remark']}" if item["remark"] else ""))
        return jsonify({"item": item, "meta": {"source": "demo"}})


@app.delete("/api/defects/<int:item_id>")
def api_defects_delete(item_id):
    with DEMO["lock"]:
        before = len(DEMO["defects"])
        DEMO["defects"] = [x for x in DEMO["defects"] if x["id"] != item_id]
        if len(DEMO["defects"]) == before:
            return jsonify({"message": "缺陷记录不存在"}), 404
        audit(DEMO, _actor(), "删除缺陷", f"缺陷 #{item_id}", "删除单条缺陷记录")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.post("/api/defects/batch")
def api_defects_batch():
    body = _json_body()
    ids = [int(x) for x in body.get("ids", [])]
    action = body.get("action")
    if not ids or action not in ("confirm", "false_positive", "export_samples", "delete"):
        return jsonify({"message": "请选择缺陷并指定合法批量操作"}), 400
    with DEMO["lock"]:
        if action == "delete":
            DEMO["defects"] = [d for d in DEMO["defects"] if d["id"] not in ids]
        else:
            for d in DEMO["defects"]:
                if d["id"] in ids:
                    if action == "confirm":
                        d["review_status"], d["is_false_positive"] = "confirmed", False
                    elif action == "false_positive":
                        d["review_status"], d["is_false_positive"] = "false_positive", True
                    if action in ("confirm", "false_positive"):
                        d["reviewed_by"], d["reviewed_at"] = _actor(), _now()
        label = {"confirm": "批量复核确认", "false_positive": "批量标记误报",
                 "export_samples": "样本回流", "delete": "批量删除"}[action]
        audit(DEMO, _actor(), label, f"{len(ids)} 条缺陷", f"IDS={','.join(map(str, ids[:20]))}")
    return jsonify({"ok": True, "affected": len(ids), "meta": {"source": "demo"}})


@app.get("/api/preview")
def api_preview():
    """结果预览与叠加：按数据或任务返回画布配置与缺陷框列表。"""
    data_id = request.args.get("data_id")
    task_id = request.args.get("task_id")
    with DEMO["lock"]:
        dataset = next((d for d in DEMO["datasets"] if str(d["id"]) == str(data_id)), DEMO["datasets"][0])
        items = [d for d in DEMO["defects"]
                 if d["data_id"] == dataset["id"]
                 and (not task_id or str(d["task_id"]) == str(task_id))]
        tasks = sorted(DEMO["tasks"], key=lambda t: t["id"], reverse=True)
        task = next((t for t in tasks if str(t["id"]) == str(task_id)), None) if task_id else None
        roi, roi_source = [[0.05, 0.1], [0.95, 0.9]], "default"
        if task is not None:
            roi, roi_source = (task["roi"] or [[0, 0], [1, 1]]), "task"
        elif items:
            owner = next((t for t in tasks if t["id"] == items[0]["task_id"]), None)
            if owner:
                roi, roi_source = (owner["roi"] or [[0, 0], [1, 1]]), "task"
        if roi_source != "task":
            owner = next((t for t in tasks if dataset["id"] in (t["data_ids"] or [])), None)
            if owner:
                roi, roi_source = (owner["roi"] or [[0, 0], [1, 1]]), "task"
        return jsonify({
            "dataset": dataset, "defects": items[:12],
            "task_id": task["id"] if task else (items[0]["task_id"] if items else None),
            "roi": roi, "roi_source": roi_source,
            "video_duration": dataset["duration"] or 96,
            "meta": {"source": "demo", "updated_at": _now()},
        })


# ---------------------------------------------------------------------------
# 规范文档与 RAG
# ---------------------------------------------------------------------------
@app.get("/api/standards")
def api_standards_list():
    with DEMO["lock"]:
        return _payload([dict(x) for x in DEMO["standards"]])


@app.get("/api/standards/rules")
def api_rules_list():
    with DEMO["lock"]:
        items, total, page, page_size = _filter_paginate(DEMO["rules"], ["code", "title", "status", "severity_basis"])
        return jsonify({"items": items, "total": total, "page": page, "page_size": page_size,
                        "meta": {"source": "demo", "updated_at": _now()}})


@app.post("/api/standards")
def api_standards_upload():
    file = request.files.get("file")
    filename = _safe_filename(file.filename) if file else ""
    if not filename.lower().endswith(".pdf"):
        return jsonify({"message": "仅支持上传 PDF 评定规范文档"}), 400
    with DEMO["lock"]:
        item = {"id": _next_id("standards"), "name": filename,
                "size": f"{round((file.content_length or request.content_length or 0) / 1024, 0)} KB",
                "chunks": 0, "rules": 0, "status": "processing", "bound_tasks": "", "updated_at": _now()}
        DEMO["standards"].insert(0, item)
        return jsonify({"item": item, "notice": "演示模式仅登记文件，不执行真实 PDF 解析",
                        "meta": {"source": "demo"}}), 201


@app.delete("/api/standards/<int:item_id>")
def api_standards_delete(item_id):
    with DEMO["lock"]:
        before = len(DEMO["standards"])
        DEMO["standards"] = [x for x in DEMO["standards"] if x["id"] != item_id]
        if len(DEMO["standards"]) == before:
            return jsonify({"message": "规范文档不存在"}), 404
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.delete("/api/standards/rules/<int:item_id>")
def api_rules_delete(item_id):
    with DEMO["lock"]:
        before = len(DEMO["rules"])
        DEMO["rules"] = [x for x in DEMO["rules"] if x["id"] != item_id]
        if len(DEMO["rules"]) == before:
            return jsonify({"message": "规则不存在"}), 404
        audit(DEMO, _actor(), "删除规则", f"#{item_id}", "删除单条规则")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.post("/api/standards/rules/batch")
def api_rules_batch_delete():
    try:
        ids = [int(x) for x in _json_body().get("ids", [])]
    except (TypeError, ValueError):
        return jsonify({"message": "ids 格式非法"}), 400
    with DEMO["lock"]:
        before = len(DEMO["rules"])
        DEMO["rules"] = [x for x in DEMO["rules"] if x["id"] not in ids]
        audit(DEMO, _actor(), "批量删除规则", f"{before - len(DEMO['rules'])} 条规则", f"IDS={ids[:20]}")
    return jsonify({"ok": True, "deleted": before - len(DEMO["rules"]), "meta": {"source": "demo"}})


@app.post("/api/standards/<int:item_id>/bind")
def api_standards_bind(item_id):
    body = _json_body()
    with DEMO["lock"]:
        item = next((x for x in DEMO["standards"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "规范文档不存在"}), 404
        item["bound_tasks"] = "、".join(body.get("tasks", []))
        return jsonify({"item": item, "meta": {"source": "demo"}})


# ---------------------------------------------------------------------------
# 巡检报告与导出
# ---------------------------------------------------------------------------
@app.get("/api/reports")
def api_reports_list():
    with DEMO["lock"]:
        return _payload([dict(x) for x in DEMO["reports"]])


@app.post("/api/reports")
def api_reports_create():
    body = _json_body()
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"message": "报告名称为必填项"}), 400
    fmt = body.get("format", "PDF")
    if fmt not in ("PDF", "Excel", "JSON"):
        return jsonify({"message": "导出格式仅支持 PDF / Excel / JSON"}), 400
    with DEMO["lock"]:
        defects = DEMO["defects"]
        item = {"id": _next_id("reports"), "name": name,
                "scope": body.get("scope", "全部路段 · 自定义筛选"), "format": fmt,
                "defect_count": len(defects), "severe_count": sum(1 for d in defects if d["severity"] == "critical"),
                "model_version": next((m["version"] for m in DEMO["models"] if m["enabled"]), "-"),
                "created_at": _now(), "created_by": _actor()}
        DEMO["reports"].insert(0, item)
        audit(DEMO, _actor(), "导出报告", name,
              f"格式={fmt} · 缺陷{item['defect_count']}条 · 模型={item['model_version']}")
        return jsonify({"item": item, "notice": "演示模式仅登记导出任务与审计日志", "meta": {"source": "demo"}}), 201


@app.delete("/api/reports/<int:item_id>")
def api_reports_delete(item_id):
    with DEMO["lock"]:
        before = len(DEMO["reports"])
        DEMO["reports"] = [x for x in DEMO["reports"] if x["id"] != item_id]
        if len(DEMO["reports"]) == before:
            return jsonify({"message": "报告记录不存在"}), 404
        audit(DEMO, _actor(), "删除报告", f"#{item_id}", "删除报告记录")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.post("/api/reports/batch")
def api_reports_batch_delete():
    try:
        ids = [int(x) for x in _json_body().get("ids", [])]
    except (TypeError, ValueError):
        return jsonify({"message": "ids 格式非法"}), 400
    with DEMO["lock"]:
        before = len(DEMO["reports"])
        DEMO["reports"] = [x for x in DEMO["reports"] if x["id"] not in ids]
        audit(DEMO, _actor(), "批量删除报告", f"{before - len(DEMO['reports'])} 条报告", f"IDS={ids[:20]}")
    return jsonify({"ok": True, "deleted": before - len(DEMO["reports"]), "meta": {"source": "demo"}})


@app.get("/api/reports/export")
def api_reports_export():
    fmt = request.args.get("format", "json").lower()
    with DEMO["lock"]:
        defects = DEMO["defects"]
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["编号", "类别", "严重度", "路段", "桩号", "YOLO置信度", "VLM结论", "复核状态", "模型版本"])
            for d in defects:
                writer.writerow([d["id"], d["category_name"], d["severity"], d["location"]["road_name"],
                                 d["location"]["stake"], d["yolo_conf"], d["vlm_conf"] or "未精细判断",
                                 d["review_status"], d["model_version"]])
            audit(DEMO, _actor(), "导出报告", "缺陷清单.csv", f"共 {len(defects)} 条记录")
            return Response("\ufeff" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                            headers={"Content-Disposition": "attachment; filename=defects.csv"})
        payload = {"exported_at": _now(), "format": fmt.upper(), "total": len(defects), "defects": defects}
        audit(DEMO, _actor(), "导出报告", f"缺陷数据.{fmt}", f"共 {len(defects)} 条记录")
        return jsonify(payload)


# ---------------------------------------------------------------------------
# 数据集与模型评估
# ---------------------------------------------------------------------------
@app.get("/api/evaluation")
def api_evaluation():
    with DEMO["lock"]:
        return _payload([dict(x) for x in DEMO["evaluation"]],
                        samples={"confirmed": sum(1 for d in DEMO["defects"] if d["review_status"] in ("confirmed", "corrected")),
                                 "false_positive": sum(1 for d in DEMO["defects"] if d["is_false_positive"]),
                                 "pending": sum(1 for d in DEMO["defects"] if d["review_status"] == "pending")})


@app.post("/api/evaluation/run")
def api_evaluation_run():
    body = _json_body()
    model_id = int(body.get("model_id", 1))
    dataset = body.get("dataset", "复核确认集-2026Q4（428 张）")
    with DEMO["lock"]:
        model = next((m for m in DEMO["models"] if m["id"] == model_id), None)
        if not model:
            return jsonify({"message": "模型版本不存在"}), 404
        row = {"model_id": model["id"], "version": model["version"], "dataset": dataset,
               "precision": model["precision"], "recall": model["recall"], "map50": model["map50"],
               "vlm_agreement": model["vlm_agreement"], "latency_ms": model["latency_ms"],
               "fps": model["fps"], "size_mb": model["size_mb"], "params": model["params"],
               "gpu_mem_mb": model["gpu_mem_mb"], "false_positive_samples": 0, "status": "评估完成（演示）"}
        DEMO["evaluation"].insert(0, row)
        audit(DEMO, _actor(), "生成评估", f"{model['name']} {model['version']}", f"数据集={dataset}")
        return jsonify({"item": row, "meta": {"source": "demo"}}), 201


@app.delete("/api/evaluation/<int:item_id>")
def api_evaluation_delete(item_id):
    with DEMO["lock"]:
        before = len(DEMO["evaluation"])
        DEMO["evaluation"] = [x for x in DEMO["evaluation"] if x["model_id"] != item_id and x.get("id") != item_id]
        if len(DEMO["evaluation"]) == before:
            return jsonify({"message": "评估记录不存在"}), 404
        audit(DEMO, _actor(), "删除评估", f"#{item_id}", "删除评估记录")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.post("/api/evaluation/batch")
def api_evaluation_batch_delete():
    try:
        ids = [int(x) for x in _json_body().get("ids", [])]
    except (TypeError, ValueError):
        return jsonify({"message": "ids 格式非法"}), 400
    with DEMO["lock"]:
        before = len(DEMO["evaluation"])
        DEMO["evaluation"] = [x for x in DEMO["evaluation"] if x["model_id"] not in ids and x.get("id") not in ids]
        audit(DEMO, _actor(), "批量删除评估", f"{before - len(DEMO['evaluation'])} 条记录", f"IDS={ids[:20]}")
    return jsonify({"ok": True, "deleted": before - len(DEMO["evaluation"]), "meta": {"source": "demo"}})


# ---------------------------------------------------------------------------
# 用户权限、审计日志与系统配置
# ---------------------------------------------------------------------------
@app.get("/api/users")
def api_users_list():
    with DEMO["lock"]:
        return _payload([dict(x) for x in DEMO["users"]])


@app.post("/api/users")
def api_users_create():
    body = _json_body()
    if not body.get("username") or not body.get("display_name"):
        return jsonify({"message": "用户名与显示名称为必填项"}), 400
    role = body.get("role", "inspector")
    if role not in ("admin", "reviewer", "inspector"):
        return jsonify({"message": "角色非法"}), 400
    with DEMO["lock"]:
        if any(x["username"] == body["username"] for x in DEMO["users"]):
            return jsonify({"message": "用户名已存在"}), 409
        item = {"id": _next_id("users"), "username": body["username"], "display_name": body["display_name"],
                "role": role, "role_label": {"admin": "管理员", "reviewer": "复核员", "inspector": "巡检员"}[role],
                "menus": body.get("menus", "仪表板、检测数据、检测任务、缺陷记录"),
                "data_scope": body.get("data_scope", "本部门路段"), "enabled": True, "updated_at": _now()}
        DEMO["users"].append(item)
        audit(DEMO, _actor(), "新增用户", item["display_name"], f"角色={item['role_label']}")
        return jsonify({"item": item, "meta": {"source": "demo"}}), 201


@app.put("/api/users/<int:item_id>")
def api_users_update(item_id):
    body = _json_body()
    with DEMO["lock"]:
        item = next((x for x in DEMO["users"] if x["id"] == item_id), None)
        if not item:
            return jsonify({"message": "用户不存在"}), 404
        for key in ("display_name", "role", "menus", "data_scope", "enabled"):
            if key in body:
                item[key] = body[key]
        if "role" in body:
            item["role_label"] = {"admin": "管理员", "reviewer": "复核员", "inspector": "巡检员"}.get(body["role"], "巡检员")
        item["updated_at"] = _now()
        audit(DEMO, _actor(), "修改权限", item["display_name"], f"角色={item['role_label']} · 数据权限={item['data_scope']}")
        return jsonify({"item": item, "meta": {"source": "demo"}})


@app.delete("/api/users/<int:item_id>")
def api_users_delete(item_id):
    with DEMO["lock"]:
        if item_id == 1:
            return jsonify({"message": "内置管理员账号不可删除"}), 400
        before = len(DEMO["users"])
        DEMO["users"] = [x for x in DEMO["users"] if x["id"] != item_id]
        if len(DEMO["users"]) == before:
            return jsonify({"message": "用户不存在"}), 404
        audit(DEMO, _actor(), "删除用户", f"用户 #{item_id}", "账号已删除")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.get("/api/audit")
def api_audit_list():
    with DEMO["lock"]:
        items, total, page, page_size = _filter_paginate(DEMO["audit_logs"], ["actor", "action", "target", "result"])
        return jsonify({"items": items, "total": total, "page": page, "page_size": page_size,
                        "meta": {"source": "demo", "updated_at": _now()}})


@app.get("/api/settings")
def api_settings():
    with DEMO["lock"]:
        return jsonify({"content": DEMO["settings_text"], "reload_history": DEMO["reload_history"],
                        "meta": {"source": "demo", "updated_at": _now()}})


@app.put("/api/settings")
def api_settings_save():
    content = _json_body().get("content", "")
    errors = []
    for idx, line in enumerate(content.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if "=" not in s:
            errors.append(f"第 {idx} 行缺少 '='：{s}")
    if errors:
        return jsonify({"message": "配置校验失败", "errors": errors}), 400
    with DEMO["lock"]:
        DEMO["settings_text"] = content
        audit(DEMO, _actor(), "修改配置", "系统运行参数", "配置已校验并保存")
        return jsonify({"ok": True, "message": "配置已保存（演示，未触发真实热重载）",
                        "meta": {"source": "demo", "updated_at": _now()}})


@app.post("/api/settings/reload")
def api_settings_reload():
    with DEMO["lock"]:
        entry = {"time": _now(), "scope": "YOLO Worker / VLM Consumer / Saver / Flask",
                 "result": "success", "detail": "演示模式：已模拟热重载广播"}
        DEMO["reload_history"].insert(0, entry)
        audit(DEMO, _actor(), "热重载", "全部服务", entry["detail"])
        return jsonify({"ok": True, "entry": entry, "meta": {"source": "demo"}})


@app.delete("/api/settings/reload-history")
def api_settings_reload_history_delete():
    body = _json_body()
    ids = {str(x) for x in (body.get("ids") or [])}
    delete_all = bool(body.get("all"))
    with DEMO["lock"]:
        before = len(DEMO["reload_history"])
        if delete_all:
            DEMO["reload_history"] = []
        elif ids:
            DEMO["reload_history"] = [h for h in DEMO["reload_history"] if str(h.get("time")) not in ids]
        removed = before - len(DEMO["reload_history"])
        if removed:
            audit(DEMO, _actor(), "删除热重载历史", "热重载记录", f"删除 {removed} 条")
    return jsonify({"ok": True, "deleted": removed, "meta": {"source": "demo"}})


# ---------------------------------------------------------------------------
# 巡检助手会话
# ---------------------------------------------------------------------------
@app.get("/api/chat/sessions")
def api_chat_sessions():
    with DEMO["lock"]:
        return _payload([dict(x) for x in DEMO["chat_sessions"]])


@app.post("/api/chat/sessions")
def api_chat_session_create():
    body = _json_body()
    with DEMO["lock"]:
        item = {"id": f"sess_{int(time.time() * 1000)}",
                "title": body.get("title") or "新的巡检咨询", "mode": body.get("mode", "query"),
                "updated_at": _now()}
        DEMO["chat_sessions"].insert(0, item)
        DEMO["chat_messages"][item["id"]] = []
        return jsonify({"item": item, "meta": {"source": "demo"}}), 201


@app.delete("/api/chat/sessions")
def api_chat_sessions_batch_delete():
    try:
        ids = [str(x) for x in _json_body().get("ids", [])]
    except (TypeError, ValueError):
        return jsonify({"message": "ids 格式非法"}), 400
    with DEMO["lock"]:
        before = len(DEMO["chat_sessions"])
        DEMO["chat_sessions"] = [s for s in DEMO["chat_sessions"] if s["id"] not in ids]
        for sid in ids:
            DEMO["chat_messages"].pop(sid, None)
        audit(DEMO, _actor(), "删除会话", f"{before - len(DEMO['chat_sessions'])} 条会话", f"IDS={ids[:10]}")
    return jsonify({"ok": True, "deleted": before - len(DEMO["chat_sessions"]), "meta": {"source": "demo"}})


@app.delete("/api/chat/sessions/<session_id>")
def api_chat_session_delete(session_id):
    with DEMO["lock"]:
        before = len(DEMO["chat_sessions"])
        DEMO["chat_sessions"] = [s for s in DEMO["chat_sessions"] if s["id"] != session_id]
        DEMO["chat_messages"].pop(session_id, None)
        if len(DEMO["chat_sessions"]) == before:
            return jsonify({"message": "会话不存在"}), 404
        audit(DEMO, _actor(), "删除会话", session_id, "会话及其消息已删除")
    return jsonify({"ok": True, "meta": {"source": "demo"}})


@app.get("/api/chat/sessions/<session_id>/messages")
def api_chat_messages(session_id):
    with DEMO["lock"]:
        return _payload(DEMO["chat_messages"].get(session_id, []))


@app.delete("/api/chat/sessions/<session_id>/messages")
def api_chat_messages_clear(session_id):
    with DEMO["lock"]:
        DEMO["chat_messages"][session_id] = []
    return jsonify({"ok": True, "meta": {"source": "demo"}})


# ---------------------------------------------------------------------------
# SSE 流式接口
# ---------------------------------------------------------------------------
def _sse_response(generator):
    return Response(stream_with_context(generator), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


def _sse_data(obj) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


@app.get("/api/stream/assistant")
def api_stream_assistant():
    question = (request.args.get("q") or "").strip()
    mode = request.args.get("mode", "query")

    def gen():
        if not question:
            yield _sse_data({"type": "done", "content": "请输入巡检问题后再发送。"})
            return
        if mode == "draft":
            steps = ["解析巡检意图与路段关键词", "匹配已上传检测数据", "匹配启用模型与缺陷类别", "生成检测任务草稿（未启动）"]
            for idx, step in enumerate(steps, 1):
                yield _sse_data({"type": "step", "index": idx, "total": len(steps), "text": step, "status": "running"})
                time.sleep(0.28)
                yield _sse_data({"type": "step", "index": idx, "total": len(steps), "text": step, "status": "done"})
            data = DEMO["datasets"][0]
            model = next((m for m in DEMO["models"] if m["enabled"]), DEMO["models"][0])
            yield _sse_data({"type": "task_draft", "draft": {
                "name": f"助手草稿 · {question[:16]}", "data_ids": [data["id"]], "data_name": data["name"],
                "road_name": data["road_name"], "model_id": model["id"], "model_version": model["version"],
                "mode": "yolo_crop_vlm", "yolo_threshold": 0.35, "vlm_threshold": 0.65,
                "rag_enabled": True, "evidence_video": True,
            }})
            answer = (f"已根据「{question}」生成检测任务草稿：数据匹配到【{data['name']}】（{data['road_name']} {data['stake']}），"
                      f"模型为 {model['version']}。草稿未启动，请确认后创建。")
        else:
            yield _sse_data({"type": "thinking", "text": "正在检索任务、缺陷统计与路段信息..."})
            time.sleep(0.2)
            with DEMO["lock"]:
                payload = dashboard_payload(DEMO)
                s = payload["stats"]
            if any(k in question for k in ("严重", "缺陷", "统计", "桩号")):
                answer = (f"当前共记录 {s['defects_total']} 条缺陷，其中严重缺陷 {s['severe']} 条、"
                          f"待复核 {s['pending_review']} 条、VLM 未精细判断（降级）{s['degraded']} 条。"
                          "高发类别为裂缝与坑槽，主要集中在 G320 沪闵路 K12+350 至 K12+800。")
            elif any(k in question for k in ("任务", "进度", "队列")):
                answer = (f"当前共有 {s['tasks']} 个巡检检测任务，运行中 {s['tasks_running']} 个。"
                          "VLM 队列延迟超过阈值时自动降级，缺陷记录会标记「未精细判断」并保留 YOLO 粗筛结果。")
            elif any(k in question for k in ("规范", "RAG", "严重度")):
                answer = "已解析 2 份评定规范，共 95 条规则；任务开启 RAG 后将相关规则注入 VLM 提示词，输出严重度判定依据。"
            else:
                answer = (f"我是道路巡检助手，已收到「{question}」。我可以查询任务、缺陷、路段统计，"
                          "或切换到「创建任务草稿」通过自然语言生成待确认的检测任务。")
        for start in range(0, len(answer), 12):
            yield _sse_data({"type": "delta", "content": answer[start:start + 12]})
            time.sleep(0.025)
        yield _sse_data({"type": "done", "content": answer})

    return _sse_response(gen())


@app.get("/api/stream/tasks/<int:item_id>")
def api_stream_task_progress(item_id):
    def gen():
        with DEMO["lock"]:
            task = next((x for x in DEMO["tasks"] if x["id"] == item_id), None)
        if not task:
            yield _sse_data({"type": "error", "message": "任务不存在"})
            return
        for idx, (key, label) in enumerate(STAGES):
            yield _sse_data({"type": "stage", "index": idx, "total": len(STAGES), "key": key,
                             "label": label, "done": idx <= task["stage_index"],
                             "progress": min(100, int((idx + 1) / len(STAGES) * 100))})
            time.sleep(0.25)
        yield _sse_data({"type": "done", "task": task})

    return _sse_response(gen())


@app.get("/api/stream/standards/<int:item_id>")
def api_stream_standards(item_id):
    def gen():
        steps = ["提取 PDF 文本层", "按语义与章节分块", "提取结构化评定规则", "规则向量化并写入知识库"]
        for idx, step in enumerate(steps, 1):
            yield _sse_data({"type": "progress", "percent": idx * 25, "step": step})
            time.sleep(0.25)
        yield _sse_data({"type": "done", "percent": 100, "message": "规范解析完成（演示）"})

    return _sse_response(gen())


# ---------------------------------------------------------------------------
# 后端代理兜底
# ---------------------------------------------------------------------------
@app.route("/api/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
def api_proxy(subpath):
    if config.backend_api_base_url:
        url = f"{config.backend_api_base_url}/api/{subpath}"
        try:
            resp = _backend_session.request(
                request.method, url,
                params=request.args.to_dict(),
                json=_json_body() if request.is_json else None,
                headers={k: v for k, v in request.headers if k.lower() not in ("host", "content-length")},
                timeout=config.api_timeout,
            )
            return Response(resp.content, status=resp.status_code,
                            content_type=resp.headers.get("Content-Type", "application/json"))
        except requests.RequestException as exc:
            return jsonify({"message": f"后端服务不可达：{type(exc).__name__}", "detail": str(exc)}), 502
    return jsonify({"message": f"接口 /api/{subpath} 未实现；请配置 BACKEND_API_BASE_URL 接入后端", "demo_mode": True}), 404


if __name__ == "__main__":
    app.run(host=config.host, port=config.port, debug=config.debug, threaded=True)
