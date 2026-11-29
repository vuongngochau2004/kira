"""MinIO object storage. The MinIO client is blocking, so every call runs in a worker thread."""

import asyncio
import io
from functools import cached_property

from minio import Minio
from minio.error import S3Error

from kira.config import settings


class MinioStorage:
    """Objects of one bucket (``MINIO_BUCKET``), created on first use."""

    def __init__(self, bucket: str | None = None):
        self.bucket = bucket or settings.minio_bucket
        self._bucket_ready = False

    @cached_property
    def _client(self) -> Minio:
        return Minio(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )

    def _ensure_bucket(self) -> None:
        if not self._bucket_ready:
            if not self._client.bucket_exists(self.bucket):
                self._client.make_bucket(self.bucket)
            self._bucket_ready = True

    def _put(self, key: str, data: bytes, content_type: str) -> None:
        self._ensure_bucket()
        self._client.put_object(
            self.bucket, key, io.BytesIO(data), length=len(data), content_type=content_type
        )

    def _get(self, key: str, max_bytes: int | None = None) -> bytes:
        try:
            response = self._client.get_object(self.bucket, key)
        except S3Error as exc:
            if exc.code == "NoSuchKey":
                raise FileNotFoundError(f"{key} is not in bucket {self.bucket}") from exc
            raise
        try:
            if max_bytes is None:
                return response.read()
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError("Stored object exceeds the byte limit")
            return data
        finally:
            response.close()
            response.release_conn()

    async def upload(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        await asyncio.to_thread(self._put, key, data, content_type)

    async def download(self, key: str, *, max_bytes: int | None = None) -> bytes:
        """The object's bytes; ``FileNotFoundError`` when it does not exist."""
        return await asyncio.to_thread(self._get, key, max_bytes)

    async def delete(self, key: str) -> None:
        """Remove an object; removing a missing object is not an error."""
        await asyncio.to_thread(self._client.remove_object, self.bucket, key)

    async def health_check(self) -> bool:
        return await asyncio.to_thread(self._client.bucket_exists, self.bucket)
