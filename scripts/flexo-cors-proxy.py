#!/usr/bin/env python3
"""A CORS front for the local Flexo stack, so a browser IDE on another origin can read it.

The flexo-sysmlv2 v0.2.1 image sends no CORS headers (later sources add
``FLEXO_CORS_ALLOWED_ORIGINS``), and a page that is cross-origin isolated (Kotar sets
``Cross-Origin-Embedder-Policy: require-corp``) can read a cross-origin response only
when it carries CORS headers. This proxy forwards

    /sysmlv2/<path>  to the SysML v2 API  (default http://127.0.0.1:9083/<path>)
    /mms/<path>      to Flexo layer 1     (default http://127.0.0.1:9080/<path>)

and adds ``Access-Control-Allow-*`` and ``Cross-Origin-Resource-Policy: cross-origin``
to every answer. It answers a preflight ``OPTIONS`` itself. Requests to layer 1 without
an ``Authorization`` header get the stack's token when ``--token-file`` is given.

    flexo-cors-proxy.py [--port 9084] [--origin https://example.test ...] [--any-origin]

It listens on 127.0.0.1 only. By default it serves pages whose origin is on this machine
(``http(s)://127.0.0.1``, ``localhost``, ``[::1]`` or a ``*.localhost`` name, any port) and
each ``--origin``. A request whose ``Origin`` header names any other site is refused with
403, because the stack answers unauthenticated requests with its own administrator token
and a page on another site must not be able to change the mirror through the browser.
Requests without an ``Origin`` header (command-line clients) pass. ``--any-origin``
allows every origin.
"""

from __future__ import annotations

import argparse
import http.client
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
       "trailers", "transfer-encoding", "upgrade", "host", "content-length"}


LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def is_local_origin(origin: str) -> bool:
    """Whether ``origin`` is a page served from this machine."""
    parts = urllib.parse.urlsplit(origin)
    host = (parts.hostname or "").lower()
    return parts.scheme in ("http", "https") and (host in LOOPBACK or host.endswith(".localhost"))


def origin_allowed(origin: str | None, origins: set[str], any_origin: bool) -> bool:
    """Whether a request carrying ``origin`` (``None`` when it has no Origin header) is served."""
    return origin is None or any_origin or origin in origins or is_local_origin(origin)


def make_handler(routes: dict[str, str], origins: set[str], token: str | None, any_origin: bool = False):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args) -> None:  # noqa: D401
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

        def refused(self) -> bool:
            """Answer 403 and return True when the request's Origin is not allowed."""
            origin = self.headers.get("Origin")
            if origin_allowed(origin, origins, any_origin):
                return False
            body = f"origin {origin} is not allowed; start the proxy with --origin {origin}\n".encode()
            self.send_response(403)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return True

        def cors(self) -> None:
            origin = self.headers.get("Origin")
            if origin and origin_allowed(origin, origins, any_origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Access-Control-Expose-Headers", "Link, ETag, X-SysML-Diagnostic, Location")
            self.send_header("Cross-Origin-Resource-Policy", "cross-origin")

        def do_OPTIONS(self) -> None:
            if self.refused():
                return
            self.send_response(204)
            self.cors()
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS")
            asked = self.headers.get("Access-Control-Request-Headers")
            self.send_header("Access-Control-Allow-Headers", asked or "Authorization, Content-Type, Accept, If-Match, If-None-Match, Slug")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def forward(self) -> None:
            if self.refused():
                return
            prefix = self.path.split("/", 2)[1] if self.path.startswith("/") else ""
            target = routes.get(prefix)
            if target is None:
                body = f"unknown route; use {', '.join('/' + p + '/' for p in routes)}\n".encode()
                self.send_response(404)
                self.cors()
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            rest = self.path[len(prefix) + 1:] or "/"
            parts = urllib.parse.urlsplit(target)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP and k.lower() != "origin"}
            if prefix == "mms" and token and "Authorization" not in self.headers:
                headers["Authorization"] = f"Bearer {token}"
            conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=3600)
            try:
                conn.request(self.command, parts.path.rstrip("/") + rest, body=body, headers=headers)
                response = conn.getresponse()
                data = response.read()
            except OSError as error:
                data = f"upstream {target}: {error}\n".encode()
                self.send_response(502)
                self.cors()
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            finally:
                conn.close()
            self.send_response(response.status, response.reason)
            for key, value in response.getheaders():
                if key.lower() in HOP or key.lower().startswith("access-control-"):
                    continue
                self.send_header(key, value)
            self.cors()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = forward

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=9084)
    parser.add_argument("--sysmlv2", default="http://127.0.0.1:9083")
    parser.add_argument("--mms", default="http://127.0.0.1:9080")
    parser.add_argument("--origin", action="append", default=[], help="allowed origin (repeatable)")
    parser.add_argument("--any-origin", action="store_true", help="allow every origin")
    parser.add_argument("--token-file", help="token sent to layer 1 when a request has none")
    args = parser.parse_args()
    token = open(args.token_file).read().strip() if args.token_file else None
    handler = make_handler({"sysmlv2": args.sysmlv2, "mms": args.mms}, set(args.origin), token, args.any_origin)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"CORS front on http://127.0.0.1:{args.port}/sysmlv2/ and /mms/", file=sys.stderr, flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
