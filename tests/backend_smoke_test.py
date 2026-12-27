"""后端真实链路冒烟测试：MySQL + Redis + MinIO + 鉴权 + 推理管线 + SSE + 报告导出。

运行（需先启动 infra/start-infra.sh）：
    conda activate yolomaster
    python scripts/init-db.py
    python tests/backend_smoke_test.py
"""
from __future__ import annotations

import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("INIT_ADMIN_PASSWORD", "admin123456")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

from backend.app import app  # noqa: E402
from backend.db import init_db, session_scope  # noqa: E402
from backend.orm import ModelVersion, User  # noqa: E402
import backend.pipeline as pipeline  # noqa: E402
from backend.pipeline import run_task  # noqa: E402
from backend.security import hash_password  # noqa: E402

app.config["TESTING"] = True
client = app.test_client()
ADMIN_PWD = os.environ["INIT_ADMIN_PASSWORD"]


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print(f"  OK  {msg}")


def login(username="admin", password=ADMIN_PWD):
    r = client.post("/api/login", json={"username": username, "password": password})
    check(r.status_code == 200 and r.get_json().get("ok"), f"登录 {username} -> 200")
    return r


def _png_bytes() -> bytes:
    frame = np.full((240, 320, 3), (220, 215, 205), dtype=np.uint8)
    cv2.rectangle(frame, (120, 110), (210, 160), (60, 60, 60), -1)
    ok, buf = cv2.imencode(".png", frame)
    assert ok
    return buf.tobytes()


def _pdf_bytes() -> bytes:
    """最小文本层 PDF（含评定条款）用于真实 pdftotext 解析。"""
    content = (
        "BT /F1 12 Tf 50 760 Td (4.2.1 Crack width severity: <3mm minor, 3-10mm major, >10mm critical.) Tj ET\n"
        "BT /F1 12 Tf 50 740 Td (4.2.3 Pothole depth >25mm or area >0.1m2 shall be major.) Tj ET\n"
    )
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content.encode())} >>\nstream\n{content}endstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = [0]
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n{body}\nendobj\n".encode())
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def minimal_onnx_bytes() -> bytes:
    """生成仅用于接口校验的最小合法 ONNX（推理阶段由 FakePredictor 桩替代）。"""
    from onnx import TensorProto, helper
    import onnx
    graph = helper.make_graph(
        [helper.make_node("Identity", ["x"], ["y"])], "smoke",
        [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 3, 8, 8])],
        [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 3, 8, 8])],
    )
    return helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)]).SerializeToString()


def cleanup_smoke():
    """清理上次冒烟测试残留的业务对象（保留审计日志）。"""
    from backend.orm import (
        Category, Dataset, Defect, Evaluation, FeedbackSample, ModelVersion,
        Report, Rule, Standard, Task,
    )
    from backend import cache, storage
    for key in cache.client.scan_iter("rdi:defect:persist:*"):
        cache.client.delete(key)
    with session_scope() as db:
        for cls in (FeedbackSample, Defect, Task, Rule, Standard, Report, Evaluation, Dataset, Category, ModelVersion):
            for row in list(db.scalars(select(cls)).all()):
                name = str(getattr(row, "name", "") or "")
                if (name.startswith("smoke_") or name == "Smoke-YOLO" or "冒烟" in name
                        or getattr(row, "data_name", "").startswith("smoke_")
                        or getattr(row, "file", "") == "smoke.onnx"):
                    if getattr(row, "object_key", ""):
                        storage.remove(row.object_key)
                    db.delete(row)
        db.flush()


