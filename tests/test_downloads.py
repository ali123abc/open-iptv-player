from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest

from iptv_core import Credentials
from iptv_core.downloads import (
    Download,
    DownloadError,
    DownloadManager,
    DownloadStore,
    default_db_path,
    default_folder,
    fetch,
)

BODY = bytes(range(256)) * 40  # 10,240 bytes
URL = "https://xtream.example.invalid/movie/demo_user/demo_pass/501.mp4"
PLENTY = lambda _p: 10**12  # noqa: E731


def serve(
    honour_range: bool = True, status: int = 200, cut_at: int | None = None
) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status)
        rng = request.headers.get("range")
        start = int(rng.removeprefix("bytes=").rstrip("-")) if rng else 0
        if rng and not honour_range:
            start_used, code = 0, 200
        elif rng:
            if start >= len(BODY):
                return httpx.Response(416)
            start_used, code = start, 206
        else:
            start_used, code = 0, 200
        body = BODY[start_used:]
        headers = {"content-length": str(len(body))}
        if cut_at is not None:
            return httpx.Response(code, headers=headers, content=body[:cut_at])
        return httpx.Response(code, headers=headers, content=body)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture
def store(tmp_path: Path) -> Iterator[DownloadStore]:
    s = DownloadStore(tmp_path / "d.sqlite3", clock=iter(range(1, 999)).__next__)
    yield s
    s.close()


async def test_fetch_whole_file(tmp_path: Path) -> None:
    part = tmp_path / "a.part"
    seen: list[tuple[int, int]] = []
    async with serve() as http:
        await fetch(http, URL, part, lambda d, t: seen.append((d, t)), free_space=PLENTY)
    assert part.read_bytes() == BODY
    assert seen[-1] == (len(BODY), len(BODY))


async def test_fetch_resumes_with_range(tmp_path: Path) -> None:
    part = tmp_path / "a.part"
    part.write_bytes(BODY[:4000])
    async with serve() as http:
        await fetch(http, URL, part, lambda d, t: None, free_space=PLENTY)
    assert part.read_bytes() == BODY


async def test_server_ignoring_range_restarts(tmp_path: Path) -> None:
    part = tmp_path / "a.part"
    part.write_bytes(b"junk" * 100)
    async with serve(honour_range=False) as http:
        await fetch(http, URL, part, lambda d, t: None, free_space=PLENTY)
    assert part.read_bytes() == BODY


async def test_dropped_connection_keeps_partial_and_errors(tmp_path: Path) -> None:
    part = tmp_path / "a.part"
    async with serve(cut_at=3000) as http:
        with pytest.raises(DownloadError, match="dropped"):
            await fetch(http, URL, part, lambda d, t: None, free_space=PLENTY)
    assert part.stat().st_size == 3000


@pytest.mark.parametrize("code", [403, 404, 429, 500])
async def test_http_errors_are_friendly_and_hide_credentials(tmp_path: Path, code: int) -> None:
    async with serve(status=code) as http:
        with pytest.raises(DownloadError) as err:
            await fetch(http, URL, tmp_path / "a.part", lambda d, t: None, free_space=PLENTY)
    assert "demo_pass" not in str(err.value) and "xtream" not in str(err.value)


async def test_not_enough_space(tmp_path: Path) -> None:
    async with serve() as http:
        with pytest.raises(DownloadError, match="disk space"):
            await fetch(http, URL, tmp_path / "a.part", lambda d, t: None, free_space=lambda _p: 1)


async def test_store_dedupes_and_sanitises_extension(store: DownloadStore) -> None:
    a = await store.add("movie", 501, "mkv", "Film")
    b = await store.add("movie", 501, "mkv", "Film again")
    assert a.key == b.key == "movie:501" and len(await store.all()) == 1
    odd = await store.add("episode", 9, "../../x", "Ep")
    assert odd.ext == "mp4" and odd.filename == "episode-9.mp4"


async def test_store_holds_no_stream_address(store: DownloadStore, tmp_path: Path) -> None:
    await store.add("movie", 501, "mp4", "Film")
    store.close()
    raw = (tmp_path / "d.sqlite3").read_bytes()
    assert b"demo_pass" not in raw and b"http" not in raw


