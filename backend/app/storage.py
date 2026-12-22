"""Private file storage. Works with any S3-compatible service."""

import asyncio
from functools import lru_cache
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .config import get_settings


def _client(endpoint: str | None) -> Any:
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=s.s3_region,
        aws_access_key_id=s.s3_access_key.get_secret_value(),
        aws_secret_access_key=s.s3_secret_key.get_secret_value(),
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path" if endpoint else "auto"},
            # Several S3-compatible services reject the newer default checksums.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


@lru_cache
def _internal() -> Any:
    return _client(get_settings().s3_endpoint_url)


@lru_cache
def _public() -> Any:
    s = get_settings()
    return _client(s.s3_public_endpoint_url or s.s3_endpoint_url)


def upload_link(key: str, content_type: str, size: int) -> dict[str, Any]:
    """A link that accepts one exact size and type, and only for a few minutes."""
    s = get_settings()
    params = {
        "Bucket": s.s3_bucket,
        "Key": key,
        "ContentType": content_type,
        "ContentLength": size,
    }
    seconds = s.upload_link_minutes * 60
    url = _public().generate_presigned_url("put_object", Params=params, ExpiresIn=seconds)
    return {
        "method": "PUT",
        "url": url,
        "headers": {"Content-Type": content_type},
        "expires_in": seconds,
    }


def download_link(key: str) -> str:
    s = get_settings()
    return _public().generate_presigned_url(
        "get_object",
        Params={"Bucket": s.s3_bucket, "Key": key},
        ExpiresIn=s.download_link_minutes * 60,
    )


async def size_of(key: str) -> int | None:
    try:
        head = await asyncio.to_thread(
            _internal().head_object, Bucket=get_settings().s3_bucket, Key=key
        )
    except ClientError as e:
        if e.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return None
        raise
    return head["ContentLength"]


async def download(key: str, path: Path) -> None:
    await asyncio.to_thread(_internal().download_file, get_settings().s3_bucket, key, str(path))


async def upload(path: Path, key: str) -> None:
    extra = {"ContentType": "application/pdf"}
    await asyncio.to_thread(
        _internal().upload_file, str(path), get_settings().s3_bucket, key, ExtraArgs=extra
    )


async def delete(*keys: str) -> None:
    for key in keys:
        await asyncio.to_thread(_internal().delete_object, Bucket=get_settings().s3_bucket, Key=key)


def prepare_bucket() -> None:
    """Create the bucket, allow uploads from the website, and add a safety-net expiry."""
    s, client = get_settings(), _internal()
    try:
        client.head_bucket(Bucket=s.s3_bucket)
    except ClientError as e:
        if e.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
        client.create_bucket(Bucket=s.s3_bucket)
    client.put_bucket_cors(
        Bucket=s.s3_bucket,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedOrigins": s.allowed_origins,
                    "AllowedMethods": ["PUT"],
                    "AllowedHeaders": ["content-type"],
                    "MaxAgeSeconds": 3600,
                }
            ]
        },
    )
    client.put_bucket_lifecycle_configuration(
        Bucket=s.s3_bucket,
        LifecycleConfiguration={
            "Rules": [
                {
                    "ID": "delete-leftovers",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "Expiration": {"Days": max(2, s.keep_files_hours // 24 + 1)},
                }
            ]
        },
    )


if __name__ == "__main__":
    prepare_bucket()
    print("File storage is ready.")
