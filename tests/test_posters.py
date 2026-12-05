"""Poster validation, storage and candidate fallback (no network, no database)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from theater.crawler.fetcher import FetchError, FetchResult, PageNotFound
from theater.crawler.posters import (
    detect_image_type,
    download_poster,
    file_matches,
    remove_unreferenced,
    store_poster,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 16


class BytesFetcher:
    """Returns fixed bytes per URL; other URLs raise PageNotFound."""

    def __init__(self, bodies: dict[str, bytes], errors: dict[str, Exception] | None = None):
        self.bodies = bodies
        self.errors = errors or {}
        self.requested: list[str] = []

    def get(self, url: str) -> FetchResult:
        self.requested.append(url)
        if url in self.errors:
            raise self.errors[url]
        if url not in self.bodies:
            raise PageNotFound(url)
        return FetchResult(url=url, status_code=200, content=self.bodies[url])


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (PNG, ("image/png", "png")),
        (JPEG, ("image/jpeg", "jpg")),
        (WEBP, ("image/webp", "webp")),
        (b"GIF89a....", ("image/gif", "gif")),
        (b"<!DOCTYPE html><html>", None),  # an HTML error page served with 200
        (b"", None),
    ],
)
def test_detect_image_type_uses_magic_bytes(data: bytes, expected: tuple | None) -> None:
    assert detect_image_type(data) == expected


def test_store_poster_is_content_addressed(tmp_path: Path) -> None:
    stored = store_poster(JPEG, "https://x/a.png", tmp_path)  # extension follows the bytes
    digest = hashlib.sha256(JPEG).hexdigest()
    assert stored.path == f"posters/{digest}.jpg"
    assert stored.mime_type == "image/jpeg" and stored.sha256 == digest
    assert (tmp_path / f"{digest}.jpg").read_bytes() == JPEG
    again = store_poster(JPEG, "https://x/b.jpg", tmp_path)  # same bytes, same file
    assert again.path == stored.path
    assert len(list(tmp_path.iterdir())) == 1  # no leftover temporary files


def test_store_poster_rejects_non_images_and_huge_files(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        store_poster(b"<html>not an image</html>", "u", tmp_path)
    with pytest.raises(ValueError, match="too large"):
        store_poster(PNG + b"\x00" * (10 * 1024 * 1024), "u", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_file_matches_checks_existence_and_hash(tmp_path: Path) -> None:
    stored = store_poster(PNG, "u", tmp_path)
    assert file_matches(stored.path, stored.sha256, tmp_path)
    assert not file_matches(stored.path, "0" * 64, tmp_path)
    assert not file_matches("posters/missing.png", stored.sha256, tmp_path)
    assert not file_matches(None, None, tmp_path)


def test_download_poster_falls_back_to_next_candidate(tmp_path: Path) -> None:
    original = "https://t.ro/wp-content/uploads/Afis.jpg"
    html_instead = "https://t.ro/wp-content/uploads/Afis-723x1024.jpg"
    resized = "https://t.ro/wp-content/uploads/Afis-212x300.jpg"
    fetcher = BytesFetcher(
        {html_instead: b"<html>", resized: PNG}, errors={original: FetchError("HTTP 500")}
    )
    stored = download_poster(fetcher, [original, html_instead, resized], tmp_path)
    assert stored is not None and stored.source_url == resized
    assert fetcher.requested == [original, html_instead, resized]


def test_download_poster_returns_none_when_all_fail(tmp_path: Path) -> None:
    assert download_poster(BytesFetcher({}), ["https://t.ro/a.jpg"], tmp_path) is None
    assert download_poster(BytesFetcher({}), [], tmp_path) is None


def test_remove_unreferenced_deletes_only_unused_stored_posters(tmp_path: Path) -> None:
    used = store_poster(PNG, "u1", tmp_path)
    unused = store_poster(JPEG, "u2", tmp_path)
    (tmp_path / ".gitkeep").write_text("")
    (tmp_path / "notes.txt").write_text("added by hand")
    removed = remove_unreferenced({used.path}, tmp_path)
    assert removed == [Path(unused.path).name]
    assert sorted(f.name for f in tmp_path.iterdir()) == sorted(
        [".gitkeep", "notes.txt", Path(used.path).name]
    )
    assert remove_unreferenced(set(), tmp_path / "missing") == []