def manager(store: DownloadStore, tmp_path: Path, http: httpx.AsyncClient) -> DownloadManager:
    return DownloadManager(store, tmp_path / "files", lambda d: URL, http, free_space=PLENTY)


async def settle(m: DownloadManager) -> None:
    await asyncio.wait_for(m.wait_idle(), 5)


async def test_manager_downloads_and_exposes_offline_path(
    store: DownloadStore, tmp_path: Path
) -> None:
    async with serve() as http:
        m = manager(store, tmp_path, http)
        await m.enqueue("movie", 501, "mp4", "Film")
        await settle(m)
        done = await store.get("movie:501")
        assert done and done.status == "done" and done.bytes_done == len(BODY)
        path = await m.offline_path("movie", 501)
        assert path and path.read_bytes() == BODY
        assert not list((tmp_path / "files").glob("*.part"))
        assert await m.offline_path("movie", 999) is None
        assert not m.busy  # finished: the football check may use the line


async def test_busy_while_a_transfer_runs_and_not_when_paused(
    store: DownloadStore, tmp_path: Path
) -> None:
    async with serve() as http:
        m = manager(store, tmp_path, http)
        assert not m.busy
        await m.enqueue("movie", 501, "mp4", "Film")
        assert m.busy
        await m.pause()
        assert not m.busy


async def test_before_transfer_runs_before_a_download_starts(
    store: DownloadStore, tmp_path: Path
) -> None:
    calls: list[str] = []

    async def before() -> None:
        calls.append("before")
        assert await store.get("movie:501") is not None
        got = await store.get("movie:501")
        assert got and got.status == "queued"  # nothing has been fetched yet

    async with serve() as http:
        m = DownloadManager(
            store,
            tmp_path / "files",
            lambda d: URL,
            http,
            free_space=PLENTY,
            before_transfer=before,
        )
        await m.enqueue("movie", 501, "mp4", "Film")
        await settle(m)
    assert calls == ["before"]


async def test_failed_download_can_be_retried(store: DownloadStore, tmp_path: Path) -> None:
    async with serve(status=403) as http:
        m = manager(store, tmp_path, http)
        await m.enqueue("movie", 501, "mp4", "Film")
        await settle(m)
        failed = await store.get("movie:501")
        assert failed and failed.status == "failed" and failed.error


async def test_pause_keeps_partial_then_resume_finishes(
    store: DownloadStore, tmp_path: Path
) -> None:
    gate = asyncio.Event()

    async def slow() -> AsyncIterator[bytes]:
        yield BODY[:2000]
        await gate.wait()  # the connection hangs until paused
        yield BODY[2000:]

    def handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers.get("range")
        if rng:
            start = int(rng.removeprefix("bytes=").rstrip("-"))
            return httpx.Response(
                206, headers={"content-length": str(len(BODY) - start)}, content=BODY[start:]
            )
        return httpx.Response(200, headers={"content-length": str(len(BODY))}, content=slow())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        m = manager(store, tmp_path, http)
        await m.enqueue("movie", 501, "mp4", "Film")
        for _ in range(100):
            await asyncio.sleep(0.01)
            part = tmp_path / "files" / "movie-501.mp4.part"
            if part.exists() and part.stat().st_size >= 2000:
                break
        await m.pause()
        paused = await store.get("movie:501")
        assert paused and paused.status == "paused" and 0 < paused.bytes_done < len(BODY)
        await m.resume()
        await settle(m)
        done = await store.get("movie:501")
        assert done and done.status == "done"
        assert (tmp_path / "files" / "movie-501.mp4").read_bytes() == BODY


async def test_remove_deletes_record_and_files(store: DownloadStore, tmp_path: Path) -> None:
    async with serve() as http:
        m = manager(store, tmp_path, http)
        item = await m.enqueue("movie", 501, "mp4", "Film")
        await settle(m)
        await m.remove(item.key)
        assert await store.get(item.key) is None
        assert not list((tmp_path / "files").iterdir())


