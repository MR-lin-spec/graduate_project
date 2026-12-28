"""MySQL 连接、会话管理与建表入口。"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from flask import g, has_app_context
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.config import config
from backend.orm import Base

engine = create_engine(
    config.mysql_dsn,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=10,
    max_overflow=10,
    pool_timeout=10,
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def init_db() -> None:
    """创建全部业务表（幂等）。"""
    Base.metadata.create_all(bind=engine)


def get_session() -> Session:
    """获取只读请求会话，随 Flask 请求上下文自动关闭，避免连接池耗尽。"""
    if not has_app_context():
        return SessionLocal()
    db = getattr(g, "_read_session", None)
    if db is None:
        db = SessionLocal()
        g._read_session = db
    return db


def close_app_session(_exc=None) -> None:
    """Flask teardown_appcontext 回调：释放当前请求持有的只读会话。"""
    db = g.pop("_read_session", None)
    if db is not None:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
