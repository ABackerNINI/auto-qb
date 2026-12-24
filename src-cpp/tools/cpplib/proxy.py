"""Transparent local HTTP recorder between the product and the test qB.

The existing ``tests/real/lib/proxy.py`` is a byte forwarder that only keeps
path + a truncated POST body.  Golden capture needs the full request line,
parsed form parameters, status and response body for every qB write, so this
module adds a small request/response recorder.  It is a new file under
``src-cpp``; the existing harness is untouched.

Only qB WebAPI traffic (127.0.0.1, whitelisted target port) passes through.
qB local-auth is bypassed, but Cookie headers are masked in exports.
"""
from __future__ import annotations

import hashlib
import http.client
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .normalize import redact_credentials, redact_form


def parse_form(body: bytes, content_type: str) -> dict[str, Any]:
    """Parse application/x-www-form-urlencoded bodies into scalar values.

    qB writes use repeated keys only for hashes in some endpoints; the product
    sends a single comma-joined ``hashes`` value (verified in
    commands_torrents.py), so scalar values are sufficient.  Multi-value
    keys are kept as lists for completeness.
    """
    if not body:
        return {}
    if "application/x-www-form-urlencoded" not in content_type:
        return {"_raw_utf8": body.decode("utf-8", "replace")[:4096]}
    parsed = urllib.parse.parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
    out: dict[str, Any] = {}
    for key, values in parsed.items():
        out[key] = values[0] if len(values) == 1 else values
    return out


class RecordingProxy:
    def __init__(self, target_port: int, listen_port: int,
                 host: str = "127.0.0.1", *, store_bodies: bool = True):
        self.target_host = host
        self.target_port = target_port
        self.host = host
        self.port = listen_port
        # Scale runs (5000 torrents) produce multi-MB full-sync responses every
        # interval.  When False, only timing/status/length metadata is kept;
        # the response is still relayed to the product.
        self.store_bodies = store_bodies
        self._entries: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._start_mono = time.monotonic()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "RecordingProxy":
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # silence default access log
                return

            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                method = self.command
                path = self.path
                ctype = self.headers.get("Content-Type", "")
                req_headers = {
                    k: v for k, v in self.headers.items()
                    if k.lower() not in {"host", "connection", "content-length",
                                          "accept-encoding", "transfer-encoding"}
                }
                started = time.monotonic()
                status = 0
                resp_body = b""
                resp_ctype = ""
                resp_headers: list[tuple[str, str]] = []
                resp = None
                conn = None
                try:
                    conn = http.client.HTTPConnection(
                        outer.target_host, outer.target_port, timeout=30
                    )
                    conn.request(method, path, body=body, headers={
                        **req_headers,
                        "Host": f"{outer.target_host}:{outer.target_port}",
                        "Accept-Encoding": "identity",
                    })
                    resp = conn.getresponse()
                    status = resp.status
                    resp_body = resp.read()
                    resp_ctype = resp.getheader("Content-Type", "") or ""
                    resp_headers = list(resp.getheaders())
                except Exception as exc:  # noqa: BLE001 - record upstream failure
                    status = 599
                    resp_body = repr(exc).encode("utf-8", "replace")
                    resp_ctype = "text/plain"
                    resp_headers = []
                finally:
                    if conn is not None:
                        try:
                            conn.close()
                        except OSError:
                            pass

                safe_path = redact_credentials(path)
                entry = {
                    "seq": len(outer._entries),  # provisional; renumber under lock
                    "t_offset_s": round(started - outer._start_mono, 4),
                    "method": method,
                    "path": safe_path,
                    "query": urllib.parse.urlparse(safe_path).query,
                    "status": status,
                    "response_length": len(resp_body),
                }
                if outer.store_bodies:
                    entry.update({
                        "content_type": ctype,
                        "form": redact_form(parse_form(body, ctype)),
                        "request_body_sha256": hashlib.sha256(body).hexdigest(),
                        "response_content_type": resp_ctype,
                        "response_sha256": hashlib.sha256(resp_body).hexdigest(),
                        "response_text": resp_body.decode("utf-8", "replace"),
                    })
                with outer._lock:
                    entry["seq"] = len(outer._entries)
                    outer._entries.append(entry)

                # Relay response headers (Set-Cookie matters for qB sessions);
                # framing/encoding headers are re-derived by this proxy.
                self.send_response(status)
                skip_resp = {
                    "connection", "content-length", "transfer-encoding",
                    "content-encoding", "keep-alive", "proxy-authenticate",
                }
                for key, value in resp_headers:
                    if key.lower() not in skip_resp:
                        self.send_header(key, value)
                self.send_header("Content-Length", str(len(resp_body)))
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(resp_body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_GET = _handle
            do_POST = _handle
            do_PUT = _handle
            do_DELETE = _handle
            do_PATCH = _handle

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except OSError:
                pass
            self._server = None

    def entries(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._entries]

    def writes(self) -> list[dict[str, Any]]:
        """Mutating qB calls (POST/PUT/DELETE). qB write endpoints are POST."""
        return [e for e in self.entries() if e["method"] in {"POST", "PUT", "DELETE"}]

    def sync_responses(self) -> list[dict[str, Any]]:
        out = []
        for e in self.entries():
            if e["path"].split("?", 1)[0] == "/api/v2/sync/maindata":
                out.append(e)
        return out
