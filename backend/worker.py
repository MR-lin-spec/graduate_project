"""Redis 任务队列消费者：执行 YOLO/VLM 检测管线并发布阶段进度。"""
from __future__ import annotations

import logging
import socket
import time
import uuid

import redis

from backend import cache, storage
from backend.config import config
from backend.pipeline import run_task

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("rdi.worker")


def main() -> None:
    worker_id = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    storage.ensure_bucket()
    log.info("Worker %s 启动，监听队列 %s", worker_id, config.task_queue_key)
    while True:
        try:
            cache.heartbeat(worker_id)
            job = cache.dequeue_task(timeout=5)
            if not job:
                continue
            task_id = int(job["task_id"])
            log.info("开始处理任务 #%s", task_id)
            result = run_task(task_id)
            log.info("任务 #%s 处理完成：%s", task_id, result)
        except KeyboardInterrupt:
            log.info("Worker 收到退出信号")
            break
        except redis.TimeoutError:
            log.debug("Redis 读取超时（队列空闲），继续轮询")
            continue
        except redis.ConnectionError as exc:
            log.warning("Redis 连接异常，2 秒后重试：%s", exc)
            time.sleep(2)
        except Exception as exc:  # noqa: BLE001 - 单条作业异常不终止 Worker
            log.exception("Worker 循环异常：%s", exc)
            time.sleep(2)


if __name__ == "__main__":
    main()
