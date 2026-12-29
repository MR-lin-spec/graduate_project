"""仪表板、运行监控、系统配置、对象媒体访问与回流样本接口。"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
from collections import Counter
from datetime import datetime, timedelta

from flask import Blueprint, Response, jsonify, request
from sqlalchemy import select

from backend import cache, storage
from backend.config import config
from backend.db import get_session, session_scope
from backend.orm import Dataset, Defect, FeedbackSample, ModelVersion, SystemSetting, Task
from backend.pipeline import STAGES
from backend.routes._helpers import err, json_body, ok
from backend.security import actor_name, audit, current_user, in_data_scope
from backend.serializers import iso_now, payload, serialize

bp = Blueprint("system", __name__, url_prefix="/api")
SETTINGS_KEY = "runtime_settings"
HISTORY_KEY = "reload_history"
DEFAULT_SETTINGS = (
    "# 道路缺陷巡检智能分析系统运行配置\n"
    f"YOLO_INFER_BATCH_SIZE={config.yolo_batch_size}\n"
    f"YOLO_COARSE_THRESHOLD={config.yolo_coarse_threshold}\n"
    f"VLM_CONFIDENCE_THRESHOLD=0.65\n"
    f"VLM_QUEUE_DELAY_THRESHOLD={config.vlm_queue_delay_threshold}\n"
    f"VIDEO_FRAME_INTERVAL=10\n"
    f"TEMPORAL_WINDOW_SECONDS=5\n"
    f"EVIDENCE_VIDEO_SECONDS={config.evidence_video_seconds}\n"
    "LOW_CONFIDENCE_REVIEW=true\n"
)


def _setting(db, key: str, default: str = "") -> str:
    row = db.get(SystemSetting, key)
    return row.value if row else default


def _save_setting(db, key: str, value: str) -> None:
    row = db.get(SystemSetting, key)
    if row:
        row.value = value
        row.updated_at = iso_now()
    else:
        db.add(SystemSetting(key=key, value=value, updated_at=iso_now()))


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
    """多路径探测 GPU/CUDA：torch CUDA、nvidia-smi、驱动可见性，给出不可用原因。"""
    info = {
        "cuda_available": False, "device_count": 0, "torch_version": "",
        "torch_cuda_compiled": "", "cuda_visible_devices": os.getenv("CUDA_VISIBLE_DEVICES", ""),
        "nvidia_smi_ok": False, "nvidia_smi_detail": "", "device": "", "memory_mb": 0,
        "reason": "", "hint": "",
    }
    try:
        import torch
        info["torch_version"] = torch.__version__
        info["torch_cuda_compiled"] = torch.version.cuda or ""
        info["cuda_available"] = bool(torch.cuda.is_available())
        info["device_count"] = torch.cuda.device_count()
        if info["cuda_available"]:
            info["device"] = torch.cuda.get_device_name(0)
            info["memory_mb"] = round(torch.cuda.get_device_properties(0).total_memory / 1024 / 1024)
    except Exception as exc:  # noqa: BLE001
        info["reason"] = f"torch CUDA 初始化异常：{type(exc).__name__}: {exc}"

    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=config.probe_timeout,
        )
        if out.returncode == 0 and out.stdout.strip():
            info["nvidia_smi_ok"] = True
            info["nvidia_smi_detail"] = out.stdout.strip().splitlines()[0]
            if not info["cuda_available"]:
                info["device"] = info["nvidia_smi_detail"].split(",")[0].strip()
        else:
            info["nvidia_smi_detail"] = (out.stderr or out.stdout or "nvidia-smi 无输出").strip()
    except (OSError, subprocess.SubprocessError) as exc:
        info["nvidia_smi_detail"] = f"nvidia-smi 探测失败：{type(exc).__name__}: {exc}"

    if not info["cuda_available"]:
        if info["nvidia_smi_ok"]:
            info["reason"] = info["reason"] or "nvidia-smi 可见 GPU，但 CUDA 运行时不可用（驱动/容器命名空间/CUDA 版本不匹配）"
            info["hint"] = "请确认服务运行在可访问 /dev/nvidia* 的宿主机或 GPU 容器，且驱动与 PyTorch CUDA 版本兼容；当前 ONNX Runtime 自动回退 CPU"
        else:
            info["reason"] = info["reason"] or f"驱动不可达：{info['nvidia_smi_detail'][:160]}"
            info["hint"] = f"PyTorch 编译 CUDA {info['torch_cuda_compiled'] or '未知'}；当前进程无法与 NVIDIA 驱动通信，ONNX Runtime 使用 CPUExecutionProvider"
    return info


def _resource_info() -> dict:
    try:
        import psutil
        vm = psutil.virtual_memory()
        return {"cpu_percent": psutil.cpu_percent(interval=None), "cpu_count": psutil.cpu_count(),
                "mem_percent": vm.percent, "mem_used_gb": round(vm.used / 1024 ** 3, 1),
                "mem_total_gb": round(vm.total / 1024 ** 3, 1)}
    except Exception:  # noqa: BLE001
        return {"cpu_percent": 0, "cpu_count": 0, "mem_percent": 0, "mem_used_gb": 0, "mem_total_gb": 0}


@bp.get("/version")
def version_info():
    return ok(name="road-defect-inspection-backend", version="2.2.0-onnx",
              inference="onnx_only", updated_at=iso_now(), meta={"source": "mysql"})


@bp.get("/dashboard")
def dashboard():
    user = current_user()
    range_key = request.args.get("range", "today")
    db = get_session()
    datasets = [d for d in db.scalars(select(Dataset)).all() if in_data_scope(user, d.road_name, d.name)]
    tasks = [t for t in db.scalars(select(Task)).all() if in_data_scope(user, "", t.name)]
    defects = [serialize(d) for d in db.scalars(select(Defect)).all()
               if in_data_scope(user, d.road_name, d.task_name)]
    defects.sort(key=lambda x: x["created_at"], reverse=True)

    today = datetime.now().date()
    today_count = 0
    for d in defects:
        try:
            if datetime.fromisoformat(d["created_at"]).date() == today:
                today_count += 1
        except ValueError:
            continue

    if range_key == "7d":
        labels = [(datetime.now() - timedelta(days=6 - i)).strftime("%m-%d") for i in range(7)]
    elif range_key == "30d":
        labels = [(datetime.now() - timedelta(days=29 - i)).strftime("%m-%d") for i in range(30)]
    else:
        labels = [f"{h:02d}:00" for h in range(0, 24, 3)]

    buckets = Counter()
    for d in defects:
        try:
            dt = datetime.fromisoformat(d["created_at"])
        except ValueError:
            continue
        if range_key == "today":
            if dt.date() == today:
                buckets[f"{dt.hour // 3 * 3:02d}:00"] += 1
        else:
            buckets[dt.strftime("%m-%d")] += 1
    trend = [{"label": lab, "value": buckets.get(lab, 0)} for lab in labels]

    def to_dist(mapping):
        return [{"label": k, "value": v} for k, v in sorted(mapping.items(), key=lambda x: -x[1])]

    cat_dist = Counter(d["category_name"] for d in defects if d["category_name"])
    sev_dist = Counter(d["severity"] for d in defects)
    road_dist = Counter(d["location"]["road_name"] for d in defects if d["location"]["road_name"])
    return jsonify({
        "stats": {
            "images": sum(1 for d in datasets if d.kind == "image"),
            "videos": sum(1 for d in datasets if d.kind == "video"),
            "datasets": len(datasets), "tasks": len(tasks),
            "tasks_running": sum(1 for t in tasks if t.status not in ("done", "failed", "canceled", "stopped")),
            "defects_today": today_count, "defects_total": len(defects),
            "severe": sum(1 for d in defects if d["severity"] == "critical"),
            "pending_review": sum(1 for d in defects if d["review_status"] == "pending"),
            "degraded": sum(1 for d in defects if d["degraded"]),
            "false_positive": sum(1 for d in defects if d["is_false_positive"]),
        },
        "trend": trend, "category_dist": to_dist(cat_dist),
        "severity_dist": to_dist(sev_dist), "road_dist": to_dist(road_dist),
        "recent_defects": defects[:8], "range": range_key,
        "meta": {"source": "mysql", "updated_at": iso_now()},
    })


@bp.get("/health")
def health():
    minio_host, _, minio_port = config.minio_endpoint.partition(":")
    checks = [
        ("MySQL", f"{config.mysql_host}:{config.mysql_port}", *_probe(config.mysql_host, config.mysql_port)),
        ("Redis", f"{config.redis_host}:{config.redis_port}", cache.ping(), "可连接" if cache.ping() else "不可达"),
        ("MinIO", config.minio_endpoint, *_probe(minio_host, int(minio_port or 9000))),
        ("FFmpeg", "本地可执行文件", *_ffmpeg_version()),
    ]
    services = [{"name": n, "address": a, "status": "online" if ok_ else "offline", "detail": d}
                for n, a, ok_, d in checks]
    gpu = _gpu_info()
    services.append({
        "name": "GPU / CUDA",
        "address": gpu["device"] or f"torch CUDA {gpu['torch_cuda_compiled'] or '未知'}",
        "status": "online" if gpu["cuda_available"] else "degraded" if gpu["nvidia_smi_ok"] else "offline",
        "detail": (gpu["device"] + " · " + gpu["nvidia_smi_detail"]) if gpu["cuda_available"]
                  else (gpu["reason"] + "；" + gpu["hint"]),
    })
    db = get_session()
    active_model = db.scalars(select(ModelVersion).where(ModelVersion.enabled.is_(True))).first()
    degraded_defects = sum(1 for d in db.scalars(select(Defect)).all() if d.degraded)
    queue = cache.queue_length()
    worker = cache.worker_alive()
    vlm_degraded = not config.vlm_configured or queue > config.vlm_queue_delay_threshold
    engines = [
        {"name": "YOLO 粗筛引擎", "subtitle": "图片/抽帧目标检测与候选框生成", "icon": "bi-cpu", "tone": "blue",
         "status": "running" if worker else "offline",
         "active_model": active_model.version if active_model else "未启用模型",
         "queue": queue, "concurrency": config.yolo_batch_size,
         "detail": "ONNX Runtime / Redis Worker 在线" if worker
                   else "Worker 未运行，请启动 scripts/start-backend.sh 的 worker"},
        {"name": "VLM 精细判断", "subtitle": "缺陷类别、严重度与判定依据输出", "icon": "bi-robot", "tone": "orange",
         "status": "degraded" if vlm_degraded else "running",
         "active_model": config.vlm_model or "未配置云端/本地端点",
         "queue": queue, "concurrency": 1,
         "detail": "未配置 VLM_API_BASE_URL/VLM_API_KEY，保留 YOLO 粗筛结果" if not config.vlm_configured
                   else ("队列积压，进入降级模式" if vlm_degraded else "端点已配置")},
        {"name": "存储与证据服务", "subtitle": "原图/抽帧/证据视频落盘与检索", "icon": "bi-hdd-stack", "tone": "cyan",
         "status": "online" if services[2]["status"] == "online" else "offline",
         "active_model": f"MinIO / {config.minio_bucket}", "queue": 0, "concurrency": 0,
         "detail": services[2]["detail"]},
    ]
    return jsonify({
        "services": services, "engines": engines,
        "metrics": {
            "queue_length": queue, "vlm_degraded": vlm_degraded, "degraded_defects": degraded_defects,
            "active_model_version": active_model.version if active_model else "-",
            "concurrency": config.yolo_batch_size, "worker_alive": worker,
            "gpu": gpu, "resource": _resource_info(),
        },
        "stages": [{"key": k, "label": label} for k, label in STAGES],
        "meta": {"source": "mysql", "updated_at": iso_now(),
                 "notice": "MySQL/Redis/MinIO/FFmpeg/GPU/CPU 为运行时实时探测"},
    })


@bp.get("/settings")
def get_settings():
    with session_scope() as db:
        history = json.loads(_setting(db, HISTORY_KEY, "[]"))
        return ok(content=_setting(db, SETTINGS_KEY, DEFAULT_SETTINGS),
                  reload_history=history, meta={"source": "mysql", "updated_at": iso_now()})


@bp.put("/settings")
def save_settings():
    content = str(json_body().get("content", ""))
    errors = []
    for idx, line in enumerate(content.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if "=" not in s:
            errors.append(f"第 {idx} 行缺少 '='：{s}")
    if errors:
        return err("配置校验失败", 400, errors=errors)
    with session_scope() as db:
        _save_setting(db, SETTINGS_KEY, content)
        audit(db, actor_name(), "修改配置", "系统运行参数", "配置已校验并保存至 MySQL")
        return ok(message="配置已保存；点击「热重载」广播至 Worker",
                  meta={"source": "mysql", "updated_at": iso_now()})


@bp.post("/settings/reload")
def reload_settings():
    with session_scope() as db:
        entry = cache.broadcast_reload("YOLO Worker / VLM Consumer / Saver / Flask",
                                       "配置热重载广播已通过 Redis Pub/Sub 下发")
        history = json.loads(_setting(db, HISTORY_KEY, "[]"))
        history.insert(0, entry)
        _save_setting(db, HISTORY_KEY, json.dumps(history[:20], ensure_ascii=False))
        audit(db, actor_name(), "热重载", "全部服务", entry["detail"])
        return ok(entry=entry, meta={"source": "mysql"})


@bp.delete("/settings/reload-history")
def delete_reload_history():
    """按时间键删除单条或全部热重载历史，避免记录无限累积。"""
    body = json_body()
    ids = {str(x) for x in (body.get("ids") or [])}
    delete_all = bool(body.get("all"))
    with session_scope() as db:
        history = json.loads(_setting(db, HISTORY_KEY, "[]"))
        before = len(history)
        if delete_all:
            history = []
        elif ids:
            history = [h for h in history if str(h.get("time")) not in ids]
        _save_setting(db, HISTORY_KEY, json.dumps(history[:20], ensure_ascii=False))
        removed = before - len(history)
        if removed:
            audit(db, actor_name(), "删除热重载历史", "热重载记录", f"删除 {removed} 条")
        return ok(deleted=removed, meta={"source": "mysql"})


@bp.get("/samples")
def list_samples():
    return payload([serialize(x) for x in get_session().scalars(select(FeedbackSample)).all()])


@bp.get("/media/<path:object_key>")
def media(object_key: str):
    """代理读取 MinIO 对象（证据图、证据视频、报告文件）；禁止路径穿越。"""
    key = object_key.replace("\\", "/")
    if ".." in key.split("/") or not storage.exists(key):
        return err("对象不存在", 404)
    data = storage.get_bytes(key)
    ext = key.rsplit(".", 1)[-1].lower()
    mime = {
        "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
        "mp4": "video/mp4", "pdf": "application/pdf", "csv": "text/csv; charset=utf-8",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "json": "application/json",
    }.get(ext, "application/octet-stream")
    total = len(data)
    range_hdr = request.headers.get("Range")
    if range_hdr and range_hdr.startswith("bytes="):
        try:
            spec = range_hdr[6:].split(",")[0].strip()
            start_s, end_s = spec.split("-", 1)
            if start_s == "":
                suffix = int(end_s)
                start, end = max(0, total - suffix), total - 1
            else:
                start = int(start_s)
                end = min(total - 1, int(end_s)) if end_s else total - 1
            if start < 0 or start >= total or end < start:
                return Response(status=416, headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"})
            chunk = data[start:end + 1]
            return Response(chunk, status=206, mimetype=mime, headers={
                "Content-Range": f"bytes {start}-{end}/{total}",
                "Accept-Ranges": "bytes", "Content-Length": str(len(chunk)),
                "Cache-Control": "private, max-age=300",
            })
        except (ValueError, TypeError):
            pass
    return Response(data, mimetype=mime,
                    headers={"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=300"})
