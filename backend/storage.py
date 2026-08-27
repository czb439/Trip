"""Store photos locally in development and in Vercel Blob in production."""

import os
from pathlib import Path
from typing import AsyncIterator, Optional


BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = Path(os.getenv("TRAVEL_TRACKER_UPLOAD_DIR", BASE_DIR / "uploads")).resolve()
BLOB_TOKEN = os.getenv("BLOB_READ_WRITE_TOKEN", "").strip()
BLOB_ACCESS = os.getenv("TRAVEL_TRACKER_BLOB_ACCESS", "private").strip().lower()
IS_VERCEL = bool(os.getenv("VERCEL"))

if BLOB_ACCESS not in {"private", "public"}:
    raise RuntimeError("TRAVEL_TRACKER_BLOB_ACCESS must be 'private' or 'public'")

if not BLOB_TOKEN and not IS_VERCEL:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def uses_blob_storage() -> bool:
    return bool(BLOB_TOKEN)


def local_photo_path(filename: str) -> Path:
    safe_name = Path(filename).name
    if safe_name != filename:
        raise ValueError("Invalid photo path")
    candidate = (UPLOAD_DIR / safe_name).resolve()
    if candidate.parent != UPLOAD_DIR:
        raise ValueError("Invalid photo path")
    return candidate


async def save_photo(
    user_id: int,
    filename: str,
    content: bytes,
    content_type: str,
) -> tuple[str, Optional[str]]:
    """Return storage key and optional cloud URL."""
    if not uses_blob_storage():
        if IS_VERCEL:
            raise RuntimeError("BLOB_READ_WRITE_TOKEN is required on Vercel")
        local_photo_path(filename).write_bytes(content)
        return filename, None

    from vercel.blob import AsyncBlobClient

    pathname = f"travel-tracker/users/{user_id}/{filename}"
    client = AsyncBlobClient(token=BLOB_TOKEN)
    uploaded = await client.put(
        pathname,
        content,
        access=BLOB_ACCESS,
        content_type=content_type,
        add_random_suffix=False,
        overwrite=False,
    )
    return uploaded.pathname, uploaded.url


async def delete_photo(storage_url: Optional[str], filename: str) -> None:
    if storage_url and uses_blob_storage():
        from vercel.blob import AsyncBlobClient

        client = AsyncBlobClient(token=BLOB_TOKEN)
        await client.delete(storage_url)
        return

    local_photo_path(filename).unlink(missing_ok=True)


async def get_blob_stream(storage_url: str):
    from vercel.blob import AsyncBlobClient

    client = AsyncBlobClient(token=BLOB_TOKEN)
    return await client.get(storage_url, access=BLOB_ACCESS)
