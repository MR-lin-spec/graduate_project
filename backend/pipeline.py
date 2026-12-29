"""检测数据解析、YOLO 粗筛、VLM 精细判断、证据生成与单次持久化管线。

设计约束：
- 解析失败保留原始对象与错误原因，单文件异常不影响同任务其它文件；
- YOLO 不可用时按任务策略失败或标记降级；
- VLM 不可用/超时/队列积压时保留 YOLO 粗筛结果并标记「未精细判断」；
- 跨帧去重与轨迹聚合由 IoU 跟踪 + dedup_key 唯一约束 + Redis SETNX 三重保证。
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps
from sqlalchemy import select

from backend import cache, storage
from backend.algolog import get_logger
from backend.config import config
from backend.db import session_scope
from backend.orm import Category, Dataset, Defect, ModelVersion, Rule, SystemSetting, Task
from backend.serializers import iso_now

log = logging.getLogger("rdi.pipeline")
yolo_log = get_logger("yolo")
vlm_log = get_logger("vlm")
task_log = get_logger("task")

STAGES = [
    ("waiting", "等待调度"), ("parsing", "文件解析"), ("extracting", "视频抽帧"),
    ("yolo", "YOLO 粗筛"), ("vlm", "VLM 精细判断"), ("review_pending", "待复核"), ("done", "完成"),
]
SEVERITY_ORDER = ["minor", "major", "critical"]
SEVERITY_LABEL = {"minor": "轻微", "major": "较重", "critical": "严重"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv"}
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


@dataclass
class Candidate:
    dataset: Dataset
    frame: np.ndarray
    frame_idx: int
    frame_time: str
    bbox: list[float]
    yolo_conf: float
    category_code: str
    category_name: str
    track_id: str
    dedup_key: str


def _safe_name(name: str) -> str:
    return os.path.basename((name or "").replace("\\", "/"))


def _fmt_size(num_bytes: int) -> str:
    return f"{round(num_bytes / 1024 / 1024, 1)} MB"


def _fmt_time(seconds: float) -> str:
    sec = max(0, int(seconds))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _font(size: int = 18):
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _exif_summary(img: Image.Image) -> tuple[str, str, str]:
    """返回 (exif 摘要, GPS 字符串, 采集时间)。"""
    try:
        exif = img.getexif()
    except Exception:  # noqa: BLE001
        return "EXIF 读取失败", "", ""
    parts = []
    gps, captured = "", ""
    dt = exif.get(36867) or exif.get(306) or ""
    if dt:
        captured = str(dt).replace(":", "-", 2)
        parts.append(f"采集时间 {captured}")
    # GPS IFD 位于 34853
    try:
        gps_ifd = exif.get_ifd(34853)
        if gps_ifd and 2 in gps_ifd and 4 in gps_ifd:
            lat = _dms(gps_ifd[2], gps_ifd.get(1, "N"))
            lon = _dms(gps_ifd[4], gps_ifd.get(3, "E"))
            gps = f"{lat:.5f}, {lon:.5f}"
            parts.append(f"GPS {gps}")
    except Exception:  # noqa: BLE001
        pass
    orientation = exif.get(274)
    if orientation:
        parts.append(f"方向标记 {orientation}")
    return "；".join(parts) or "无 EXIF 信息", gps, captured


def _dms(values, ref: str) -> float:
    try:
        d, m, s = float(values[0]), float(values[1]), float(values[2])
        val = d + m / 60 + s / 3600
        return -val if ref in ("S", "W") else val
    except (TypeError, ValueError, IndexError):
        return 0.0


def parse_dataset(dataset: Dataset, data: bytes) -> None:
    """解析上传数据、写入 MinIO 并更新元数据；失败时保留原对象与错误原因。"""
    name = dataset.name
    ext = os.path.splitext(name)[1].lower()
    dataset.object_key = storage.put_bytes(
        f"datasets/{dataset.id}/{name}", data,
        "video/mp4" if ext in VIDEO_EXTS else "application/zip" if ext == ".zip" else "image/jpeg",
    )
    dataset.file_size = _fmt_size(len(data))
    dataset.status = "parsed"
    dataset.error = ""
    try:
        if ext == ".zip":
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                images = [n for n in zf.namelist() if not n.endswith("/") and os.path.splitext(n)[1].lower() in IMAGE_EXTS]
                if not images:
                    raise ValueError("压缩包内未找到受支持的图片文件")
                for idx, inner in enumerate(images):
                    raw = zf.read(inner)
                    key = f"datasets/{dataset.id}/frames/{idx}_{_safe_name(inner)}"
                    storage.put_bytes(key, raw)
                    with Image.open(io.BytesIO(raw)) as im:
                        im.verify()
                    if idx == 0:
                        with Image.open(io.BytesIO(raw)) as im:
                            dataset.width, dataset.height = im.size
                            exif, gps, captured = _exif_summary(im)
                            dataset.exif = f"压缩包内含 {len(images)} 张图片；{exif}"
                            dataset.gps = dataset.gps or gps
                            dataset.captured_at = dataset.captured_at or captured or iso_now()
                dataset.frames = len(images)
        elif ext in IMAGE_EXTS:
            with Image.open(io.BytesIO(data)) as im:
                dataset.width, dataset.height = im.size
                exif, gps, captured = _exif_summary(im)
                dataset.exif = exif
                dataset.gps = dataset.gps or gps
                dataset.captured_at = dataset.captured_at or captured or iso_now()
                # 方向矫正：按 EXIF Orientation 转置后重新写入对象存储
                fixed = ImageOps.exif_transpose(im)
                if fixed.mode not in ("RGB", "L"):
                    fixed = fixed.convert("RGB")
                buf = io.BytesIO()
                fixed.save(buf, format="JPEG", quality=92)
                dataset.object_key = storage.put_bytes(dataset.object_key, buf.getvalue(), "image/jpeg")
        elif ext in VIDEO_EXTS:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                tmp.write(data)
                tmp_path = tmp.name
            try:
                cap = cv2.VideoCapture(tmp_path)
                if not cap.isOpened():
                    raise ValueError("视频无法解码，请检查编码格式")
                fps = cap.get(cv2.CAP_PROP_FPS) or 25
                frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                dataset.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                dataset.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                dataset.duration = int(frames / fps) if fps else 0
                dataset.frames = frames
                cap.release()
                if dataset.duration > config.max_video_seconds:
                    raise ValueError(f"视频时长 {dataset.duration}s 超过 {config.max_video_seconds}s 上限")
                dataset.exif = f"视频编码 {ext[1:].upper()} / {fps:.1f}fps / {frames} 帧"
            finally:
                os.unlink(tmp_path)
        else:
            raise ValueError(f"不支持的文件类型：{ext}")
    except Exception as exc:  # noqa: BLE001 - 解析失败保留原文件与错误原因
        dataset.status = "failed"
        dataset.error = f"{type(exc).__name__}: {exc}"
    dataset.updated_at = iso_now()


def _yolo_predictor(model: ModelVersion):
    """仅加载 ONNX 模型（Ultralytics + ONNX Runtime）；文件不存在时返回 None。"""
    from ultralytics import YOLO  # 延迟导入，避免无模型时拖慢启动

    filename = _safe_name(model.file)
    if not filename.lower().endswith(".onnx"):
        raise ValueError(f"仅支持 ONNX 模型推理，当前模型文件：{filename}")
    weight_path = Path(config.weights_dir) / filename
    object_key = model.object_key or f"models/{model.id}/{filename}"
    if not weight_path.exists() and storage.exists(object_key):
        Path(config.weights_dir).mkdir(parents=True, exist_ok=True)
        weight_path.write_bytes(storage.get_bytes(object_key))
    if not weight_path.exists():
        yolo_log.error("权重加载失败：model_id=%s version=%s file=%s path=%s object_key=%s 不存在",
                       model.id, model.version, filename, weight_path, object_key)
        return None
    predictor = YOLO(str(weight_path))
    yolo_log.info("权重加载成功：model_id=%s version=%s file=%s path=%s imgsz=%s batch=%s",
                  model.id, model.version, filename, weight_path, config.yolo_imgsz, config.yolo_batch_size)
    return predictor


def _category_map(db) -> dict[str, tuple[str, str]]:
    cats = list(db.scalars(select(Category).where(Category.enabled.is_(True))).all())
    mapping: dict[str, tuple[str, str]] = {}
    for c in cats:
        mapping[c.code.lower()] = (c.code, c.name)
        mapping[c.name.lower()] = (c.code, c.name)
    return mapping


def _map_class(class_name: str, mapping: dict[str, tuple[str, str]]):
    key = (class_name or "").lower()
    if key in mapping:
        return mapping[key]
    if key.startswith("defect") or key.isdigit():
        return next(iter(mapping.values()), ("crack", "裂缝"))
    return next(iter(mapping.values()), ("crack", "裂缝"))


def _severity_from_geometry(area_m2: float, length_m: float, width_m: float) -> str:
    """无 VLM 结论时的保守严重度启发式（后续可由标定/规范规则替换）。"""
    if area_m2 >= 0.35 or length_m >= 1.2 or width_m >= 0.025:
        return "critical"
    if area_m2 >= 0.12 or length_m >= 0.6:
        return "major"
    return "minor"


def _io(a: list[float], b: list[float]) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    return inter / (area_a + area_b - inter + 1e-6)


def _in_roi(bbox: list[float], roi: list, width: int, height: int) -> bool:
    if not roi or len(roi) < 2:
        return True
    x1, y1 = roi[0][0] * width, roi[0][1] * height
    x2, y2 = roi[1][0] * width, roi[1][1] * height
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    return x1 <= cx <= x2 and y1 <= cy <= y2


def _load_frame(dataset: Dataset, data: bytes, frame_idx: int, frame_time: float) -> np.ndarray | None:
    if dataset.kind == "image":
        arr = np.frombuffer(data, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return frame
    with tempfile.NamedTemporaryFile(suffix=os.path.splitext(dataset.name)[1], delete=False) as tmp:
        tmp.write(data)
        path = tmp.name
    try:
        cap = cv2.VideoCapture(path)
        ok, frame = False, None
        # 优先按帧号精确寻址，失败时回退按时间戳寻址（兼容可变帧率/不精确索引的编码）
        if frame_idx is not None and dataset.frames:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(frame_idx))
            ok, frame = cap.read()
        if not ok:
            cap.set(cv2.CAP_PROP_POS_MSEC, frame_time * 1000)
            ok, frame = cap.read()
        cap.release()
        return frame if ok else None
    finally:
        os.unlink(path)


def _frame_schedule(dataset: Dataset, task: Task) -> list[tuple[int, float]]:
    if dataset.kind != "video":
        return [(0, 0.0)]
    interval = max(1, int(task.frame_interval or 10))
    if dataset.frames:
        idxs = list(range(0, dataset.frames, interval))
    else:
        idxs = [0]
    fps = (dataset.frames / dataset.duration) if dataset.duration else 25
    return [(i, i / max(fps, 1)) for i in idxs[:600]]


def _evidence_images(frame: np.ndarray, bbox: list[float], code: str, name: str,
                     severity: str, task_id: int, defect_id: int) -> dict:
    """生成裁剪图与叠加图并上传 MinIO，返回可访问 URL。"""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = [int(max(0, min(v, w if i % 2 == 0 else h))) for i, v in enumerate(bbox)]
    if x2 <= x1 or y2 <= y1:
        x1, y1, x2, y2 = 0, 0, w, h
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb)
    crop = pil.crop((x1, y1, x2, y2))
    buf = io.BytesIO()
    crop.save(buf, format="JPEG", quality=88)
    crop_key = storage.put_bytes(f"evidence/{task_id}/{defect_id}/crop.jpg", buf.getvalue(), "image/jpeg")

    overlay = pil.copy()
    draw = ImageDraw.Draw(overlay)
    color = {"critical": (239, 68, 68), "major": (245, 158, 11), "minor": (36, 116, 245)}.get(severity, (36, 116, 245))
    draw.rectangle([x1, y1, x2, y2], outline=color, width=3)
    label = f"{name} · {SEVERITY_LABEL.get(severity, severity)}"
    font = _font(max(14, min(24, w // 60)))
    draw.rectangle([x1, max(0, y1 - 26), x1 + min(w, 260), y1], fill=color)
    draw.text((x1 + 6, max(0, y1 - 24)), label, fill=(255, 255, 255), font=font)
    buf2 = io.BytesIO()
    overlay.save(buf2, format="JPEG", quality=88)
    overlay_key = storage.put_bytes(f"evidence/{task_id}/{defect_id}/overlay.jpg", buf2.getvalue(), "image/jpeg")
    return {"crop": f"/api/media/{crop_key}", "overlay": f"/api/media/{overlay_key}"}


def _clip_video(video_bytes: bytes, ext: str, trigger_sec: float, task_id: int, defect_id: int) -> str:
    """FFmpeg 截取触发前后约 10 秒并编码为 MP4 上传 MinIO。"""
    half = max(1, config.evidence_video_seconds)
    start = max(0.0, trigger_sec - half)
    with tempfile.TemporaryDirectory() as work:
        src = os.path.join(work, f"src{ext}")
        dst = os.path.join(work, "clip.mp4")
        Path(src).write_bytes(video_bytes)
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}",
            "-i", src, "-t", f"{half * 2}", "-an", "-c:v", "libx264",
            "-preset", "ultrafast", "-crf", "28", "-movflags", "+faststart", dst,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0 or not os.path.exists(dst) or os.path.getsize(dst) == 0:
            cmd[cmd.index("libx264")] = "mpeg4"
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0 or not os.path.exists(dst) or os.path.getsize(dst) == 0:
            raise RuntimeError(f"FFmpeg 证据视频编码失败：{result.stderr.strip()[:200]}")
        key = f"evidence/{task_id}/{defect_id}/clip.mp4"
        storage.put_file(key, dst, "video/mp4")
        return f"/api/media/{key}"


DEFAULT_VLM_PROMPT = (
    "你是道路工程巡检专家。请仔细观察道路巡检画面，仅对确实存在的路面缺陷给出判定；"
    "若画面中没有可认定的道路缺陷，输出 defect_type 为 none、confidence 为 0。"
)


def _vlm_judge(frame: np.ndarray, bbox: list[float], task: Task,
               rules: list[Rule], categories: list[Category], prompt: str = "",
               call_site: str = "candidate_crop") -> dict | None:
    """调用 OpenAI 兼容 VLM 端点，输出结构化 JSON；任何异常均返回 None 触发降级。"""
    if not config.vlm_configured or not task.vlm_enabled or task.mode == "yolo_only":
        vlm_log.info("跳过 VLM：task=%s site=%s configured=%s enabled=%s mode=%s",
                     task.id, call_site, config.vlm_configured, task.vlm_enabled, task.mode)
        return None
    if cache.queue_length() > config.vlm_queue_delay_threshold:
        vlm_log.warning("VLM 队列积压跳过：task=%s site=%s queue=%s threshold=%s",
                        task.id, call_site, cache.queue_length(), config.vlm_queue_delay_threshold)
        return None
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = [int(max(0, min(v, w if i % 2 == 0 else h))) for i, v in enumerate(bbox)]
    if task.mode == "yolo_full_vlm" or task.mode == "temporal_vlm":
        roi_frame = frame
    else:
        roi_frame = frame[y1:y2, x1:x2]
    if roi_frame.size == 0:
        roi_frame = frame
    ok, buf = cv2.imencode(".jpg", roi_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        return None
    image_b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    prompt = (prompt or getattr(task, "prompt_template", "") or DEFAULT_VLM_PROMPT).strip()
    rule_text = "\n".join(f"[{r.code}] {r.title}：{r.content}" for r in rules[:12])
    cat_text = "、".join(f"{c.code}({c.name})" for c in categories)
    system = (
        f"{prompt}\n可选缺陷类别：{cat_text}（无缺陷填 none）\n"
        f"严重度枚举：critical(严重)/major(较重)/minor(轻微)\n"
        f"输出严格 JSON：{{\"defect_type\": \"类别编码或none\", \"severity\": \"严重度\", "
        f"\"bbox\": [x1,y1,x2,y2], \"basis\": \"判定依据\", \"confidence\": 0.0~1.0}}\n"
        f"bbox 为缺陷在提交图像中的归一化坐标（0~1，左/上/右/下），必须紧贴缺陷可见边界，"
        f"严禁框选整张图片；仅依据画面可见证据判断，不要臆测。\n"
        f"相关评定规范：\n{rule_text or '（无）'}"
    )
    payload = {
        "model": config.vlm_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": [
                {"type": "text", "text": "请判断该道路巡检画面/候选区域的缺陷类别、严重度与判定依据。"},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ]},
        ],
        "temperature": 0.1,
        "max_tokens": 512,
    }
    started = time.time()
    vlm_log.info("请求开始：task=%s site=%s model=%s mode=%s endpoint=%s image=%sx%s bbox=%s prompt_len=%s rules=%s",
                 task.id, call_site, config.vlm_model, task.mode, config.vlm_api_base_url,
                 roi_frame.shape[1], roi_frame.shape[0], [round(v, 1) for v in bbox], len(system), len(rules))
    try:
        resp = requests.post(
            f"{config.vlm_api_base_url}/chat/completions", json=payload,
            headers={"Authorization": f"Bearer {config.vlm_api_key}", "Content-Type": "application/json"},
            timeout=config.vlm_timeout,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        match = re.search(r"\{[\s\S]*\}", content)
        if not match:
            vlm_log.warning("响应无 JSON：task=%s site=%s elapsed=%sms content=%s",
                            task.id, call_site, int((time.time() - started) * 1000), content[:200])
            return None
        parsed = json.loads(match.group(0))
        sev = str(parsed.get("severity", "")).lower()
        if sev not in SEVERITY_ORDER:
            alias = {"严重": "critical", "较重": "major", "轻微": "minor"}
            sev = alias.get(str(parsed.get("severity", "")), "minor")
        conf = float(parsed.get("confidence", 0))
        bbox_norm = None
        raw_bbox = parsed.get("bbox")
        if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4:
            try:
                vals = [max(0.0, min(1.0, float(v))) for v in raw_bbox]
                if vals[2] > vals[0] and vals[3] > vals[1] and (vals[2] - vals[0]) < 0.95 and (vals[3] - vals[1]) < 0.95:
                    bbox_norm = vals
            except (TypeError, ValueError):
                bbox_norm = None
        result = {
            "defect_type": str(parsed.get("defect_type", "")).lower(),
            "severity": sev,
            "bbox": bbox_norm,
            "basis": str(parsed.get("basis", "")),
            "confidence": max(0.0, min(1.0, conf)),
        }
        vlm_log.info("响应成功：task=%s site=%s status=200 elapsed=%sms defect_type=%s severity=%s confidence=%.3f bbox=%s basis=%s",
                     task.id, call_site, int((time.time() - started) * 1000), result["defect_type"],
                     result["severity"], result["confidence"], result["bbox"], result["basis"][:160])
        return result
    except Exception as exc:  # noqa: BLE001 - VLM 异常一律降级，保留 YOLO 结果并记录原因
        vlm_log.error("调用失败（降级为 YOLO 粗筛）：task=%s site=%s elapsed=%sms %s: %s",
                      task.id, call_site, int((time.time() - started) * 1000), type(exc).__name__, exc)
        log.warning("VLM 精细判断失败（降级为 YOLO 粗筛）：%s: %s", type(exc).__name__, exc)
        return None


def _format_defect(c: Candidate, yolo_result, vlm_result: dict | None,
                   categories: list[Category], task: Task,
                   rules: list[Rule]) -> Defect:
    x1, y1, x2, y2 = c.bbox
    w, h = c.frame.shape[1], c.frame.shape[0]
    # 启发式几何量化：按 1920px 对应约 9.6m 路面宽度估算，接入标定后替换
    scale = 9.6 / max(1920, w)
    length_m = round(max(0.01, (x2 - x1) * scale), 2)
    width_m = round(max(0.005, (y2 - y1) * scale * 0.35), 3)
    area_m2 = round(length_m * width_m, 3)
    roi_area = max(1, (x2 - x1) * (y2 - y1))
    roi_ratio = round(min(1.0, roi_area / max(1, w * h)), 3)

    cat_by_code = {x.code: x for x in categories}
    category_code = c.category_code
    category_name = c.category_name
    if vlm_result and vlm_result["defect_type"] in cat_by_code:
        category_code = vlm_result["defect_type"]
        category_name = cat_by_code[category_code].name
        severity = vlm_result["severity"]
        vlm_conf = vlm_result["confidence"]
        reasoning = vlm_result["basis"] or "VLM 依据规范完成精细判断"
        vlm_judged = True
        degraded = False
    else:
        severity = _severity_from_geometry(area_m2, length_m, width_m)
        vlm_conf = 0
        reasoning = "VLM 服务不可用或队列积压，保留 YOLO 粗筛结果（未精细判断）" if task.vlm_enabled else "任务配置为仅 YOLO 粗筛"
        vlm_judged = False
        degraded = bool(task.vlm_enabled and task.mode != "yolo_only")

    need_review = task.low_conf_review or degraded or vlm_conf < task.vlm_threshold or c.yolo_conf < 0.5
    dataset = c.dataset
    return Defect(
        task_id=task.id, task_name=task.name, data_id=dataset.id, data_name=dataset.name,
        category_code=category_code, category_name=category_name, severity=severity,
        yolo_conf=round(float(c.yolo_conf), 3), vlm_conf=round(float(vlm_conf), 3),
        vlm_judged=vlm_judged, degraded=degraded,
        review_status="pending" if need_review else "confirmed",
        reviewed_by="" if need_review else "系统自动高置信确认",
        reviewed_at="" if need_review else iso_now(),
        remark="", bbox=[round(v, 1) for v in c.bbox],
        length_m=length_m, width_m=width_m, area_m2=area_m2, roi_ratio=roi_ratio,
        road_name=dataset.road_name, route_code=dataset.route_code, stake=dataset.stake,
        lane=dataset.lane, direction=dataset.direction, gps=dataset.gps,
        captured_at=dataset.captured_at, evidence={},
        model_version=task.model_version,
        params_snapshot=(
            f"yolo_threshold={task.yolo_threshold}; vlm_threshold={task.vlm_threshold}; "
            f"mode={task.mode}; rag={str(task.rag_enabled).lower()}; imgsz={config.yolo_imgsz}"
        ),
        reasoning=(
            f"{reasoning}；规则注入 {len(rules)} 条。"
            if rules else reasoning
        ),
        frame_time=c.frame_time, track_id=c.track_id,
        is_false_positive=False, dedup_key=c.dedup_key, created_at=iso_now(),
    )


def run_task(task_id: int, on_stage=None) -> dict:
    """Worker 主入口：执行一个检测任务并持久化缺陷结果。"""
    def emit(stage_idx: int, progress: int, extra: dict | None = None):
        key, label = STAGES[min(stage_idx, len(STAGES) - 1)]
        payload = {"type": "stage", "index": stage_idx, "total": len(STAGES),
                   "key": key, "label": label, "done": True, "progress": progress}
        if extra:
            payload.update(extra)
        cache.publish(cache.task_channel(task_id), payload)
        task_log.info("阶段进度：task=%s stage=%s/%s key=%s label=%s progress=%s%%",
                      task_id, stage_idx, len(STAGES) - 1, key, label, progress)
        if on_stage:
            on_stage(stage_idx, progress)

    started = time.time()
    with session_scope() as db:
        task = db.get(Task, task_id)
        if not task:
            task_log.error("任务不存在：task=%s", task_id)
            return {"ok": False, "message": "任务不存在"}
        task_log.info("任务开始：task=%s name=%s mode=%s vlm_enabled=%s vlm_configured=%s yolo_threshold=%s vlm_threshold=%s "
                      "data_ids=%s model_version=%s roi=%s frame_interval=%s rag=%s",
                      task.id, task.name, task.mode, task.vlm_enabled, config.vlm_configured,
                      task.yolo_threshold, task.vlm_threshold, task.data_ids, task.model_version,
                      task.roi, task.frame_interval, task.rag_enabled)
        task.status = "parsing"
        task.stage_index = 1
        task.progress = 5
        task.error = ""
        task.updated_at = iso_now()
        emit(1, 5)

        datasets = [db.get(Dataset, did) for did in (task.data_ids or [])]
        datasets = [d for d in datasets if d]
        model = db.get(ModelVersion, task.model_id)
        if not datasets:
            task.status, task.error = "failed", "任务无有效检测数据"
            emit(1, 5, {"type": "error", "message": task.error})
            return {"ok": False, "message": task.error}
        if not model or not model.enabled:
            task.status, task.error = "failed", "YOLO 模型不可用或未启用"
            emit(1, 5, {"type": "error", "message": task.error})
            return {"ok": False, "message": task.error}
        try:
            predictor = _yolo_predictor(model)
        except Exception as exc:  # noqa: BLE001
            predictor = None
            yolo_log.error("推理器初始化异常：task=%s model=%s %s: %s", task.id, model.version, type(exc).__name__, exc)
            if config.yolo_unavailable_fail:
                task.status, task.error = "failed", f"YOLO 权重加载失败：{exc}"
                emit(1, 5, {"type": "error", "message": task.error})
                return {"ok": False, "message": task.error}
        if predictor is None:
            yolo_log.warning("YOLO 推理器不可用：task=%s model=%s（粗筛跳过）", task.id, model.version)
        categories = list(db.scalars(select(Category).where(Category.enabled.is_(True))).all())
        cat_map = _category_map(db)
        rules = list(db.scalars(select(Rule).where(Rule.status == "enabled")).all()) if task.rag_enabled else []
        prompt_row = db.get(SystemSetting, "vlm_prompt")
        vlm_prompt = prompt_row.value if prompt_row else ""

        created = 0
        degraded_any = False
        try:
            for d_idx, dataset in enumerate(datasets):
                emit(1, 5 + int(10 * d_idx / max(1, len(datasets))))
                if not dataset.object_key or not storage.exists(dataset.object_key):
                    continue
                raw = storage.get_bytes(dataset.object_key)
                schedule = _frame_schedule(dataset, task)
                task_log.info("开始处理数据：task=%s dataset=%s name=%s kind=%s frames=%s roi=%s",
                              task.id, dataset.id, dataset.name, dataset.kind, len(schedule), task.roi)
                emit(2, 20 + int(10 * d_idx / max(1, len(datasets))))
                tracks: list[dict] = []
                for s_idx, (frame_idx, frame_sec) in enumerate(schedule):
                    frame = _load_frame(dataset, raw, frame_idx, frame_sec)
                    if frame is None:
                        yolo_log.warning("帧加载失败：task=%s dataset=%s frame=%s", task.id, dataset.id, frame_idx)
                        continue
                    if predictor is not None:
                        y_started = time.time()
                        pred = predictor.predict(
                            frame, conf=task.yolo_threshold, imgsz=config.yolo_imgsz,
                            batch=config.yolo_batch_size, verbose=False,
                        )[0]
                        boxes = pred.boxes
                        names = pred.names
                        detected = []
                        for box in boxes:
                            xyxy = [float(v) for v in box.xyxy[0].tolist()]
                            conf = float(box.conf[0])
                            cls = int(box.cls[0])
                            code, name = _map_class(names.get(cls, str(cls)), cat_map)
                            if _in_roi(xyxy, task.roi, frame.shape[1], frame.shape[0]):
                                detected.append((xyxy, conf, code, name))
                        confs = [round(x[1], 3) for x in detected]
                        yolo_log.info("帧推理完成：task=%s dataset=%s frame=%s time=%s threshold=%s "
                                      "raw_boxes=%s roi_boxes=%s confs=%s elapsed=%sms",
                                      task.id, dataset.id, frame_idx, _fmt_time(frame_sec), task.yolo_threshold,
                                      len(boxes), len(detected), confs[:8], int((time.time() - y_started) * 1000))
                    else:
                        detected = []
                        yolo_log.info("跳过帧推理（推理器未就绪）：task=%s dataset=%s frame=%s", task.id, dataset.id, frame_idx)
                    emit(3, 40 + int(30 * (s_idx + 1) / max(1, len(schedule))))
                    # 跨帧轨迹聚合：同类别且 IoU > 0.35 视为同一缺陷轨迹；记录逐帧 bbox 供预览随帧移动
                    for bbox, conf, code, name in detected:
                        point = {"frame_idx": frame_idx, "frame_sec": round(frame_sec, 3),
                                 "frame_time": _fmt_time(frame_sec),
                                 "bbox": [round(v, 1) for v in bbox], "conf": round(conf, 3)}
                        matched = None
                        for track in tracks:
                            if track["code"] == code and _io(bbox, track["bbox"]) > 0.35:
                                matched = track
                                break
                        if matched:
                            matched["bbox"] = bbox
                            matched["conf"] = max(matched["conf"], conf)
                            matched["frames"] += 1
                            matched["trajectory"].append(point)
                            continue
                        track_id = f"T-{dataset.id}-{len(tracks) + 1:03d}"
                        tracks.append({"bbox": bbox, "conf": conf, "code": code,
                                       "name": name, "frames": 1, "track_id": track_id,
                                       "frame": frame, "frame_sec": frame_sec,
                                       "frame_time": _fmt_time(frame_sec),
                                       "frame_idx": frame_idx, "trajectory": [point]})
                task_log.info("轨迹聚合完成：task=%s dataset=%s tracks=%s", task.id, dataset.id, len(tracks))
                if not tracks:
                    task_log.info("YOLO 无候选框：task=%s dataset=%s，等待 VLM 兜底审查（如启用）", task.id, dataset.id)

                emit(4, 75)
                for idx, track in enumerate(tracks):
                    dedup_key = f"d{dataset.id}:{track['track_id']}:{track['code']}"
                    if not cache.claim_persist_lock(task_id, dedup_key):
                        continue
                    candidate = Candidate(
                        dataset=dataset, frame=track["frame"], frame_idx=track["frame_idx"],
                        frame_time=track["frame_time"], bbox=track["bbox"],
                        yolo_conf=track["conf"], category_code=track["code"],
                        category_name=track["name"], track_id=track["track_id"],
                        dedup_key=dedup_key,
                    )
                    vlm_result = _vlm_judge(track["frame"], track["bbox"], task, rules, categories, vlm_prompt,
                                            call_site="candidate_crop")
                    if vlm_result is None:
                        degraded_any = True
                    # 重试/重复消费时跳过已持久化缺陷，避免唯一索引冲突导致整个任务失败
                    if db.scalars(select(Defect.id).where(
                        Defect.task_id == task.id, Defect.dedup_key == dedup_key
                    ).limit(1)).first():
                        continue
                    defect = _format_defect(candidate, predictor, vlm_result, categories, task, rules)
                    db.add(defect)
                    db.flush()  # 获取自增 ID 以生成证据文件对象键
                    evidence = _evidence_images(track["frame"], track["bbox"], defect.category_code,
                                                defect.category_name, defect.severity, task.id, defect.id)
                    defect.evidence = {**(defect.evidence or {}), **evidence, "original": f"/api/media/{dataset.object_key}"}
                    if dataset.kind == "video" and track.get("trajectory"):
                        defect.evidence["trajectory"] = track["trajectory"]
                    if dataset.object_key:
                        defect.evidence["frame"] = f"/api/media/{dataset.object_key}"
                    if task.evidence_video and dataset.kind == "video":
                        try:
                            defect.evidence["video_clip"] = _clip_video(
                                raw, os.path.splitext(dataset.name)[1], track["frame_sec"], task.id, defect.id
                            )
                        except Exception as exc:  # noqa: BLE001 - 证据视频失败保留可追溯日志，不阻断缺陷落库
                            defect.evidence["video_clip_error"] = str(exc)[:300]
                    task_log.info("缺陷落库：task=%s defect=%s dataset=%s category=%s severity=%s "
                                  "yolo_conf=%.3f vlm_conf=%.3f vlm_judged=%s degraded=%s bbox=%s track=%s",
                                  task.id, defect.id, dataset.id, defect.category_code, defect.severity,
                                  defect.yolo_conf, defect.vlm_conf, defect.vlm_judged, defect.degraded,
                                  defect.bbox, defect.track_id)
                    created += 1
                    if created % 5 == 0:
                        db.commit()
                # YOLO 未产生候选框时，启用 VLM 的任务在 ROI 内执行兜底审查，弥补小模型漏检
                if not tracks and task.vlm_enabled and task.mode != "yolo_only" and config.vlm_configured and schedule:
                    f_idx, f_sec = schedule[0]
                    fb_frame = _load_frame(dataset, raw, f_idx, f_sec)
                    if fb_frame is not None:
                        fh, fw = fb_frame.shape[:2]
                        roi = task.roi if task.roi and len(task.roi) == 2 else [[0, 0], [1, 1]]
                        rx1, ry1 = int(max(0, min(1, roi[0][0])) * fw), int(max(0, min(1, roi[0][1])) * fh)
                        rx2, ry2 = int(max(0, min(1, roi[1][0])) * fw), int(max(0, min(1, roi[1][1])) * fh)
                        roi_frame = fb_frame[ry1:ry2, rx1:rx2]
                        if roi_frame.size == 0:
                            roi_frame, rx1, ry1, rx2, ry2 = fb_frame, 0, 0, fw, fh
                        dedup_key = f"d{dataset.id}:vlm_full:{f_idx}"
                        if not cache.claim_persist_lock(task_id, dedup_key):
                            vlm_log.info("跳过 VLM 兜底（去重锁已存在）：task=%s dataset=%s key=%s",
                                         task_id, dataset.id, dedup_key)
                        else:
                            vlm_result = _vlm_judge(roi_frame, [0, 0, roi_frame.shape[1], roi_frame.shape[0]],
                                                    task, rules, categories, vlm_prompt, call_site="fallback_roi")
                            if vlm_result is None:
                                degraded_any = True
                            elif (vlm_result["confidence"] >= task.vlm_threshold
                                  and vlm_result["defect_type"] in {c.code for c in categories}
                                  and vlm_result.get("bbox")):
                                bx1, by1, bx2, by2 = vlm_result["bbox"]
                                bbox = [
                                    round(rx1 + bx1 * (rx2 - rx1), 1),
                                    round(ry1 + by1 * (ry2 - ry1), 1),
                                    round(rx1 + bx2 * (rx2 - rx1), 1),
                                    round(ry1 + by2 * (ry2 - ry1), 1),
                                ]
                                candidate = Candidate(
                                    dataset=dataset, frame=fb_frame, frame_idx=f_idx,
                                    frame_time=_fmt_time(f_sec), bbox=bbox,
                                    yolo_conf=0.0, category_code=vlm_result["defect_type"],
                                    category_name=vlm_result["defect_type"],
                                    track_id=f"V-{dataset.id}-001", dedup_key=dedup_key,
                                )
                                defect = _format_defect(candidate, predictor, vlm_result, categories, task, rules)
                                defect.bbox = [round(v, 1) for v in bbox]
                                defect.reasoning = f"YOLO 粗筛未命中候选框；VLM 在 ROI 内精细判断命中：{defect.reasoning}"
                                db.add(defect)
                                db.flush()
                                evidence = _evidence_images(fb_frame, bbox, defect.category_code,
                                                            defect.category_name, defect.severity, task.id, defect.id)
                                defect.evidence = {**(defect.evidence or {}), **evidence,
                                                   "original": f"/api/media/{dataset.object_key}"}
                                if dataset.object_key:
                                    defect.evidence["frame"] = f"/api/media/{dataset.object_key}"
                                task_log.info("缺陷落库（VLM 兜底）：task=%s defect=%s dataset=%s category=%s severity=%s "
                                              "yolo_conf=%.3f vlm_conf=%.3f vlm_judged=%s degraded=%s bbox=%s track=%s",
                                              task.id, defect.id, dataset.id, defect.category_code, defect.severity,
                                              defect.yolo_conf, defect.vlm_conf, defect.vlm_judged, defect.degraded,
                                              defect.bbox, defect.track_id)
                                created += 1
                                db.commit()
                                log.info("VLM 兜底命中：任务 #%s 数据 #%s 类别 %s 置信度 %.2f bbox=%s",
                                         task_id, dataset.id, defect.category_code, vlm_result["confidence"], bbox)
                            elif vlm_result is not None and vlm_result.get("defect_type") == "none":
                                vlm_log.info("兜底判定无缺陷：task=%s dataset=%s", task_id, dataset.id)
                emit(5, 88)
        except Exception as exc:  # noqa: BLE001 - 单任务异常明确记录并保留已落库缺陷
            task.status = "failed"
            task.error = f"{type(exc).__name__}: {exc}"
            task.defect_count = created
            task.updated_at = iso_now()
            db.commit()
            task_log.error("任务异常结束：task=%s elapsed=%sms defect_count=%s error=%s",
                           task_id, int((time.time() - started) * 1000), created, task.error)
            emit(6, 100, {"type": "error", "message": task.error})
            return {"ok": False, "message": task.error}

        task.status = "done"
        task.stage_index = 6
        task.progress = 100
        task.defect_count = created
        task.degraded = degraded_any
        task.updated_at = iso_now()
        task_log.info("任务完成：task=%s status=done elapsed=%sms defect_count=%s degraded=%s",
                      task_id, int((time.time() - started) * 1000), created, degraded_any)
        emit(6, 100, {"type": "done", "defect_count": created, "degraded": degraded_any})
        return {"ok": True, "task_id": task_id, "defect_count": created, "degraded": degraded_any}
