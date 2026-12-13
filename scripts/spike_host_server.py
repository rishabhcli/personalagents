#!/usr/bin/env python3
"""Tiny stdlib HTTP server for the S1 smol spike: logs every request as JSONL.

Each line records the bind address, the peer (source IP and port as the host sees
it), the path and the X-Agent-Token header, so the spike can check what the host
can tell about which VM a request came from.

    python scripts/spike_host_server.py --bind 127.0.0.1 --port 8799 --log runs/spikes/s1-host-8799.jsonl
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8799)
    p.add_argument("--log", required=True)
    args = p.parse_args()
    log = open(args.log, "a", buffering=1)  # noqa: SIM115 - lives as long as the server

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def do_GET(self) -> None:  # noqa: N802 - stdlib name
            rec = {
                "ts": time.time(),
                "bind": args.bind,
                "port": args.port,
                "peer_ip": self.client_address[0],
                "peer_port": self.client_address[1],
                "path": self.path,
                "token": self.headers.get("X-Agent-Token"),
            }
            with LOCK:
                log.write(json.dumps(rec) + "\n")
            body = f"ok {args.bind}:{args.port} {self.path}\n".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a: object) -> None:  # keep stderr quiet
            pass

    srv = ThreadingHTTPServer((args.bind, args.port), Handler)
    srv.daemon_threads = True
    srv.request_queue_size = 512
    print(f"listening {args.bind}:{args.port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
