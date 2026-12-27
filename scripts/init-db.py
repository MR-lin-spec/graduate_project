"""初始化 MySQL 业务表与基础字典（幂等）。

运行：
    conda activate yolomaster
    python scripts/init-db.py
"""
from __future__ import annotations

import os
import secrets
import sys

from sqlalchemy import select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend import storage
from backend.config import config
from backend.db import init_db, session_scope
from backend.orm import Category, ModelVersion, SystemSetting, User
from backend.routes.system import DEFAULT_SETTINGS, HISTORY_KEY, SETTINGS_KEY
from backend.security import hash_password
from backend.serializers import iso_now

CATEGORIES = [
    ("crack", "裂缝", "路面纵向、横向或网状开裂，含轻度发丝裂缝与结构性裂缝",
     "宽度 <3mm 轻微；3–10mm 较重；>10mm 或伴随破碎为严重", "#EF4444"),
    ("pothole", "坑槽", "路面局部破损形成坑洞，深度与面积超过规定阈值",
     "直径 <0.3m 轻微；0.3–0.8m 较重；>0.8m 或深度 >5cm 严重", "#F59E0B"),
    ("rutting", "车辙", "轮迹带沿行车方向产生的永久性凹陷",
     "深度 <10mm 轻微；10–25mm 较重；>25mm 严重", "#8B5CF6"),
    ("subsidence", "沉陷", "路基或路面局部不均匀下沉",
     "深度 <20mm 轻微；20–50mm 较重；>50mm 严重", "#2474F5"),
    ("manhole", "井盖破损", "检查井盖缺失、破损、翘曲或与路面高差超标",
     "轻微破损较重；缺失或高差 >30mm 严重", "#20B8A8"),
    ("marking", "标线缺失", "车道标线、导向箭头磨损或缺失",
     "局部磨损轻微；影响辨识较重；关键路口缺失严重", "#10B981"),
]

USERS = [
    ("admin", "系统管理员", "admin", "全部菜单", "全部项目 / 路段 / 任务", "INIT_ADMIN_PASSWORD"),
    ("reviewer", "复核员-李工", "reviewer", "仪表板、缺陷记录与复核、结果预览、运行监控", "G320、S103 路段", "INIT_REVIEWER_PASSWORD"),
    ("inspector", "巡检员-王工", "inspector", "仪表板、检测数据、检测任务、缺陷记录、报告导出、巡检助手", "G320 项目", "INIT_INSPECTOR_PASSWORD"),
]


def main():
    init_db()
    storage.ensure_bucket()
    generated = {}
    with session_scope() as db:
        for code, name, definition, rules, color in CATEGORIES:
            if not db.scalars(select(Category).where(Category.code == code)).first():
                db.add(Category(code=code, name=name, definition=definition,
                                severity_rules=rules, color=color, enabled=code != "marking"))
        for username, display, role, menus, scope, env_name in USERS:
            if db.scalars(select(User).where(User.username == username)).first():
                continue
            password = os.getenv(env_name) or secrets.token_urlsafe(10)
            generated[username] = password
            db.add(User(username=username, display_name=display, role=role,
                        password_hash=hash_password(password), menus=menus,
                        data_scope=scope, enabled=True))
        if not db.scalars(select(ModelVersion)).first():
            db.add(ModelVersion(
                name="RoadDefect-YOLO", version="v0.1.0", file="road_defect.onnx",
                enabled=False, created_at=iso_now(), note="占位模型记录；请通过 /api/models/<id>/upload 上传真实 .onnx 模型后启用",
            ))
        if not db.get(SystemSetting, SETTINGS_KEY):
            db.add(SystemSetting(key=SETTINGS_KEY, value=DEFAULT_SETTINGS, updated_at=iso_now()))
        if not db.get(SystemSetting, HISTORY_KEY):
            db.add(SystemSetting(key=HISTORY_KEY, value="[]", updated_at=iso_now()))
    print(f"数据库初始化完成：{config.mysql_host}:{config.mysql_port}/{config.mysql_database}")
    print(f"MinIO 桶就绪：{config.minio_endpoint}/{config.minio_bucket}")
    if generated:
        print("首次创建的账号密码（仅显示一次，请妥善保存）：")
        for username, password in generated.items():
            print(f"  {username}: {password}")
    else:
        print("基础账号已存在，未修改密码。")


if __name__ == "__main__":
    main()