def main():
    print("[0/9] 初始化数据库与账号")
    init_db()
    with session_scope() as db:
        keep_enabled = [m.id for m in db.scalars(select(ModelVersion)).all() if m.enabled]
    cleanup_smoke()
    with session_scope() as db:
        admin = db.scalars(select(User).where(User.username == "admin")).first()
        admin.password_hash = hash_password(ADMIN_PWD)
        admin.enabled = True
    check(client.get("/api/dashboard").status_code == 401, "未登录访问受保护接口 -> 401")
    login()

    print("[1/9] 仪表板与健康检查")
    r = client.get("/api/dashboard?range=7d")
    check(r.status_code == 200 and "stats" in r.get_json(), "仪表板返回真实统计")
    check(r.get_json()["meta"]["source"] == "mysql", "数据来源标记 meta.source=mysql")
    r = client.get("/api/health")
    check(r.status_code == 200 and len(r.get_json()["services"]) >= 4, "健康检查返回 MySQL/Redis/MinIO/FFmpeg")
    check(client.get("/api/settings").status_code == 200, "系统配置读取 -> 200")
    check(client.post("/api/settings/reload", json={}).status_code == 200, "配置热重载广播 -> 200")

    print("[2/9] 检测数据真实上传与解析")
    png = _png_bytes()
    r = client.post("/api/datasets", data={
        "file": (io.BytesIO(png), "smoke_road_sample.png"),
        "road_name": "G320 沪闵路", "route_code": "G320", "stake": "K15+000",
    }, content_type="multipart/form-data")
    check(r.status_code == 201, "上传 PNG 并真实解析 -> 201")
    dataset = r.get_json()["item"]
    check(dataset["width"] == 320 and dataset["height"] == 240, "Pillow 解析图像宽高正确")
    check(dataset["status"] == "parsed", "解析状态 parsed")
    check(client.post("/api/datasets", json={"name": "smoke_road_sample.png"}).status_code == 409, "重复文件 -> 409")
    check(client.get(f"/api/media/{dataset['object_key']}").status_code == 200, "MinIO 原图代理读取 -> 200")
    check(client.put(f"/api/datasets/{dataset['id']}", json={"lane": "上行第 1 车道"}).status_code == 200, "更新位置元数据 -> 200")

    print("[3/9] 类别与 YOLO 权重版本")
    r = client.post("/api/categories", json={"name": "冒烟缺陷", "code": "smoke_defect"})
    check(r.status_code == 201, "新增缺陷类别 -> 201")
    cat_id = r.get_json()["item"]["id"]
    check(client.post("/api/categories", json={"name": "坏编码", "code": "bad-code"}).status_code == 400, "类别编码非法 -> 400")
    check(client.post("/api/models", json={"name": "Bad", "version": "v0", "file": "bad.pt"}).status_code == 400,
          "拒绝非 ONNX 模型登记 -> 400")
    r = client.post("/api/models", json={"name": "Smoke-YOLO", "version": "v0.0.1", "file": "smoke.onnx"})
    check(r.status_code == 201, "登记 ONNX 模型版本 -> 201")
    model_id = r.get_json()["item"]["id"]
    check(client.post(f"/api/models/{model_id}/upload", data={
        "file": (io.BytesIO(minimal_onnx_bytes()), "bad.pt"),
    }, content_type="multipart/form-data").status_code == 400, "拒绝非 ONNX 文件上传 -> 400")
    check(client.post(f"/api/models/{model_id}/upload", data={
        "file": (io.BytesIO(b"not-a-real-onnx"), "smoke.onnx"),
    }, content_type="multipart/form-data").status_code == 400, "拒绝损坏/占位 ONNX 文件 -> 400")
    r = client.post(f"/api/models/{model_id}/upload", data={
        "file": (io.BytesIO(minimal_onnx_bytes()), "smoke.onnx"),
    }, content_type="multipart/form-data")
    check(r.status_code == 200 and "object_key" in r.get_json()["item"], "上传合法 ONNX 模型至 MinIO -> 200")
    r = client.post(f"/api/models/{model_id}/activate", json={})
    check(r.status_code == 200 and r.get_json()["item"]["enabled"], "启用/灰度切换模型 -> 200")
    check(client.get("/api/version").get_json().get("inference") == "onnx_only", "运行时版本标识 inference=onnx_only")
    objects = client.get("/api/models/objects").get_json()["items"]
    check(any("smoke.onnx" in o["object_key"] for o in objects), "MinIO 已有 ONNX 对象列表 -> 200")
    check(client.post(f"/api/models/{model_id}/bind", json={"object_key": f"models/{model_id}/smoke.onnx"}).status_code == 200,
          "直接绑定已有 MinIO 对象 -> 200")
    check(client.post(f"/api/models/{model_id}/deactivate", json={}).status_code == 200, "停用模型版本 -> 200")
    check(client.post(f"/api/models/{model_id}/activate", json={}).status_code == 200, "重新启用模型版本 -> 200")

    print("[4/9] 任务调度与真实推理管线（无权重时降级）")
    r = client.post("/api/tasks", json={
        "name": "冒烟巡检任务", "data_ids": [dataset["id"]], "model_id": model_id,
        "mode": "yolo_only", "yolo_threshold": 0.1, "low_conf_review": True,
    })
    check(r.status_code == 201, "创建检测任务 -> 201")
    task_id = r.get_json()["item"]["id"]
    check(client.post(f"/api/tasks/{task_id}/action", json={"action": "start"}).status_code == 200,
          "启动任务并写入 Redis 队列 -> 200")

    class FakePredictor:
        """冒烟测试确定性候选框；真实环境由 ultralytics.YOLO + ONNX Runtime 加载 .onnx 模型。"""
        def predict(self, frame, **kwargs):
            class Arr(list):
                def tolist(self):
                    return list(self)
            class Box:
                xyxy = [Arr([120.0, 110.0, 210.0, 160.0])]
                conf = [0.82]
                cls = [0]
            class Pred:
                boxes = [Box()]
                names = {0: "crack"}
            return [Pred()]

    original_predictor = pipeline._yolo_predictor
    pipeline._yolo_predictor = lambda model: FakePredictor()
    try:
        result = run_task(task_id)
    finally:
        pipeline._yolo_predictor = original_predictor
    check(result["ok"] is True and result["defect_count"] >= 1, f"Worker 执行完整管线并持久化缺陷（{result}）")
    progress = client.get(f"/api/tasks/{task_id}/progress").get_json()
    check(progress["task"]["status"] == "done" and progress["task"]["stage_index"] == 6, "任务阶段推进至 done")
    sse = client.get(f"/api/stream/tasks/{task_id}", buffered=False)
    check(sse.status_code == 200 and "text/event-stream" in sse.content_type, "任务 SSE 流 -> event-stream")
    sse.close()

    print("[5/9] 缺陷复核、样本回流与预览")
    r = client.get("/api/defects")
    check(r.status_code == 200 and isinstance(r.get_json()["items"], list), "缺陷列表 -> 200")
    check(client.get("/api/preview?data_id=%s" % dataset["id"]).status_code == 200, "叠加预览接口 -> 200")
    with session_scope() as db:
        from backend.orm import Defect
        defect = db.scalars(select(Defect).order_by(Defect.id.desc())).first()
        defect_id = defect.id if defect else 0
    if defect_id:
        check(client.put(f"/api/defects/{defect_id}", json={"review_status": "confirmed", "remark": "冒烟复核"}).status_code == 200,
              "缺陷复核确认 -> 200")
        check(client.post("/api/defects/batch", json={"ids": [defect_id], "action": "export_samples"}).status_code == 200,
              "样本回流 -> 200")
    check(client.get("/api/samples").status_code == 200, "回流样本库查询 -> 200")

    print("[6/9] 规范 PDF 真实解析与 RAG 规则")
    r = client.post("/api/standards", data={
        "file": (io.BytesIO(_pdf_bytes()), "smoke_standard.pdf"),
    }, content_type="multipart/form-data")
    check(r.status_code == 201, "上传 PDF 规范 -> 201")
    doc_id = r.get_json()["item"]["id"]
    sse = client.get(f"/api/stream/standards/{doc_id}", buffered=False)
    frames = [chunk.decode("utf-8") for chunk in sse.response]
    sse.close()
    check(any('"type": "done"' in f for f in frames), "规范解析 SSE 返回 done")
    doc = client.get("/api/standards").get_json()["items"][0]
    check(doc["status"] == "done" and doc["rules"] > 0, f"pdftotext 解析入库 {doc['rules']} 条规则")
    check(client.get("/api/standards/rules").status_code == 200, "规则库查询 -> 200")
    check(client.post(f"/api/standards/{doc_id}/bind", json={"tasks": ["冒烟巡检任务"]}).status_code == 200, "规范绑定任务 -> 200")

    print("[7/9] 报告生成与导出")
    r = client.post("/api/reports", json={"name": "冒烟巡检报告", "format": "PDF"})
    check(r.status_code == 201 and r.get_json()["item"].get("download_url"), "生成真实 PDF 报告 -> 201")
    check(client.get(r.get_json()["item"]["download_url"]).status_code == 200, "PDF 报告对象读取 -> 200")
    check(client.post("/api/reports", json={"name": "冒烟 Excel 报告", "format": "Excel"}).status_code == 201, "生成 XLSX 报告 -> 201")
    check(client.get("/api/reports/export?format=csv").status_code == 200, "CSV 导出 -> 200")
    check(client.get("/api/reports/export?format=json").status_code == 200, "JSON 导出 -> 200")
    check(client.get("/api/reports/export?format=xlsx").status_code == 200, "XLSX 导出 -> 200")

    print("[8/9] 评估、用户权限与审计")
    check(client.post("/api/evaluation/run", json={"model_id": model_id}).status_code == 201, "生成模型评估 -> 201")
    check(client.get("/api/evaluation").status_code == 200, "评估指标查询 -> 200")
    r = client.post("/api/users", json={"username": "smoke_user", "display_name": "冒烟用户",
                                        "role": "inspector", "password": "smoke_user_pwd"})
    check(r.status_code == 201, "新增用户 -> 201")
    uid = r.get_json()["item"]["id"]
    check(client.put(f"/api/users/{uid}/password", json={"password": "new_pwd_2026"}).status_code == 200, "重置密码 -> 200")
    check(client.delete(f"/api/users/{uid}").status_code == 200, "删除用户 -> 200")
    audit_items = client.get("/api/audit?limit=20").get_json()["items"]
    check(len(audit_items) >= 5, f"审计日志已记录 {len(audit_items)} 条")

    print("[9/9] 巡检助手与 SSE")
    r = client.post("/api/chat/sessions", json={"title": "冒烟会话", "mode": "query"})
    check(r.status_code == 201, "创建助手会话 -> 201")
    sid = r.get_json()["item"]["id"]
    check(client.get(f"/api/chat/sessions/{sid}/messages").status_code == 200, "查询会话消息 -> 200")
    sse = client.get("/api/stream/assistant?q=统计严重缺陷", buffered=False)
    check(sse.status_code == 200 and "text/event-stream" in sse.content_type, "助手 SSE -> event-stream")
    sse.close()
    check(client.delete(f"/api/chat/sessions/{sid}/messages").status_code == 200, "清空会话消息 -> 200")

    cleanup_smoke()
    with session_scope() as db:
        for m in db.scalars(select(ModelVersion)).all():
            m.enabled = (m.id in keep_enabled)
    print("\n后端冒烟测试全部通过：真实 MySQL/Redis/MinIO、鉴权、上传解析、推理管线、复核、RAG、报告导出、SSE。")


if __name__ == "__main__":
    main()
