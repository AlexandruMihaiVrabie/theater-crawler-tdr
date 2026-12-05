"""Poster download and storage: content-addressed files under web/static/posters/."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from theater import PACKAGE_DIR
from theater.crawler.discovery import Fetcher
from theater.crawler.fetcher import FetchError

logger = logging.getLogger(__name__)

POSTERS_DIR = PACKAGE_DIR / "web" / "static" / "posters"
STATIC_PREFIX = "posters"  # poster_path is relative to web/static/
MAX_POSTER_BYTES = 10 * 1024 * 1024
_STORED_NAME_RE = re.compile(r"^[0-9a-f]{64}\.(?:jpg|png|gif|webp)$")

# Magic bytes -> (MIME type, file extension). The type comes from the bytes, not the URL.
_SIGNATURES: list[tuple[bytes, str, str]] = [
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"GIF87a", "image/gif", "gif"),
    (b"GIF89a", "image/gif", "gif"),
]


@dataclass(frozen=True)
class StoredPoster:
    """A poster saved on disk, as recorded in the shows table."""

    path: str  # relative to web/static/, e.g. "posters/<sha256>.jpg"
    mime_type: str
    sha256: str
    source_url: str


def detect_image_type(data: bytes) -> tuple[str, str] | None:
    """Return (mime type, extension) for JPEG/PNG/GIF/WebP bytes, else None."""
    for magic, mime, ext in _SIGNATURES:
        if data.startswith(magic):
            return mime, ext
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def store_poster(data: bytes, source_url: str, directory: Path = POSTERS_DIR) -> StoredPoster:
    """Validate image bytes and write them as `<sha256>.<ext>` (no-op if already stored)."""
    if len(data) > MAX_POSTER_BYTES:
        raise ValueError(f"poster too large ({len(data)} bytes)")
    kind = detect_image_type(data)
    if kind is None:
        raise ValueError("not a JPEG/PNG/GIF/WebP image")
    mime, ext = kind
    digest = hashlib.sha256(data).hexdigest()
    name = f"{digest}.{ext}"
    target = directory / name
    if not target.exists():
        directory.mkdir(parents=True, exist_ok=True)
        # Write to a temporary file first so an interrupted run never leaves half a file.
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".part")
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, target)
    return StoredPoster(f"{STATIC_PREFIX}/{name}", mime, digest, source_url)


def file_matches(path: str | None, sha256: str | None, directory: Path = POSTERS_DIR) -> bool:
    """True if the stored poster file exists and its content hash is `sha256`."""
    if not path or not sha256:
        return False
    file = directory / Path(path).name
    if not file.is_file():
        return False
    return hashlib.sha256(file.read_bytes()).hexdigest() == sha256


def download_poster(
    fetcher: Fetcher, candidates: list[str], directory: Path = POSTERS_DIR
) -> StoredPoster | None:
    """Try candidate URLs in order (original first); return the first valid image stored.

    `CrawlBlocked` is not caught: a block stops the whole crawl.
    """
    for url in candidates:
        try:
            result = fetcher.get(url)
        except FetchError as exc:
            logger.info("Poster candidate failed: %s (%s)", url, exc)
            continue
        try:
            return store_poster(result.content, url, directory)
        except ValueError as exc:
            logger.warning("Poster candidate rejected: %s (%s)", url, exc)
    return None


def remove_unreferenced(referenced: set[str], directory: Path = POSTERS_DIR) -> list[str]:
    """Delete stored poster files whose name is not in `referenced`; return the names removed.

    Only files this module wrote (`<sha256>.<ext>`) are considered; anything else in the
    directory (.gitkeep, files added by hand) is left alone.
    """
    keep = {Path(path).name for path in referenced}
    removed = []
    if not directory.is_dir():
        return removed
    for file in sorted(directory.iterdir()):
        if file.is_file() and _STORED_NAME_RE.match(file.name) and file.name not in keep:
            file.unlink()
            removed.append(file.name)
    return removed
