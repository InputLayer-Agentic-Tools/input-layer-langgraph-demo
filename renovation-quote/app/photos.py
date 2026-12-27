"""Saves the photos of the customer, small enough for any model."""

import asyncio
import io
from pathlib import Path

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 30 * 1024 * 1024
MAX_SIDE = 1600


async def save(url: str, path: Path) -> bool:
    """Returns False when the file is not a photo that we can read."""
    content = await _download(url)
    if content is None:
        return False
    return await asyncio.to_thread(_convert, content, path)


async def _download(url: str) -> bytes | None:
    async with (
        httpx.AsyncClient(timeout=60, follow_redirects=True) as http,
        http.stream("GET", url) as response,
    ):
        response.raise_for_status()
        content = bytearray()
        async for chunk in response.aiter_bytes():
            content += chunk
            if len(content) > MAX_BYTES:
                return None
    return bytes(content)


def _convert(content: bytes, path: Path) -> bool:
    try:
        with Image.open(io.BytesIO(content)) as image:
            image.draft("RGB", (MAX_SIDE, MAX_SIDE))
            photo = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
        return False
    photo.thumbnail((MAX_SIDE, MAX_SIDE))
    path.parent.mkdir(parents=True, exist_ok=True)
    photo.save(path, "JPEG", quality=85)
    return True
