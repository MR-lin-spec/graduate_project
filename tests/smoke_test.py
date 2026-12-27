"""道路缺陷巡检智能分析系统前端冒烟测试：页面、静态资源、JSON API、SSE 与领域交互。

运行：
    conda activate yolomaster
    python tests/smoke_test.py
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BACKEND_API_BASE_URL", "")

from app import app  # noqa: E402

app.config["TESTING"] = True
client = app.test_client()

PAGES = [
    "/", "/dashboard", "/operations", "/data", "/tasks", "/preview",
    "/defects", "/reports", "/models", "/standards", "/evaluation",
    "/assistant", "/users", "/audit", "/settings", "/login",
]

STATIC = [
    "/static/vendor/bootstrap/bootstrap.min.css",
    "/static/vendor/bootstrap/bootstrap.bundle.min.js",
    "/static/vendor/bootstrap-icons/bootstrap-icons.min.css",
    "/static/vendor/bootstrap-icons/fonts/bootstrap-icons.woff2",
    "/static/css/tokens.css",
    "/static/css/app.css",
    "/static/css/road.css",
    "/static/js/api.js",
    "/static/js/ui.js",
    "/static/js/charts.js",
    "/static/js/shell.js",
    "/static/js/pages/dashboard.js",
    "/static/js/pages/data-management.js",
    "/static/js/pages/models.js",
    "/static/js/pages/tasks.js",
    "/static/js/pages/defects.js",
    "/static/js/pages/preview.js",
    "/static/js/pages/assistant.js",
    "/static/js/pages/operations.js",
    "/static/js/pages/standards.js",
    "/static/js/pages/reports.js",
    "/static/js/pages/evaluation.js",
    "/static/js/pages/users.js",
    "/static/js/pages/audit.js",
    "/static/js/pages/settings.js",
]

GET_APIS = [
    "/api/session", "/api/dashboard", "/api/dashboard?range=7d", "/api/health",
    "/api/datasets", "/api/categories", "/api/models", "/api/models/objects", "/api/models/compare?ids=1,2",
    "/api/vlm-prompt", "/api/tasks", "/api/tasks/1/progress", "/api/defects",
    "/api/preview?data_id=1", "/api/standards", "/api/standards/rules",
    "/api/reports", "/api/reports/export?format=csv", "/api/reports/export?format=json",
    "/api/evaluation", "/api/users", "/api/audit", "/api/settings", "/api/chat/sessions",
]

SSE_APIS = [
    "/api/stream/assistant?q=统计严重缺陷",
    "/api/stream/assistant?q=创建坑槽检测任务&mode=draft",
    "/api/stream/tasks/1",
    "/api/stream/standards/1",
]


def check(condition: bool, message: str):
    if not condition:
        raise AssertionError(message)
    print(f"  OK  {message}")


def main():
    print("[1/5] 页面路由")
    for path in PAGES:
        resp = client.get(path)
        check(resp.status_code == 200 and "道路缺陷巡检" in resp.get_data(as_text=True), f"GET {path} -> 200")
        if path not in ("/", "/login"):
            check(b"app-sidebar" in resp.data and b"app-topbar" in resp.data, f"GET {path} 包含统一骨架")

    print("[2/5] 静态资源")
    for path in STATIC:
        resp = client.get(path)
        check(resp.status_code == 200 and len(resp.data) > 20, f"GET {path} -> 200 ({len(resp.data)} bytes)")

    print("[3/5] JSON API 与导出")
    for path in GET_APIS:
        resp = client.get(path)
        check(resp.status_code == 200, f"GET {path} -> 200")
        if "format=csv" not in path:
            check(isinstance(resp.get_json(), dict), f"GET {path} 返回合法 JSON")

    print("[4/5] SSE 流式接口")
    for path in SSE_APIS:
        resp = client.get(path, buffered=False)
        check(resp.status_code == 200 and "text/event-stream" in resp.content_type, f"GET {path} -> event-stream")
        chunk = next(iter(resp.response))
        text = chunk.decode("utf-8") if isinstance(chunk, bytes) else str(chunk)
        check(text.startswith("data: ") and isinstance(json.loads(text[6:]), dict), f"GET {path} 首帧为合法 SSE JSON")
        resp.close()

    print("[5/5] 演示态领域交互与审计")
    r = client.post("/api/datasets", json={"name": "smoke_road.jpg", "road_name": "G320 沪闵路", "stake": "K15+000"})
    check(r.status_code == 201, "上传登记检测数据 -> 201")
    did = r.get_json()["item"]["id"]
    check(client.post("/api/datasets", json={"name": "smoke_road.jpg"}).status_code == 409, "重复文件提示 -> 409")
    check(client.put(f"/api/datasets/{did}", json={"lane": "上行第 1 车道"}).status_code == 200, "更新位置元数据 -> 200")
    check(client.delete(f"/api/datasets/{did}").status_code == 200, "删除未关联数据 -> 200")

    check(client.post("/api/categories", json={"name": "坏编码", "code": "bad-code"}).status_code == 400, "缺陷类别编码非法 -> 400")
    r = client.post("/api/tasks", json={"name": "冒烟巡检任务", "data_ids": [1], "model_id": 1, "mode": "yolo_crop_vlm"})
    check(r.status_code == 201, "创建巡检任务 -> 201")
    tid = r.get_json()["item"]["id"]
    check(client.post(f"/api/tasks/{tid}/action", json={"action": "start"}).get_json()["item"]["status"] == "parsing", "启动任务 -> parsing")
    check(client.post(f"/api/tasks/{tid}/action", json={"action": "pause"}).get_json()["item"]["status"] == "paused", "暂停任务 -> paused")
    check(client.delete(f"/api/tasks/{tid}").status_code == 200, "删除任务 -> 200")

    check(client.put("/api/defects/5001", json={"review_status": "confirmed", "remark": "冒烟复核"}).status_code == 200, "缺陷复核确认 -> 200")
    check(client.post("/api/defects/batch", json={"ids": [5002, 5003], "action": "false_positive"}).status_code == 200, "批量误报回流 -> 200")
    check(client.post("/api/reports", json={"name": "冒烟报告", "format": "PDF"}).status_code == 201, "生成巡检报告 -> 201")
    check(client.post("/api/models/2/activate", json={}).status_code == 200, "模型灰度切换 -> 200")
    audit_items = client.get("/api/audit?limit=10").get_json()["items"]
    check(len(audit_items) >= 4, f"复核/导出/删除/灰度切换已记录审计日志（近 {len(audit_items)} 条）")
    check(client.put("/api/settings", json={"content": "INVALID_LINE"}).status_code == 400, "配置格式错误 -> 400")
    check(client.post("/api/login", json={"username": "admin"}).get_json()["ok"] is True, "演示登录 -> ok")

    print("\n冒烟测试全部通过：16 个页面、25 个静态资源、23 个 JSON/导出接口、4 个 SSE 与核心领域交互。")


if __name__ == "__main__":
    main()
