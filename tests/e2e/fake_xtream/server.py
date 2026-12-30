"""Standard-library HTTP server that behaves like an Xtream Codes line.

Data comes from ``tests/fixtures/fake_xtream/``. It binds to 127.0.0.1 on a free port.
Quirks recorded in docs/plan.md can be switched on with :class:`Quirks`.
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape

DATA = Path(__file__).resolve().parents[2] / "fixtures" / "fake_xtream"
DEMO_USER = "demo_user"
DEMO_PASSWORD = "demo_pass"
SERVER_HOST = "xtream.example.invalid"
# A second loopback name stands in for the delivery node a load balancer redirects to.
NODE_HOST = "localhost"
CHUNK = 8192
_STREAM = re.compile(r"^/(live|movie|series)/([^/]*)/([^/]*)/(\d+)\.(\w+)$")


@dataclass(frozen=True)
class Quirks:
    """Provider behaviour to simulate (docs/plan.md)."""

    redirect: bool = False  # API calls answer 302 to a second host
    empty_first: bool = False  # the first call to each URL answers an empty body
    single_connection: bool = False  # a second stream while one is open is refused


def _load(name: str) -> Any:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


class FakeXtreamServer:
    def __init__(self, *, port: int = 0, quirks: Quirks | None = None) -> None:
        self.quirks = quirks or Quirks()
        self.requests: list[str] = []  # request paths seen, without queries (no credentials)
        self.stream_requests = 0
        self._lock = threading.Lock()
        self._seen: set[str] = set()
        self._active_streams = 0
        # Streams pause after the first chunk while this is cleared (for deterministic tests).
        self.stream_gate = threading.Event()
        self.stream_gate.set()
        self._video = (DATA / "demo.mp4").read_bytes()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(self))
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> FakeXtreamServer:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> FakeXtreamServer:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # ---- helpers used by the handler --------------------------------------------------

    def first_time(self, key: str) -> bool:
        with self._lock:
            if key in self._seen:
                return False
            self._seen.add(key)
            return True

    def acquire_stream(self) -> bool:
        with self._lock:
            self.stream_requests += 1
            if self.quirks.single_connection and self._active_streams >= 1:
                return False
            self._active_streams += 1
            return True

    def release_stream(self) -> None:
        with self._lock:
            self._active_streams -= 1

    def api(self, action: str, q: dict[str, str]) -> Any:
        if action == "":
            return self._account()
        if action in ("get_live_categories", "get_vod_categories", "get_series_categories"):
            return _load(action.removeprefix("get_"))
        if action == "get_live_streams":
            return self._by_category(_load("live_streams"), q.get("category_id"))
        if action == "get_vod_streams":
            return self._by_category(_load("vod_streams"), q.get("category_id"))
        if action == "get_series":
            return self._by_category(_load("series"), q.get("category_id"))
        if action == "get_vod_info":
            return _load("vod_info").get(q.get("vod_id", ""), [])
        if action == "get_series_info":
            return _load("series_info").get(q.get("series_id", ""), [])
        if action == "get_short_epg":
            return self._short_epg(q.get("stream_id", ""))
        return []

    def xmltv(self) -> str:
        now = datetime.now(UTC)
        out = ['<?xml version="1.0" encoding="UTF-8"?>', '<tv generator-info-name="fake">']
        epg = _load("epg")
        for channel in epg:
            out.append(
                f'<channel id="{escape(channel)}">'
                f"<display-name>{escape(channel)}</display-name>"
                # providers also list the channel under the name their lines use
                f"<display-name>{escape(channel.replace('-', ' ').title())} One</display-name>"
                "</channel>"
            )
        for channel, items in epg.items():
            for it in items:
                start = now + timedelta(minutes=it["start_minutes"])
                stop = start + timedelta(minutes=it["length_minutes"])
                out.append(
                    f'<programme start="{start:%Y%m%d%H%M%S} +0000"'
                    f' stop="{stop:%Y%m%d%H%M%S} +0000"'
                    f' channel="{escape(channel)}"><title>{escape(it["title"])}</title>'
                    f"<desc>{escape(it['description'])}</desc></programme>"
                )
        out.append("</tv>")
        return "\n".join(out)

    def _account(self) -> dict[str, Any]:
        return {
            "user_info": {
                "username": DEMO_USER,
                "password": DEMO_PASSWORD,
                "auth": 1,
                "status": "Active",
                "exp_date": "1893456000",
                "max_connections": "1",
                "active_cons": "0",
            },
            "server_info": {
                "url": SERVER_HOST,
                "port": str(self.port),
                "https_port": "",
                "server_protocol": "http",
                "timezone": "Europe/London",
            },
        }

    @staticmethod
    def _by_category(items: list[dict[str, Any]], category_id: str | None) -> list[dict[str, Any]]:
        if not category_id:
            return items
        return [i for i in items if str(i["category_id"]) == category_id]

    @staticmethod
    def _short_epg(stream_id: str) -> dict[str, Any]:
        channel = next(
            (
                c["epg_channel_id"]
                for c in _load("live_streams")
                if str(c["stream_id"]) == stream_id
            ),
            "",
        )
        now = datetime.now(UTC)
        listings = []
        for n, it in enumerate(_load("epg").get(channel, [])):
            start = now + timedelta(minutes=it["start_minutes"])
            stop = start + timedelta(minutes=it["length_minutes"])

            def b64(s: str) -> str:
                return base64.b64encode(s.encode()).decode()

            listings.append(
                {
                    "id": str(n),
                    "epg_id": channel,
                    "title": b64(it["title"]),
                    "description": b64(it["description"]),
                    "start": f"{start:%Y-%m-%d %H:%M:%S}",
                    "end": f"{stop:%Y-%m-%d %H:%M:%S}",
                    "start_timestamp": str(int(start.timestamp())),
                    "stop_timestamp": str(int(stop.timestamp())),
                }
            )
        return {"epg_listings": listings}


def _make_handler(srv: FakeXtreamServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            """Stay quiet: request lines would contain credentials."""

        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(parts.query).items()}
            m = _STREAM.match(parts.path)
            if m:
                srv.requests.append(f"/{m[1]}/*/*/{m[4]}.{m[5]}")
                self._stream(m[2], m[3])
            elif parts.path in ("/player_api.php", "/xmltv.php"):
                srv.requests.append(parts.path)
                self._api(parts.path, parts.query, q)
            else:
                self._send(404, b"not found", "text/plain")

        def _authorised(self, user: str | None, password: str | None) -> bool:
            return user == DEMO_USER and password == DEMO_PASSWORD

        def _send(
            self, status: int, body: bytes, ctype: str, headers: dict[str, str] | None = None
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _api(self, path: str, query: str, q: dict[str, str]) -> None:
            if srv.quirks.redirect and self.headers.get("Host", "").split(":")[0] != "localhost":
                target = f"http://{NODE_HOST}:{srv.port}{path}?{query}"
                self._send(302, b"", "text/plain", {"Location": target})
                return
            if srv.quirks.empty_first and srv.first_time(f"{path}?{query}"):
                self._send(200, b"", "application/json")
                return
            if not self._authorised(q.get("username"), q.get("password")):
                # A real provider answers a wrong password with HTTP 200 and auth 0.
                body = json.dumps({"user_info": {"auth": 0}}).encode()
                self._send(200, body, "application/json")
                return
            if path == "/xmltv.php":
                self._send(200, srv.xmltv().encode(), "application/xml")
                return
            body = json.dumps(srv.api(q.get("action", ""), q)).encode()
            self._send(200, body, "application/json")

        def _stream(self, user: str, password: str) -> None:
            if not self._authorised(user, password):
                self._send(403, b"forbidden", "text/plain")
                return
            if not srv.acquire_stream():
                self._send(403, b"max connections reached", "text/plain")
                return
            try:
                self._send_video()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                srv.release_stream()

        def _send_video(self) -> None:
            data = srv._video
            size = len(data)
            start, end, status = 0, size - 1, 200
            m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
            if m and (m[1] or m[2]):
                if m[1]:
                    start = int(m[1])
                    end = min(int(m[2]), size - 1) if m[2] else size - 1
                else:
                    start = max(size - int(m[2]), 0)
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(end - start + 1))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            for pos in range(start, end + 1, CHUNK):
                self.wfile.write(data[pos : min(pos + CHUNK, end + 1)])
                srv.stream_gate.wait(10)
                if srv.quirks.single_connection:
                    time.sleep(0.02)  # keep the line busy long enough to be observed

    return Handler
