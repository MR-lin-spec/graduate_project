"""巡检助手会话与 SSE 流式问答/任务草稿接口。"""
from __future__ import annotations

import time

from flask import Blueprint, request
from sqlalchemy import delete, select

from backend.assistant import stream_events
from backend.db import get_session, session_scope
from backend.orm import ChatMessage, ChatSession
from backend.routes._helpers import err, json_body, ok, sse_data, sse_response
from backend.security import current_user
from backend.serializers import iso_now, payload, serialize

bp = Blueprint("assistant", __name__, url_prefix="/api")


def _session_rows(db, user_id: int):
    return [s for s in db.scalars(select(ChatSession).order_by(ChatSession.updated_at.desc())).all()
            if not s.user_id or s.user_id == user_id]


@bp.get("/chat/sessions")
def list_sessions():
    user = current_user()
    db = get_session()
    return payload([serialize(s) for s in _session_rows(db, user.id)])


@bp.post("/chat/sessions")
def create_session():
    body = json_body()
    user = current_user()
    sid = f"sess_{int(time.time() * 1000)}"
    with session_scope() as db:
        item = ChatSession(id=sid, title=body.get("title") or "新的巡检咨询",
                           mode=body.get("mode", "query"), user_id=user.id,
                           updated_at=iso_now(), created_at=iso_now())
        db.add(item)
        db.flush()
        return ok(item=serialize(item), meta={"source": "mysql"}), 201


@bp.get("/chat/sessions/<session_id>/messages")
def list_messages(session_id: str):
    db = get_session()
    rows = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id)).all()
    return payload([serialize(r) for r in rows])


@bp.delete("/chat/sessions/<session_id>/messages")
def clear_messages(session_id: str):
    with session_scope() as db:
        db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
        return ok(meta={"source": "mysql"})


@bp.get("/stream/assistant")
def stream_assistant():
    question = (request.args.get("q") or "").strip()
    mode = request.args.get("mode", "query")
    user = current_user()
    session_id = request.args.get("session_id") or ""

    def gen():
        if session_id and question:
            with session_scope() as db:
                db.add(ChatMessage(session_id=session_id, role="user", content=question, time=iso_now()))
                chat = db.get(ChatSession, session_id)
                if chat:
                    chat.updated_at = iso_now()
        answer = ""
        for event in stream_events(question, mode, user):
            if event.get("type") == "done":
                answer = event.get("content", "")
            yield sse_data(event)
        if session_id and answer:
            with session_scope() as db:
                db.add(ChatMessage(session_id=session_id, role="assistant", content=answer, time=iso_now()))

    return sse_response(gen())
