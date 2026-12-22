"""Run the fake server by hand: ``PYTHONPATH=tests/e2e uv run python -m fake_xtream``."""

import argparse
import time

from fake_xtream import DEMO_PASSWORD, DEMO_USER, FakeXtreamServer, Quirks


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--redirect", action="store_true")
    p.add_argument("--empty-first", action="store_true")
    p.add_argument("--single-connection", action="store_true")
    a = p.parse_args()
    quirks = Quirks(a.redirect, a.empty_first, a.single_connection)
    with FakeXtreamServer(port=a.port, quirks=quirks) as server:
        print(f"Fake Xtream server at {server.url}  login: {DEMO_USER} / {DEMO_PASSWORD}")
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    main()
