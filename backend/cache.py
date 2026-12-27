"""Redis 客户端：任务队列、进度 Pub/Sub、去重锁、配置热重载广播。"""
from __future__ import annotations

import json
import time

import redis

from backend.config import config

client = redis.Redis(
    host=config.redis_host,
    port=config.redis_port,
    password=config.redis_password or None,
    db=config.redis_db,
    socket_connect_timeout=config.probe_timeout,
    # BLPOP 最长阻塞 5s；socket 读取超时必须显著大于它，否则空闲轮询会周期性抛 TimeoutError
    socket_timeout=max(15, config.probe_timeout + 10),
    decode_responses=True,
)


def ping() -> bool:
    try:
        return bool(client.ping())
    except redis.RedisError:
        return False


def enqueue_task(task_id: int) -> None:
    client.rpush(config.task_queue_key, json.dumps({"task_id": task_id, "queued_at": time.time()}))


def dequeue_task(timeout: int = 5) -> dict | None:
    try:
        item = client.blpop(config.task_queue_key, timeout=timeout)
    except redis.TimeoutError:
        return None  # 队列空闲，属于正常心跳轮询
    if not item:
        return None
    try:
        return json.loads(item[1])
    except (ValueError, TypeError):
        return None


def queue_length() -> int:
    try:
        return client.llen(config.task_queue_key)
    except redis.RedisError:
        return 0


def publish(channel: str, payload: dict) -> None:
    client.publish(channel, json.dumps(payload, ensure_ascii=False))


def subscribe(channel: str):
    pubsub = client.pubsub()
    pubsub.subscribe(channel)
    return pubsub


def task_channel(task_id: int) -> str:
    return f"rdi:task:{task_id}"


def standard_channel(doc_id: int) -> str:
    return f"rdi:standard:{doc_id}"


def claim_persist_lock(task_id: int, dedup_key: str, ttl: int = 86400) -> bool:
    """一次缺陷记录只触发一次持久化流程（Redis SETNX + MySQL 唯一索引双保险）。"""
    key = f"rdi:defect:persist:{task_id}:{dedup_key}"
    try:
        return bool(client.set(key, "1", nx=True, ex=ttl))
    except redis.RedisError:
        return True  # Redis 不可用时仍依赖 MySQL 唯一约束兜底


def heartbeat(worker_id: str) -> None:
    client.set(config.worker_heartbeat_key, json.dumps({"worker": worker_id, "time": time.time()}), ex=30)


def worker_alive() -> bool:
    try:
        return client.exists(config.worker_heartbeat_key) > 0
    except redis.RedisError:
        return False


def broadcast_reload(scope: str, detail: str) -> dict:
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "scope": scope, "result": "success", "detail": detail}
    publish(config.config_reload_channel, entry)
    return entry
