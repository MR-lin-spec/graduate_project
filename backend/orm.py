"""道路缺陷巡检业务表 ORM 定义（SQLAlchemy 2.0 declarative）。

字段命名与前端演示契约（demo_data.DEMO）保持一致，便于前端零改动切换真实后端。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(20), default="inspector")  # admin/reviewer/inspector
    menus: Mapped[str] = mapped_column(Text, default="")
    data_scope: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(16), default="image")  # image/video/rtsp
    object_key: Mapped[str] = mapped_column(String(512), default="")
    road_name: Mapped[str] = mapped_column(String(128), default="")
    route_code: Mapped[str] = mapped_column(String(32), default="")
    stake: Mapped[str] = mapped_column(String(32), default="")
    lane: Mapped[str] = mapped_column(String(64), default="")
    direction: Mapped[str] = mapped_column(String(32), default="")
    gps: Mapped[str] = mapped_column(String(64), default="")
    captured_at: Mapped[str] = mapped_column(String(32), default="")
    file_size: Mapped[str] = mapped_column(String(32), default="0.0 MB")
    duration: Mapped[int] = mapped_column(Integer, default=0)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    exif: Mapped[str] = mapped_column(Text, default="")
    frames: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="parsed")  # parsed/failed/offline/processing
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")
    updated_at: Mapped[str] = mapped_column(String(32), default="")


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64))
    definition: Mapped[str] = mapped_column(Text, default="")
    severity_rules: Mapped[str] = mapped_column(Text, default="")
    color: Mapped[str] = mapped_column(String(16), default="#2474F5")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class ModelVersion(Base):
    __tablename__ = "models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128))
    version: Mapped[str] = mapped_column(String(64))
    file: Mapped[str] = mapped_column(String(255))
    object_key: Mapped[str] = mapped_column(String(512), default="")
    params: Mapped[str] = mapped_column(String(32), default="-")
    size_mb: Mapped[float] = mapped_column(Float, default=0)
    map50: Mapped[float] = mapped_column(Float, default=0)
    precision: Mapped[float] = mapped_column(Float, default=0)
    recall: Mapped[float] = mapped_column(Float, default=0)
    fps: Mapped[float] = mapped_column(Float, default=0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0)
    vlm_agreement: Mapped[float] = mapped_column(Float, default=0)
    gpu_mem_mb: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    is_gray: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String(32), default="")
    prompt_template: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128))
    data_ids: Mapped[list] = mapped_column(JSON, default=list)
    data_names: Mapped[str] = mapped_column(Text, default="")
    category_ids: Mapped[list] = mapped_column(JSON, default=list)
    model_id: Mapped[int] = mapped_column(Integer, default=0)
    model_version: Mapped[str] = mapped_column(String(64), default="")
    mode: Mapped[str] = mapped_column(String(32), default="yolo_crop_vlm")
    vlm_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    yolo_threshold: Mapped[float] = mapped_column(Float, default=0.35)
    vlm_threshold: Mapped[float] = mapped_column(Float, default=0.65)
    low_conf_review: Mapped[bool] = mapped_column(Boolean, default=True)
    roi: Mapped[list] = mapped_column(JSON, default=list)
    frame_interval: Mapped[int] = mapped_column(Integer, default=10)
    temporal_window: Mapped[int] = mapped_column(Integer, default=5)
    rag_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_video: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(24), default="waiting")
    stage_index: Mapped[int] = mapped_column(Integer, default=0)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    degraded: Mapped[bool] = mapped_column(Boolean, default=False)
    data_count: Mapped[int] = mapped_column(Integer, default=0)
    defect_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")
    updated_at: Mapped[str] = mapped_column(String(32), default="")


class Defect(Base):
    __tablename__ = "defects"
    __table_args__ = (UniqueConstraint("task_id", "dedup_key", name="uq_defect_task_dedup"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(Integer, index=True)
    task_name: Mapped[str] = mapped_column(String(128), default="")
    data_id: Mapped[int] = mapped_column(Integer, index=True)
    data_name: Mapped[str] = mapped_column(String(255), default="")
    category_code: Mapped[str] = mapped_column(String(32), default="crack")
    category_name: Mapped[str] = mapped_column(String(64), default="")
    severity: Mapped[str] = mapped_column(String(16), default="minor")
    yolo_conf: Mapped[float] = mapped_column(Float, default=0)
    vlm_conf: Mapped[float] = mapped_column(Float, default=0)
    vlm_judged: Mapped[bool] = mapped_column(Boolean, default=False)
    degraded: Mapped[bool] = mapped_column(Boolean, default=False)
    review_status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewed_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_at: Mapped[str] = mapped_column(String(32), default="")
    remark: Mapped[str] = mapped_column(Text, default="")
    bbox: Mapped[list] = mapped_column(JSON, default=list)
    length_m: Mapped[float] = mapped_column(Float, default=0)
    width_m: Mapped[float] = mapped_column(Float, default=0)
    area_m2: Mapped[float] = mapped_column(Float, default=0)
    roi_ratio: Mapped[float] = mapped_column(Float, default=0)
    road_name: Mapped[str] = mapped_column(String(128), default="")
    route_code: Mapped[str] = mapped_column(String(32), default="")
    stake: Mapped[str] = mapped_column(String(32), default="")
    lane: Mapped[str] = mapped_column(String(64), default="")
    direction: Mapped[str] = mapped_column(String(32), default="")
    gps: Mapped[str] = mapped_column(String(64), default="")
    captured_at: Mapped[str] = mapped_column(String(32), default="")
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    model_version: Mapped[str] = mapped_column(String(64), default="")
    params_snapshot: Mapped[str] = mapped_column(Text, default="")
    reasoning: Mapped[str] = mapped_column(Text, default="")
    frame_time: Mapped[str] = mapped_column(String(16), default="")
    track_id: Mapped[str] = mapped_column(String(32), default="")
    is_false_positive: Mapped[bool] = mapped_column(Boolean, default=False)
    dedup_key: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")


class Standard(Base):
    __tablename__ = "standards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255))
    size: Mapped[str] = mapped_column(String(32), default="0 KB")
    object_key: Mapped[str] = mapped_column(String(512), default="")
    chunks: Mapped[int] = mapped_column(Integer, default=0)
    rules: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="processing")
    error: Mapped[str] = mapped_column(Text, default="")
    bound_tasks: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[int] = mapped_column(Integer, index=True)
    code: Mapped[str] = mapped_column(String(64), default="")
    title: Mapped[str] = mapped_column(String(128), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    severity_basis: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(20), default="enabled")
    keywords: Mapped[str] = mapped_column(Text, default="")


class Evaluation(Base):
    __tablename__ = "evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(Integer, index=True)
    version: Mapped[str] = mapped_column(String(64), default="")
    dataset: Mapped[str] = mapped_column(String(128), default="")
    precision: Mapped[float] = mapped_column(Float, default=0)
    recall: Mapped[float] = mapped_column(Float, default=0)
    map50: Mapped[float] = mapped_column(Float, default=0)
    vlm_agreement: Mapped[float] = mapped_column(Float, default=0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0)
    fps: Mapped[float] = mapped_column(Float, default=0)
    size_mb: Mapped[float] = mapped_column(Float, default=0)
    params: Mapped[str] = mapped_column(String(32), default="-")
    gpu_mem_mb: Mapped[int] = mapped_column(Integer, default=0)
    false_positive_samples: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255))
    scope: Mapped[str] = mapped_column(Text, default="")
    format: Mapped[str] = mapped_column(String(16), default="PDF")
    defect_count: Mapped[int] = mapped_column(Integer, default=0)
    severe_count: Mapped[int] = mapped_column(Integer, default=0)
    model_version: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    object_key: Mapped[str] = mapped_column(String(512), default="")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    time: Mapped[str] = mapped_column(String(32), default="")
    actor: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(64), default="")
    target: Mapped[str] = mapped_column(String(255), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[str] = mapped_column(String(20), default="success")


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255), default="新的巡检咨询")
    mode: Mapped[str] = mapped_column(String(20), default="query")
    user_id: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    role: Mapped[str] = mapped_column(String(16), default="user")
    content: Mapped[str] = mapped_column(Text, default="")
    time: Mapped[str] = mapped_column(String(32), default="")


class FeedbackSample(Base):
    """人工复核确认与误报回流样本库。"""
    __tablename__ = "feedback_samples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    defect_id: Mapped[int] = mapped_column(Integer, index=True)
    category_code: Mapped[str] = mapped_column(String(32), default="")
    severity: Mapped[str] = mapped_column(String(16), default="")
    is_false_positive: Mapped[bool] = mapped_column(Boolean, default=False)
    object_key: Mapped[str] = mapped_column(String(512), default="")
    remark: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(32), default="")


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[str] = mapped_column(String(32), default="")
