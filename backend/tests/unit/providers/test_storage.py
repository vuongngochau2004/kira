from unittest.mock import MagicMock

import pytest
from minio.error import S3Error

from kira.providers.storage import MinioStorage


def _storage(client: MagicMock) -> MinioStorage:
    storage = MinioStorage(bucket="docs")
    storage.__dict__["_client"] = client  # replace the cached client
    return storage


async def test_upload_creates_the_bucket_once() -> None:
    client = MagicMock()
    client.bucket_exists.return_value = False
    storage = _storage(client)

    await storage.upload("u/a.pdf", b"abc", "application/pdf")
    await storage.upload("u/b.pdf", b"de", "application/pdf")

    client.make_bucket.assert_called_once_with("docs")
    bucket, key, _ = client.put_object.call_args.args
    assert (bucket, key, client.put_object.call_args.kwargs["length"]) == ("docs", "u/b.pdf", 2)


async def test_download_reads_and_releases_the_response() -> None:
    client = MagicMock()
    client.get_object.return_value.read.return_value = b"%PDF"

    assert await _storage(client).download("u/a.pdf") == b"%PDF"
    client.get_object.return_value.release_conn.assert_called_once()


async def test_a_missing_object_is_file_not_found() -> None:
    client = MagicMock()
    client.get_object.side_effect = S3Error(MagicMock(), "NoSuchKey", "missing", "u/a", "r", "h")

    with pytest.raises(FileNotFoundError):
        await _storage(client).download("u/a.pdf")
