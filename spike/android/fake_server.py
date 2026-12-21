"""Fake Xtream server for the Android spike: made-up data and a generated test stream."""

from __future__ import annotations

import json
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

CATEGORIES = [{"category_id": str(i), "category_name": f"Demo Group {i}"} for i in range(1, 16)]
ENCODE = [
    "-c:v",
    "libx264",
    "-preset",
    "ultrafast",
    "-tune",
    "zerolatency",
    "-g",
    "50",
    "-pix_fmt",
    "yuv420p",
    "-b:v",
    "3M",
    "-c:a",
    "aac",
    "-f",
    "mpegts",
    "pipe:1",
]


def answer(action: str, category: str) -> Any:
    if action.endswith("categories"):
        return CATEGORIES
    base = int(category or 1) * 1000
    if action == "get_live_streams":
        cats = [category] if category else [c["category_id"] for c in CATEGORIES]
        return [
            {"name": f"Demo Channel {c}-{n}", "stream_id": int(c) * 1000 + n, "category_id": c}
            for c in cats
            for n in range(1, 61)
        ]
    if action == "get_vod_streams":
        return [
            {
                "name": f"Demo Film {n}",
                "stream_id": base + n,
                "category_id": category,
                "container_extension": "ts",
            }
            for n in range(1, 201)
        ]
    if action == "get_series":
        return [
            {"name": f"Demo Show {n}", "series_id": base + n, "category_id": category}
            for n in range(1, 101)
        ]
    if action == "get_vod_info":
        return {"info": {"plot": "A made-up film."}, "movie_data": {}}
    return {
        "user_info": {"auth": 1, "status": "Active", "max_connections": "1"},
        "server_info": {},
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/player_api.php":
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            print(f"{time.time():.1f} api {query.get('action', 'login')}", flush=True)
            body = json.dumps(answer(query.get("action", ""), query.get("category_id", "")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())
        elif url.path.split("/")[1] in ("live", "movie"):
            self.stream(url.path.rsplit("/", 1)[-1])
        else:
            self.send_error(404)

    def stream(self, name: str) -> None:
        print(f"{time.time():.1f} stream OPEN {name}", flush=True)
        self.send_response(200)
        self.send_header("Content-Type", "video/mp2t")
        self.end_headers()
        source = "-v error -re -f lavfi -i testsrc2=s=1280x720:r=25 -re -f lavfi -i sine=440"
        ffmpeg = subprocess.Popen(["ffmpeg", *source.split(), *ENCODE], stdout=subprocess.PIPE)
        assert ffmpeg.stdout is not None
        try:
            while chunk := ffmpeg.stdout.read(18800):
                self.wfile.write(chunk)
        except OSError:
            pass
        finally:
            ffmpeg.kill()
            print(f"{time.time():.1f} stream CLOSED {name}", flush=True)

    def log_message(self, *_: Any) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
