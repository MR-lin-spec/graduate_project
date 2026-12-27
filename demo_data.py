"""道路缺陷巡检智能分析系统 — 前端演示数据。

仅用于无后端/无中间件时的独立预览与联调；全部为虚构示例，不包含真实道路、真实文件或凭据。
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta

NAV_GROUPS = [
    {"title": "巡检概览", "items": [
        {"endpoint": "dashboard", "label": "仪表板", "icon": "bi-grid-1x2"},
        {"endpoint": "operations", "label": "运行监控", "icon": "bi-heart-pulse"},
    ]},
    {"title": "数据与检测", "items": [
        {"endpoint": "data", "label": "检测数据管理", "icon": "bi-images"},
        {"endpoint": "tasks", "label": "巡检检测任务", "icon": "bi-list-check"},
        {"endpoint": "preview", "label": "结果预览与叠加", "icon": "bi-easel2"},
    ]},
    {"title": "缺陷与复核", "items": [
        {"endpoint": "defects", "label": "缺陷记录与复核", "icon": "bi-exclamation-octagon"},
        {"endpoint": "reports", "label": "巡检报告与导出", "icon": "bi-file-earmark-bar-graph"},
    ]},
    {"title": "模型与规范", "items": [
        {"endpoint": "models", "label": "缺陷类别与模型", "icon": "bi-cpu"},
        {"endpoint": "standards", "label": "规范与 RAG", "icon": "bi-journal-text"},
        {"endpoint": "evaluation", "label": "数据集与模型评估", "icon": "bi-graph-up-arrow"},
    ]},
    {"title": "智能与系统", "items": [
        {"endpoint": "assistant", "label": "巡检助手", "icon": "bi-robot"},
        {"endpoint": "users", "label": "用户与权限", "icon": "bi-people", "admin_only": True},
        {"endpoint": "audit", "label": "审计日志", "icon": "bi-shield-check", "admin_only": True},
        {"endpoint": "settings", "label": "系统配置", "icon": "bi-gear", "admin_only": True},
    ]},
]

PAGE_META = {
    "dashboard": ("仪表板", "道路巡检上传、任务、缺陷与复核全局概览"),
    "operations": ("运行监控", "YOLO / VLM 服务、任务队列、资源占用与降级状态"),
    "data": ("检测数据管理", "道路巡检图片与视频上传、元数据与解析状态"),
    "tasks": ("巡检检测任务", "YOLO 粗筛与 VLM 精细判断流程配置与阶段进度"),
    "preview": ("结果预览与叠加", "缺陷框、ROI、严重度标签与视频时间轴回放"),
    "defects": ("缺陷记录与复核", "缺陷证据、几何/位置信息、人工复核与误报回流"),
    "reports": ("巡检报告与导出", "按任务、路段、时间导出 PDF / Excel / JSON 报告"),
    "models": ("缺陷类别与模型", "缺陷字典、YOLO 权重版本、VLM 提示词与分析参数"),
    "standards": ("规范与 RAG", "评定标准 PDF 解析、规则库与任务绑定"),
    "evaluation": ("数据集与模型评估", "样本回流、版本指标对比与灰度切换"),
    "assistant": ("巡检助手", "面向巡检业务的自然语言查询与任务草稿创建"),
    "users": ("用户与权限", "账号、角色与项目/路段/任务数据权限"),
    "audit": ("审计日志", "复核、修改、导出与删除操作留痕"),
    "settings": ("系统配置", "运行参数在线编辑、校验与热重载"),
}

MODES = ["yolo_only", "yolo_crop_vlm", "yolo_full_vlm", "temporal_vlm"]
STAGES = [
    ("waiting", "等待调度"), ("parsing", "文件解析"), ("extracting", "视频抽帧"),
    ("yolo", "YOLO 粗筛"), ("vlm", "VLM 精细判断"), ("review_pending", "待复核"), ("done", "完成"),
]


def _iso(minutes_ago: int) -> str:
    return (datetime.now() - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _day_labels(days: int = 7):
    return [(datetime.now() - timedelta(days=days - 1 - i)).strftime("%m-%d") for i in range(days)]


def _gps(idx: int) -> str:
    return f"{31.23 + idx * 0.0017:.5f}, {121.47 + idx * 0.0021:.5f}"


def build_demo_store() -> dict:
    datasets = [
        {"id": 1, "name": "G320_沪闵路_K12+350_01.jpg", "kind": "image", "road_name": "G320 沪闵路",
         "route_code": "G320", "stake": "K12+350", "lane": "上行第 2 车道", "direction": "东向",
         "gps": _gps(1), "captured_at": _iso(18), "file_size": "3.2 MB", "duration": 0,
         "width": 1920, "height": 1080, "exif": "GPS / 采集时间已读取", "frames": 0,
         "status": "parsed", "error": "", "linked_tasks": "G320 主干路裂缝巡检", "created_at": _iso(20)},
        {"id": 2, "name": "G320_沪闵路_K12+800_02.jpg", "kind": "image", "road_name": "G320 沪闵路",
         "route_code": "G320", "stake": "K12+800", "lane": "上行第 1 车道", "direction": "东向",
         "gps": _gps(2), "captured_at": _iso(24), "file_size": "2.8 MB", "duration": 0,
         "width": 1920, "height": 1080, "exif": "GPS / 采集时间已读取", "frames": 0,
         "status": "parsed", "error": "", "linked_tasks": "G320 主干路裂缝巡检", "created_at": _iso(25)},
        {"id": 3, "name": "S103_嘉松南路_K03+120_路面.mp4", "kind": "video", "road_name": "S103 嘉松南路",
         "route_code": "S103", "stake": "K03+120", "lane": "下行第 3 车道", "direction": "南向",
         "gps": _gps(3), "captured_at": _iso(42), "file_size": "86.4 MB", "duration": 96,
         "width": 1920, "height": 1080, "exif": "视频编码 H.264 / 25fps", "frames": 2400,
         "status": "parsed", "error": "", "linked_tasks": "S103 视频时序巡检", "created_at": _iso(45)},
        {"id": 4, "name": "X021_亭枫公路_K08+500_夜间.mp4", "kind": "video", "road_name": "X021 亭枫公路",
         "route_code": "X021", "stake": "K08+500", "lane": "双向混合", "direction": "北向",
         "gps": _gps(4), "captured_at": _iso(130), "file_size": "142.1 MB", "duration": 180,
         "width": 1280, "height": 720, "exif": "视频编码 H.264 / 25fps", "frames": 4500,
         "status": "parsed", "error": "", "linked_tasks": "", "created_at": _iso(135)},
        {"id": 5, "name": "G320_沪闵路_K13+010_俯拍.zip", "kind": "image", "road_name": "G320 沪闵路",
         "route_code": "G320", "stake": "K13+010", "lane": "上行第 2 车道", "direction": "东向",
         "gps": _gps(5), "captured_at": _iso(210), "file_size": "24.6 MB", "duration": 0,
         "width": 1920, "height": 1080, "exif": "压缩包内含 12 张图片", "frames": 0,
         "status": "failed", "error": "第 7 张图片 EXIF 方向标记损坏，已保留原文件", "linked_tasks": "",
         "created_at": _iso(215)},
        {"id": 6, "name": "rtsp://road-cam.local/g320/k13", "kind": "rtsp", "road_name": "G320 沪闵路",
         "route_code": "G320", "stake": "K13+400", "lane": "上行第 1 车道", "direction": "东向",
         "gps": _gps(6), "captured_at": _iso(3), "file_size": "-", "duration": 0,
         "width": 1920, "height": 1080, "exif": "扩展数据源（可选）", "frames": 0,
         "status": "offline", "error": "摄像头离线，未启用", "linked_tasks": "", "created_at": _iso(300)},
    ]

    categories = [
        {"id": 1, "code": "crack", "name": "裂缝", "definition": "路面纵向、横向或网状开裂，含轻度发丝裂缝与结构性裂缝",
         "severity_rules": "宽度 <3mm 轻微；3–10mm 较重；>10mm 或伴随破碎为严重", "color": "#EF4444", "enabled": True},
        {"id": 2, "code": "pothole", "name": "坑槽", "definition": "路面局部破损形成坑洞，深度与面积超过规定阈值",
         "severity_rules": "直径 <0.3m 轻微；0.3–0.8m 较重；>0.8m 或深度 >5cm 严重", "color": "#F59E0B", "enabled": True},
        {"id": 3, "code": "rutting", "name": "车辙", "definition": "轮迹带沿行车方向产生的永久性凹陷",
         "severity_rules": "深度 <10mm 轻微；10–25mm 较重；>25mm 严重", "color": "#8B5CF6", "enabled": True},
        {"id": 4, "code": "subsidence", "name": "沉陷", "definition": "路基或路面局部不均匀下沉",
         "severity_rules": "深度 <20mm 轻微；20–50mm 较重；>50mm 严重", "color": "#2474F5", "enabled": True},
        {"id": 5, "code": "manhole", "name": "井盖破损", "definition": "检查井盖缺失、破损、翘曲或与路面高差超标",
         "severity_rules": "轻微破损较重；缺失或高差 >30mm 严重", "color": "#20B8A8", "enabled": True},
        {"id": 6, "code": "marking", "name": "标线缺失", "definition": "车道标线、导向箭头磨损或缺失",
         "severity_rules": "局部磨损轻微；影响辨识较重；关键路口缺失严重", "color": "#10B981", "enabled": False},
    ]

    models = [
        {"id": 1, "name": "RoadDefect-YOLO", "version": "v2.3.1", "file": "road_defect_v231.onnx",
         "params": "3.01M", "size_mb": 11.8, "map50": 0.872, "precision": 0.891, "recall": 0.836,
         "fps": 42.5, "latency_ms": 23.5, "vlm_agreement": 0.914, "gpu_mem_mb": 860,
         "enabled": True, "is_gray": False, "created_at": _iso(60 * 24 * 20),
         "prompt_template": "你是道路工程巡检专家，请依据《公路技术状况评定标准》判断候选缺陷类别、严重度并给出判定依据。",
         "note": "生产主版本，轻量化 n 结构，适配低显存设备"},
        {"id": 2, "name": "RoadDefect-YOLO", "version": "v2.4.0-rc1", "file": "road_defect_v240rc1.onnx",
         "params": "4.12M", "size_mb": 16.2, "map50": 0.901, "precision": 0.905, "recall": 0.874,
         "fps": 33.8, "latency_ms": 29.6, "vlm_agreement": 0.928, "gpu_mem_mb": 1120,
         "enabled": False, "is_gray": True, "created_at": _iso(60 * 24 * 3),
         "prompt_template": "依据评定规范输出结构化 JSON：defect_type、severity、basis、confidence。",
         "note": "灰度候选版本，待与 v2.3.1 对比后切换"},
        {"id": 3, "name": "RoadDefect-YOLO", "version": "v2.1.0", "file": "road_defect_v210.onnx",
         "params": "3.01M", "size_mb": 11.5, "map50": 0.824, "precision": 0.852, "recall": 0.781,
         "fps": 45.1, "latency_ms": 22.2, "vlm_agreement": 0.873, "gpu_mem_mb": 820,
         "enabled": False, "is_gray": False, "created_at": _iso(60 * 24 * 60),
         "prompt_template": "判断路面缺陷类别与严重度。",
         "note": "历史基线版本，保留用于评估对比"},
    ]

    tasks = [
        {"id": 1, "name": "G320 主干路裂缝巡检", "data_ids": [1, 2], "data_names": "G320_沪闵路_K12+350_01.jpg 等 2 项",
         "category_ids": [1, 2, 4], "model_id": 1, "model_version": "v2.3.1",
         "mode": "yolo_crop_vlm", "vlm_enabled": True, "yolo_threshold": 0.35, "vlm_threshold": 0.65,
         "low_conf_review": True, "roi": [[0.05, 0.12], [0.95, 0.92]], "frame_interval": 1,
         "temporal_window": 5, "rag_enabled": True, "evidence_video": True,
         "status": "done", "stage_index": 6, "progress": 100, "degraded": False,
         "data_count": 2, "defect_count": 12, "created_at": _iso(120), "updated_at": _iso(15)},
        {"id": 2, "name": "S103 视频时序巡检", "data_ids": [3], "data_names": "S103_嘉松南路_K03+120_路面.mp4",
         "category_ids": [1, 2, 3], "model_id": 1, "model_version": "v2.3.1",
         "mode": "temporal_vlm", "vlm_enabled": True, "yolo_threshold": 0.4, "vlm_threshold": 0.7,
         "low_conf_review": True, "roi": [[0.08, 0.1], [0.92, 0.95]], "frame_interval": 10,
         "temporal_window": 5, "rag_enabled": True, "evidence_video": True,
         "status": "vlm", "stage_index": 4, "progress": 68, "degraded": True,
         "data_count": 1, "defect_count": 7, "created_at": _iso(60), "updated_at": _iso(2)},
        {"id": 3, "name": "X021 夜间快速粗筛", "data_ids": [4], "data_names": "X021_亭枫公路_K08+500_夜间.mp4",
         "category_ids": [1, 2, 5], "model_id": 2, "model_version": "v2.4.0-rc1",
         "mode": "yolo_only", "vlm_enabled": False, "yolo_threshold": 0.3, "vlm_threshold": 0.65,
         "low_conf_review": False, "roi": [], "frame_interval": 15,
         "temporal_window": 5, "rag_enabled": False, "evidence_video": False,
         "status": "review_pending", "stage_index": 5, "progress": 92, "degraded": True,
         "data_count": 1, "defect_count": 5, "created_at": _iso(200), "updated_at": _iso(35)},
        {"id": 4, "name": "G320 批量补充巡检", "data_ids": [1, 2, 5], "data_names": "G320 批量图片 3 项",
         "category_ids": [1, 2], "model_id": 1, "model_version": "v2.3.1",
         "mode": "yolo_full_vlm", "vlm_enabled": True, "yolo_threshold": 0.35, "vlm_threshold": 0.65,
         "low_conf_review": True, "roi": [], "frame_interval": 1,
         "temporal_window": 5, "rag_enabled": False, "evidence_video": False,
         "status": "failed", "stage_index": 1, "progress": 18, "degraded": False,
         "data_count": 3, "defect_count": 0, "created_at": _iso(260), "updated_at": _iso(255)},
    ]

    category_names = {1: "裂缝", 2: "坑槽", 3: "车辙", 4: "沉陷", 5: "井盖破损"}
    severities = ["critical", "major", "minor"]
    review_statuses = ["pending", "confirmed", "corrected", "false_positive"]
    defects = []
    for i in range(1, 29):
        cat_id = i % 5 + 1
        sev = severities[i % 3]
        vlm_judged = not (i % 7 == 0)
        review = review_statuses[i % 4]
        data = datasets[(i - 1) % 4]
        task = tasks[0] if i % 3 else tasks[1]
        defects.append({
            "id": 5000 + i,
            "task_id": task["id"], "task_name": task["name"],
            "data_id": data["id"], "data_name": data["name"],
            "category_code": {1: "crack", 2: "pothole", 3: "rutting", 4: "subsidence", 5: "manhole"}[cat_id],
            "category_name": category_names[cat_id],
            "severity": sev,
            "yolo_conf": round(0.62 + (i % 10) * 0.031, 2),
            "vlm_conf": round(0.71 + (i % 9) * 0.029, 2) if vlm_judged else 0,
            "vlm_judged": vlm_judged,
            "degraded": not vlm_judged,
            "review_status": review,
            "reviewed_by": "复核员-李工" if review != "pending" else "",
            "reviewed_at": _iso(i * 9 + 3) if review != "pending" else "",
            "remark": "" if review == "pending" else "复核确认，建议纳入养护计划",
            "geometry": {
                "bbox": [round(180 + i * 13, 1), round(240 + i * 9, 1), round(420 + i * 17, 1), round(390 + i * 11, 1)],
                "length_m": round(0.4 + (i % 8) * 0.35, 2),
                "width_m": round(0.03 + (i % 5) * 0.014, 3),
                "area_m2": round(0.05 + (i % 6) * 0.08, 3),
                "roi_ratio": round(0.012 + (i % 7) * 0.004, 3),
            },
            "location": {
                "road_name": data["road_name"], "route_code": data["route_code"],
                "stake": data["stake"], "lane": data["lane"], "direction": data["direction"],
                "gps": data["gps"], "captured_at": data["captured_at"],
            },
            "evidence": {"original": "", "frame": "", "crop": "", "overlay": "", "video_clip": ""},
            "model_version": "v2.3.1",
            "params_snapshot": "yolo_threshold=0.35; vlm_threshold=0.65; mode=yolo_crop_vlm; rag=true",
            "reasoning": ("YOLO 粗筛命中候选区域，裁剪后经 VLM 依据《公路技术状况评定标准》第 4.2 条复核："
                          f"判定为{category_names[cat_id]}（{'严重' if sev == 'critical' else '较重' if sev == 'major' else '轻微'}），"
                          "建议结合桩号定位现场处置。") if vlm_judged else "VLM 服务不可用，保留 YOLO 粗筛结果（未精细判断）",
            "frame_time": f"00:{i % 60:02d}" if data["kind"] == "video" else "",
            "track_id": f"T-{i:03d}",
            "is_false_positive": review == "false_positive",
            "created_at": _iso(i * 7 + 2),
        })

    standards = [
        {"id": 1, "name": "JTG H20-2007 公路技术状况评定标准.pdf", "size": "3.6 MB", "chunks": 186, "rules": 64,
         "status": "done", "bound_tasks": "G320 主干路裂缝巡检、S103 视频时序巡检", "updated_at": _iso(60 * 24 * 12)},
        {"id": 2, "name": "公路路面养护巡检作业规程.pdf", "size": "1.8 MB", "chunks": 94, "rules": 31,
         "status": "done", "bound_tasks": "G320 主干路裂缝巡检", "updated_at": _iso(60 * 24 * 5)},
        {"id": 3, "name": "桥梁与隧道连接段病害分级指引.pdf", "size": "2.1 MB", "chunks": 0, "rules": 0,
         "status": "failed", "error": "PDF 为扫描件无文本层，需 OCR 预处理后重新上传", "bound_tasks": "",
         "updated_at": _iso(60 * 8)},
    ]
    rules = [
        {"id": 1, "doc_id": 1, "code": "JTG4.2.1", "title": "沥青路面裂缝宽度分级",
         "content": "轻：缝宽 <3mm；中：3–10mm；重：>10mm 或伴随松散、破碎。",
         "severity_basis": "缝宽与伴随病害", "status": "enabled"},
        {"id": 2, "doc_id": 1, "code": "JTG4.2.3", "title": "坑槽面积与深度判定",
         "content": "坑槽深度 >25mm 或面积 >0.1m² 时应按较重及以上记录并纳入修复计划。",
         "severity_basis": "面积、深度", "status": "enabled"},
        {"id": 3, "doc_id": 1, "code": "JTG4.3.2", "title": "车辙深度评定阈值",
         "content": "车辙深度 10–25mm 为较重，超过 25mm 为严重。",
         "severity_basis": "车辙深度", "status": "enabled"},
        {"id": 4, "doc_id": 2, "code": "OP3.1.4", "title": "巡检影像须包含桩号与车道信息",
         "content": "每张巡检影像应关联路线编码、桩号、车道、方向和采集时间，便于复核定位。",
         "severity_basis": "元数据完整性", "status": "pending"},
    ]

    evaluation = [
        {"model_id": 1, "version": "v2.3.1", "dataset": "复核确认集-2026Q4（428 张）",
         "precision": 0.891, "recall": 0.836, "map50": 0.872, "vlm_agreement": 0.914,
         "latency_ms": 23.5, "fps": 42.5, "size_mb": 11.8, "params": "3.01M", "gpu_mem_mb": 860,
         "false_positive_samples": 34, "status": "生产主版本"},
        {"model_id": 2, "version": "v2.4.0-rc1", "dataset": "复核确认集-2026Q4（428 张）",
         "precision": 0.905, "recall": 0.874, "map50": 0.901, "vlm_agreement": 0.928,
         "latency_ms": 29.6, "fps": 33.8, "size_mb": 16.2, "params": "4.12M", "gpu_mem_mb": 1120,
         "false_positive_samples": 21, "status": "灰度评估中"},
        {"model_id": 3, "version": "v2.1.0", "dataset": "历史基线集-2026Q2（310 张）",
         "precision": 0.852, "recall": 0.781, "map50": 0.824, "vlm_agreement": 0.873,
         "latency_ms": 22.2, "fps": 45.1, "size_mb": 11.5, "params": "3.01M", "gpu_mem_mb": 820,
         "false_positive_samples": 52, "status": "历史基线"},
    ]

    reports = [
        {"id": 1, "name": "G320 主干路裂缝巡检报告", "scope": "任务 #1 · G320 沪闵路", "format": "PDF",
         "defect_count": 12, "severe_count": 3, "model_version": "v2.3.1", "created_at": _iso(60), "created_by": "巡检员-王工"},
        {"id": 2, "name": "2026年第4周道路缺陷周报", "scope": "全部路段 · 近 7 日", "format": "Excel",
         "defect_count": 28, "severe_count": 7, "model_version": "v2.3.1", "created_at": _iso(60 * 24 * 2), "created_by": "管理员"},
    ]

    users = [
        {"id": 1, "username": "admin", "display_name": "系统管理员", "role": "admin", "role_label": "管理员",
         "menus": "全部菜单", "data_scope": "全部项目 / 路段 / 任务", "enabled": True, "updated_at": _iso(60 * 24 * 40)},
        {"id": 2, "username": "reviewer", "display_name": "复核员-李工", "role": "reviewer", "role_label": "复核员",
         "menus": "仪表板、缺陷记录与复核、结果预览、运行监控", "data_scope": "G320、S103 路段", "enabled": True,
         "updated_at": _iso(60 * 24 * 10)},
        {"id": 3, "username": "inspector", "display_name": "巡检员-王工", "role": "inspector", "role_label": "巡检员",
         "menus": "仪表板、检测数据、检测任务、缺陷记录、报告导出、巡检助手", "data_scope": "G320 项目", "enabled": True,
         "updated_at": _iso(60 * 24 * 4)},
    ]

    audit_logs = [
        {"id": 1, "time": _iso(15), "actor": "复核员-李工", "action": "复核确认", "target": "缺陷 #5001",
         "detail": "确认类别=裂缝，严重度=严重", "result": "success"},
        {"id": 2, "time": _iso(36), "actor": "复核员-李工", "action": "标记误报", "target": "缺陷 #5004",
         "detail": "标线阴影误判为裂缝，已回流至误报样本库", "result": "success"},
        {"id": 3, "time": _iso(60), "actor": "巡检员-王工", "action": "导出报告", "target": "G320 主干路裂缝巡检报告",
         "detail": "PDF · 12 条缺陷 · 模型 v2.3.1", "result": "success"},
        {"id": 4, "time": _iso(255), "actor": "巡检员-王工", "action": "删除数据", "target": "检测数据 #9",
         "detail": "关联的检测任务不存在，删除成功", "result": "success"},
    ]

    return {
        "lock": threading.RLock(),
        "datasets": datasets,
        "categories": categories,
        "models": models,
        "tasks": tasks,
        "defects": defects,
        "standards": standards,
        "rules": rules,
        "evaluation": evaluation,
        "reports": reports,
        "users": users,
        "audit_logs": audit_logs,
        "vlm_prompt": "你是道路工程巡检专家。请依据给定规范，对候选区域输出 JSON：defect_type、severity、basis、confidence。",
        "chat_sessions": [
            {"id": "sess_1", "title": "统计 G320 严重缺陷", "mode": "query", "updated_at": _iso(28)},
            {"id": "sess_2", "title": "创建夜间坑槽检测任务草稿", "mode": "draft", "updated_at": _iso(90)},
        ],
        "chat_messages": {
            "sess_1": [
                {"role": "user", "content": "统计 G320 的严重缺陷数量", "time": _iso(28)},
                {"role": "assistant", "content": "G320 沪闵路当前共有 3 条严重缺陷，主要集中在 K12+350 与 K12+800，其中裂缝 2 条、坑槽 1 条，均已完成 VLM 精细判断，2 条待复核。", "time": _iso(28)},
            ],
        },
        "settings_text": (
            "# 道路缺陷巡检智能分析系统运行配置（演示）\n"
            "FLASK_HOST=0.0.0.0\n"
            "FLASK_PORT=8080\n"
            "YOLO_INFER_BATCH_SIZE=1\n"
            "YOLO_COARSE_THRESHOLD=0.35\n"
            "VLM_CONFIDENCE_THRESHOLD=0.65\n"
            "VLM_QUEUE_DELAY_THRESHOLD=15\n"
            "VIDEO_FRAME_INTERVAL=10\n"
            "TEMPORAL_WINDOW_SECONDS=5\n"
            "EVIDENCE_VIDEO_SECONDS=10\n"
            "LOW_CONFIDENCE_REVIEW=true\n"
        ),
        "reload_history": [
            {"time": _iso(120), "scope": "YOLO Worker / VLM Consumer / Saver / Flask", "result": "success",
             "detail": "配置校验通过，4 个进程已热重载"},
        ],
    }


DEMO = build_demo_store()


def audit(store: dict, actor: str, action: str, target: str, detail: str, result: str = "success"):
    """记录审计日志：复核、修正、误报标记、导出、删除等操作留痕。"""
    entry = {"id": max([x["id"] for x in store["audit_logs"]] + [0]) + 1,
             "time": _now_iso(), "actor": actor, "action": action, "target": target,
             "detail": detail, "result": result}
    store["audit_logs"].insert(0, entry)
    return entry


def dashboard_payload(store: dict, range_key: str = "today") -> dict:
    defects = store["defects"]
    today_count = sum(1 for d in defects if (datetime.now() - datetime.fromisoformat(d["created_at"])).days == 0)
    severe_count = sum(1 for d in defects if d["severity"] == "critical")
    pending_review = sum(1 for d in defects if d["review_status"] == "pending")
    degraded_count = sum(1 for d in defects if d["degraded"])
    running_tasks = sum(1 for t in store["tasks"] if t["status"] not in ("done", "failed", "canceled", "stopped"))
    images = sum(1 for x in store["datasets"] if x["kind"] == "image")
    videos = sum(1 for x in store["datasets"] if x["kind"] == "video")

    if range_key == "7d":
        labels = _day_labels(7)
        base = [4, 6, 3, 9, 7, 11, 8]
    elif range_key == "30d":
        labels = [f"{i + 1}日" for i in range(30)]
        base = [3 + (i * 7) % 8 for i in range(30)]
    else:
        labels = [f"{h:02d}:00" for h in range(0, 24, 3)]
        base = [0, 1, 1, 2, 1, 3, 2, 4]

    trend = [{"label": label, "value": val} for label, val in zip(labels, base)]
    cat_counts, sev_counts, road_counts = {}, {}, {}
    for d in defects:
        cat_counts[d["category_name"]] = cat_counts.get(d["category_name"], 0) + 1
        sev_counts[d["severity"]] = sev_counts.get(d["severity"], 0) + 1
        road_counts[d["location"]["road_name"]] = road_counts.get(d["location"]["road_name"], 0) + 1

    def to_dist(mapping):
        return [{"label": k, "value": v} for k, v in sorted(mapping.items(), key=lambda x: -x[1])]

    return {
        "stats": {
            "images": images, "videos": videos, "datasets": len(store["datasets"]),
            "tasks": len(store["tasks"]), "tasks_running": running_tasks,
            "defects_today": today_count, "defects_total": len(defects),
            "severe": severe_count, "pending_review": pending_review,
            "degraded": degraded_count, "false_positive": sum(1 for d in defects if d["is_false_positive"]),
        },
        "trend": trend,
        "category_dist": to_dist(cat_counts),
        "severity_dist": to_dist(sev_counts),
        "road_dist": to_dist(road_counts),
        "recent_defects": defects[:8],
        "range": range_key,
        "meta": {"source": "demo", "updated_at": _now_iso()},
    }