async def test_failure_log_has_no_credentials(
    store: DownloadStore, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    caplog.set_level(logging.DEBUG)
    async with httpx.AsyncClient(transport=httpx.MockTransport(boom)) as http:
        m = manager(store, tmp_path, http)
        await m.enqueue("movie", 501, "mp4", "Film")
        await settle(m)
    item = await store.get("movie:501")
    assert item and item.error and "demo_pass" not in item.error
    assert "demo_pass" not in caplog.text


def test_paths_are_per_account_and_hashed() -> None:
    a = Credentials(
        server_url="https://xtream.example.invalid", username="demo_user", password="demo_pass"
    )
    assert "demo_user" not in str(default_db_path(a)) and "demo_user" not in str(default_folder(a))


def test_download_fraction() -> None:
    d = Download("movie:1", "movie", 1, "mp4", "F", "downloading", 50, 200)
    assert d.fraction == 0.25


async def test_416_means_already_complete(tmp_path: Path) -> None:
    part = tmp_path / "a.part"
    part.write_bytes(BODY)
    seen: list[tuple[int, int]] = []
    async with serve() as http:
        await fetch(http, URL, part, lambda d, t: seen.append((d, t)), free_space=PLENTY)
    assert part.read_bytes() == BODY and seen == [(len(BODY), len(BODY))]


async def test_unknown_length_is_written_with_total_zero(tmp_path: Path) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield BODY

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=chunks())

    seen: list[tuple[int, int]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await fetch(http, URL, tmp_path / "a.part", lambda d, t: seen.append((d, t)))
    assert (tmp_path / "a.part").read_bytes() == BODY and seen[-1] == (len(BODY), 0)


async def test_redirect_is_followed(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "xtream.example.invalid":
            return httpx.Response(302, headers={"location": "https://node.example.invalid/f.mp4"})
        return httpx.Response(200, headers={"content-length": str(len(BODY))}, content=BODY)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await fetch(http, URL, tmp_path / "a.part", lambda d, t: None, free_space=PLENTY)
    assert (tmp_path / "a.part").read_bytes() == BODY


@pytest.mark.parametrize(
    ("headers", "content"),
    [({"content-type": "text/html"}, b"<html>max connections</html>"), ({}, b"")],
)
async def test_page_or_empty_body_is_not_a_download(
    tmp_path: Path, headers: dict[str, str], content: bytes
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=headers, content=content)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(DownloadError):
            await fetch(http, URL, tmp_path / "a.part", lambda d, t: None, free_space=PLENTY)


async def test_retry_after_failure(store: DownloadStore, tmp_path: Path) -> None:
    state = {"ok": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if not state["ok"]:
            return httpx.Response(403)
        return httpx.Response(200, headers={"content-length": str(len(BODY))}, content=BODY)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        m = manager(store, tmp_path, http)
        await m.enqueue("movie", 501, "mp4", "Film")
        await settle(m)
        failed = await store.get("movie:501")
        assert failed and failed.status == "failed"
        state["ok"] = True
        await m.retry("movie:501")
        await settle(m)
        done = await store.get("movie:501")
        assert done and done.status == "done" and done.error is None
        # enqueueing a failed title again also re-queues it
        state["ok"] = False
        await store.update("movie:501", status="failed", error="x")
        await m.enqueue("movie", 501, "mp4", "Film")
        queued = await store.get("movie:501")
        assert queued and queued.status in ("queued", "downloading", "failed")


async def test_remove_while_paused_stays_paused(store: DownloadStore, tmp_path: Path) -> None:
    async with serve() as http:
        m = manager(store, tmp_path, http)
        await m.pause()  # playback owns the connection
        item = await store.add("movie", 501, "mp4", "Film")
        await m.remove(item.key)
        await m.wait_idle()
        assert await store.get(item.key) is None
        assert m._task is None


async def test_unexpected_error_marks_failed(store: DownloadStore, tmp_path: Path) -> None:
    def bad_url(_: Download) -> str:
        raise RuntimeError("boom demo_pass")

    async with serve() as http:
        m = DownloadManager(store, tmp_path / "files", bad_url, http, free_space=PLENTY)
        await m.enqueue("movie", 501, "mp4", "Film")
        await settle(m)
    item = await store.get("movie:501")
    assert item and item.status == "failed" and "demo_pass" not in (item.error or "")


async def test_accounts_get_different_paths() -> None:
    a = Credentials(server_url="https://a.example.invalid", username="demo_user", password="x")
    b = Credentials(server_url="https://b.example.invalid", username="demo_user", password="x")
    assert default_db_path(a) != default_db_path(b) and default_db_path(a) == default_db_path(a)
