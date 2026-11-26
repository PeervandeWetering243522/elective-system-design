"""Object storage abstraction: Amazon S3 in the cloud, a local folder on a laptop.

Both backends expose the same three operations, so ingestion, training and
the dashboard never know (or care) where the raw files actually live.
On the VM, boto3 picks up credentials from the EC2 instance role automatically
— no access keys are ever written to disk or to .env.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from airbreda.core import config


class ObjectStorage(Protocol):
    def put_text(self, key: str, text: str) -> None: ...
    def get_text(self, key: str) -> str | None: ...
    def list_keys(self, prefix: str) -> list[str]: ...


class LocalStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError(f"Key escapes storage root: {key}")
        return path

    def put_text(self, key: str, text: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="")
        tmp.replace(path)  # atomic on the same filesystem

    def get_text(self, key: str) -> str | None:
        path = self._path(key)
        return path.read_text(encoding="utf-8") if path.exists() else None

    def list_keys(self, prefix: str) -> list[str]:
        base = self.root.resolve()
        if not base.exists():
            return []
        keys = (p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file())
        return sorted(k for k in keys if k.startswith(prefix) and not k.endswith(".tmp"))


class S3Storage:
    def __init__(self, bucket: str, region: str) -> None:
        import boto3  # imported lazily so local runs/tests do not need AWS

        if not bucket:
            raise ValueError("S3_BUCKET must be set when STORAGE_BACKEND=s3")
        self.bucket = bucket
        self.client = boto3.client("s3", region_name=region)

    def put_text(self, key: str, text: str) -> None:
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=text.encode("utf-8"), ContentType="text/csv"
        )

    def get_text(self, key: str) -> str | None:
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.NoSuchKey:
            return None
        return obj["Body"].read().decode("utf-8")

    def list_keys(self, prefix: str) -> list[str]:
        paginator = self.client.get_paginator("list_objects_v2")
        keys: list[str] = []
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys.extend(item["Key"] for item in page.get("Contents", []))
        return sorted(keys)


def get_storage() -> ObjectStorage:
    if config.STORAGE_BACKEND == "s3":
        return S3Storage(config.S3_BUCKET, config.AWS_REGION)
    if config.STORAGE_BACKEND == "local":
        return LocalStorage(config.LOCAL_DATA_DIR)
    raise ValueError(f"Unknown STORAGE_BACKEND: {config.STORAGE_BACKEND}")
