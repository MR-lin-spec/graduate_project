"""MinIO 对象存储封装：原文件、抽帧、裁剪图、叠加图、证据视频与报告归档。"""
from __future__ import annotations

import io
from datetime import timedelta

from minio import Minio
from minio.error import S3Error

from backend.config import config

client = Minio(
    config.minio_endpoint,
    access_key=config.minio_access_key,
    secret_key=config.minio_secret_key,
    secure=config.minio_secure,
    region="us-east-1",
)


def ensure_bucket() -> None:
    if not client.bucket_exists(config.minio_bucket):
        client.make_bucket(config.minio_bucket)


def put_bytes(object_key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
    ensure_bucket()
    client.put_object(
        config.minio_bucket, object_key, io.BytesIO(data), len(data),
        content_type=content_type,
    )
    return object_key


def put_file(object_key: str, path: str, content_type: str = "application/octet-stream") -> str:
    ensure_bucket()
    client.fput_object(config.minio_bucket, object_key, path, content_type=content_type)
    return object_key


def get_bytes(object_key: str) -> bytes:
    resp = client.get_object(config.minio_bucket, object_key)
    try:
        return resp.read()
    finally:
        resp.close()
        resp.release_conn()


def remove(object_key: str) -> None:
    try:
        client.remove_object(config.minio_bucket, object_key)
    except S3Error:
        pass


def presigned_url(object_key: str, expires: int = 3600) -> str:
    return client.presigned_get_object(
        config.minio_bucket, object_key, expires=timedelta(seconds=expires)
    )


def exists(object_key: str) -> bool:
    try:
        client.stat_object(config.minio_bucket, object_key)
        return True
    except S3Error:
        return False


def list_objects(prefix: str = "") -> list[dict]:
    """列出桶内指定前缀的对象，用于前端直接选择已有模型文件。"""
    items = []
    try:
        for obj in client.list_objects(config.minio_bucket, prefix=prefix, recursive=True):
            if obj.is_dir:
                continue
            items.append({
                "object_key": obj.object_name,
                "file": obj.object_name.rsplit("/", 1)[-1],
                "size_mb": round((obj.size or 0) / 1024 / 1024, 2),
                "last_modified": obj.last_modified.isoformat() if obj.last_modified else "",
            })
    except S3Error:
        return []
    return items
